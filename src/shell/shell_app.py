"""总控窗：单窗口多 Tab 管理全部多开实例——实例 UI 是同进程的真 Qt 控件。

裸启动默认进入总控窗。每个实例一个 Tab（Qt Advanced Docking System），Tab 可拖出
成独立浮窗、拖回、布局自动持久化。实例不再是一个独立进程：总控窗进程内经
ok.embedded.InstanceRuntime 直接装配每个实例的框架栈，实例 UI（MainWindow 控件）
就是 Dock 里的真 Tab 内容——裁剪、z 序、DPI、焦点、键盘全部 Qt 原生，没有跨进程
窗口管理（旧版受控弹窗方案整体退役，见 ok/embedded.py 的取舍说明）。

壳与实例共用一套 Fluent 观感：壳本体是 kit 无边框窗（自定义标题栏、明暗模式与
强调色联动），ADS 的 Tab/分割线经 src/shell/ads_theme 用同一套主题令牌着色，
占位页是 kit 组件。实例装配分阶段进行（src.bootstrap.create_instance_runtime_async），
每个阶段之间回到事件循环——加载中壳保持可交互（可切 Tab、拖动、取消），不再出现
整窗无响应。

Tab 没有关闭钮（ADS 关掉的 dock 没有 UI 途径再打开）：占位页常在，启动/停止/状态
都在页上；实例自身任务在后台继续跑，切走 Tab 不影响执行。壳进程退出时按序停掉
全部运行中的实例；壳崩溃则整个进程连同实例一起结束——任务计划与配置持续落盘，
重开壳后按盘上状态续跑（这是同进程方案的已接受代价）。
"""
import logging
import os
import subprocess
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent, QIcon
from PySide6.QtWidgets import QApplication, QHBoxLayout, QStackedWidget, QVBoxLayout, QWidget

import src.instances as instances
from ok.ui.qt.kit import KitWindow
from ok.util.file import read_json_file
from src.config_store import write_json_atomic

logger = logging.getLogger("ok")

LAYOUT_FILE = 'configs/shell_window.json'
LAUNCH_HINT = '点「启动窗口」加载这个实例'
WINDOW_TITLE = instances.APP_NAME

_shell_window = None       # 进程内唯一的 ShellWindow（供实例 UI 反向操作壳）
_fault_log_file = None     # faulthandler 持有的文件句柄（进程存活期间不关）


def shell_window():
    """当前进程的总控窗（嵌入实例的页面用它做跨实例操作）；未跑时返回 None。"""
    return _shell_window


def runtime_for(instance_id):
    """某实例的运行时（未启动返回 None）。"""
    window = _shell_window
    if window is None:
        return None
    track = window._tracks.get(instance_id)
    return track['runtime'] if track else None


def boot_instance(instance_id):
    """供嵌入实例页面调用：确保某个实例在壳内启动并聚焦它的 Tab。"""
    window = _shell_window
    if window is None:
        raise RuntimeError('总控窗未在运行')
    window.start_instance(instance_id)
    window.focus_instance(instance_id)


def _toast_error(parent, title, message):
    """kit 风格的错误提示（独立函数便于测试打桩）。"""
    from ok.ui.qt.kit.feedback import show_toast
    show_toast(parent, message, title, tone='danger', duration=8000)


class _InstancePage(QStackedWidget):
    """Dock 的内容：占位页与（启动后的）实例主控件二选一显示。

    同时是 ok.embedded 的宿主协议实现（set_main_widget/remove_main_widget）。
    """

    def __init__(self, instance_id, start_callback, stop_callback):
        super().__init__()
        self._instance_id = instance_id
        self._widget = None
        from ok.ui.qt.kit.buttons import Button
        from ok.ui.qt.kit.feedback import ProgressRing
        from ok.ui.qt.kit.labels import Label
        from ok.ui.qt.kit.theme import theme

        placeholder = QWidget()
        layout = QVBoxLayout(placeholder)
        layout.setSpacing(12)
        layout.addStretch(2)
        self.title_label = Label(self._name(), "display")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.title_label)
        self.state_label = Label('', "secondary")
        self.state_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.state_label)
        self.ring = ProgressRing(22)
        ring_row = QHBoxLayout()
        ring_row.addStretch(1)
        ring_row.addWidget(self.ring)
        ring_row.addStretch(1)
        layout.addLayout(ring_row)
        self.ring.setVisible(False)
        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        buttons.addStretch(1)
        self.start_btn = Button('启动窗口', 'power', 'primary')
        self.start_btn.clicked.connect(lambda: start_callback(self._instance_id))
        buttons.addWidget(self.start_btn)
        self.stop_btn = Button('停止窗口', 'stop', 'secondary')
        self.stop_btn.clicked.connect(lambda: stop_callback(self._instance_id))
        self.stop_btn.setVisible(False)
        buttons.addWidget(self.stop_btn)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        layout.addStretch(3)
        self.placeholder = placeholder
        self.addWidget(placeholder)
        theme.install(placeholder)
        self.set_stopped()

    def _name(self):
        return instances.load_instance_name(self._instance_id)

    # ---- 占位页状态 ----

    def refresh_name(self):
        self.title_label.setText(self._name())

    def set_stopped(self):
        self.state_label.setText(LAUNCH_HINT)
        self.ring.setVisible(False)
        self.start_btn.setVisible(True)
        self.stop_btn.setVisible(False)

    def set_starting(self, stage=None):
        self.state_label.setText(stage or f'加载中… {LAUNCH_HINT}')
        self.ring.setVisible(True)
        self.start_btn.setVisible(False)
        self.stop_btn.setVisible(False)

    def set_running(self):
        self.state_label.setText('运行中 · 本 Tab 就是窗口，可随时拖出')
        self.ring.setVisible(False)
        self.start_btn.setVisible(False)
        self.stop_btn.setVisible(True)

    # ---- ok.embedded 宿主协议 ----

    def set_main_widget(self, widget):
        old = self._widget
        if old is not None and old is not widget:
            self.removeWidget(old)
            old.deleteLater()
        self._widget = widget
        self.addWidget(widget)
        self.setCurrentWidget(widget)

    def remove_main_widget(self, widget=None):
        target = widget if widget is not None else self._widget
        if target is self._widget:
            self._widget = None
        if target is not None:
            self.removeWidget(target)
            target.deleteLater()
        self.setCurrentWidget(self.placeholder)


class ShellWindow(KitWindow):
    def __init__(self, auto_start=True):
        super().__init__()
        self._tracks = {}           # instance_id → {'dock','page','runtime','name'}
        self._restarting = False
        self.setWindowTitle(WINDOW_TITLE)

        import PySide6QtAds as ads
        self._ads = ads
        self.manager = ads.CDockManager(self)
        # 区域 ✕ 会把整组 Tab 一起收掉且没有任何 UI 途径再打开：不给这个按钮
        # （Tab 本身也没有关闭钮，见 d6332b7；收起实例只能靠占位页的「停止窗口」）
        self.manager.setConfigFlag(ads.CDockManager.eConfigFlag.DockAreaHasCloseButton, False)
        self._apply_ads_theme()
        from ok.ui.qt.kit.theme import theme as kit_theme
        kit_theme.changed.connect(self._on_kit_theme_changed)
        body_layout = QVBoxLayout(self.body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.addWidget(self.manager, 1)

        self._restore_window_geometry()
        for instance in instances.list_instances():
            self._add_instance(instance.id)
        self._restore_dock_layout()

        # 运行中的实例由「多开助手」改名时即时放行（数据层用钩子判断）
        instances.bind_shell_hooks(lambda instance_id: self._tracks.get(instance_id, {}).get('runtime') is not None)
        # 1 号是主窗口：总控窗作为默认界面打开时自动加载它（run() 传 auto_start=False 以便先显窗再加载）
        if auto_start and self._tracks.get(1, {}).get('runtime') is None:
            self.start_instance(1)

    def _on_kit_theme_changed(self):
        self._apply_ads_theme()

    def _apply_ads_theme(self):
        from src.shell import ads_theme
        ads_theme.apply(self.manager)

    # ---------- Tab 组装 ----------

    def _add_instance(self, instance_id):
        if instance_id in self._tracks:
            return
        name = instances.load_instance_name(instance_id)
        dock = self._ads.CDockWidget(name)
        dock.setObjectName(str(instance_id))
        # ADS 的 dock 关掉后 UI 上没有再打开的途径：去掉关闭钮，切 Tab 即显隐
        dock.setFeature(self._ads.CDockWidget.DockWidgetFeature.DockWidgetClosable, False)
        page = _InstancePage(instance_id, self.start_instance, self.stop_instance)
        dock.setWidget(page)
        # 全部实例收进同一个 Tab 栏：追加到首个 dock 的标签组，而不是按方向区
        # 反复分栏（addDockWidgetTab 的 area 语义会把后续 dock 拆成并排窗格）
        first = next((st['dock'] for st in self._tracks.values()), None)
        area = first.dockAreaWidget() if first is not None and hasattr(first, 'dockAreaWidget') else None
        if area is not None and hasattr(area, 'addDockWidget'):
            area.addDockWidget(dock)
        else:
            self.manager.addDockWidgetTab(self._ads.DockWidgetArea(1), dock)
        self._tracks[instance_id] = {'dock': dock, 'page': page, 'runtime': None, 'name': name}

    def _drop_instance_track(self, instance_id):
        if instance_id not in self._tracks:
            return
        self.stop_instance(instance_id)
        st = self._tracks.pop(instance_id, None)
        if st is not None:
            st['dock'].deleteLater()

    # ---------- 启动 / 停止（进程内分阶段装配） ----------

    def start_instance(self, instance_id):
        """分阶段加载一个实例：阶段之间回到事件循环，壳保持可交互、可取消。"""
        st = self._tracks.get(instance_id)
        if st is None:
            return
        if st['runtime'] is not None:
            self.focus_instance(instance_id)
            return
        if st.get('_booting'):
            return
        st['_booting'] = True
        st['_cancel'] = False
        page = st['page']
        page.set_starting()
        logger.info(f"总控窗开始加载窗口 #{instance_id}")
        from src.bootstrap import _BootCancelled, create_instance_runtime_async

        def on_stage(text):
            page.set_starting(text)

        def on_done(runtime):
            st['_booting'] = False
            st['runtime'] = runtime
            if st.get('_cancel'):
                # 取消来得太晚（最后一阶段已挂载）：补停，别把「停止」吞掉
                self.stop_instance(instance_id)
                return
            page.set_running()
            logger.info(f"总控窗已加载窗口 #{instance_id}")

        def on_error(e):
            st['_booting'] = False
            page.set_stopped()
            if not isinstance(e, _BootCancelled):
                logger.error(f"总控窗加载窗口 #{instance_id} 失败: {e}")
                _toast_error(self, '启动失败', f"窗口 #{instance_id} 加载失败：{e}")

        try:
            create_instance_runtime_async(instance_id, page, on_stage, on_done, on_error,
                                          should_cancel=lambda: st.get('_cancel', False))
        except Exception as e:
            st['_booting'] = False
            page.set_stopped()
            logger.error(f"总控窗加载窗口 #{instance_id} 失败: {e}")
            _toast_error(self, '启动失败', f"窗口 #{instance_id} 加载失败：{e}")

    def stop_instance(self, instance_id):
        st = self._tracks.get(instance_id)
        if st is None:
            return
        if st.get('_booting'):
            st['_cancel'] = True        # 装配链在下一阶段前自检并静默收尾
            return
        if st['runtime'] is None:
            return
        runtime = st['runtime']
        st['runtime'] = None
        st['page'].set_starting('正在停止…')
        QApplication.processEvents()    # 先让「正在停止」画出来
        runtime.shutdown()              # UI dispose → 实例 quit（停任务/释放设备）
        instances.release_embedded_instance_lock(instance_id)
        st['page'].refresh_name()
        st['page'].set_stopped()
        logger.info(f"总控窗已停止窗口 #{instance_id}")

    def _stop_all_instances(self):
        for instance_id, st in list(self._tracks.items()):
            if st.get('_booting') or st['runtime'] is not None:
                self.stop_instance(instance_id)

    def refresh_name(self, instance_id):
        """实例改名后的即时同步：Dock 标题、占位页标题、运行时窗口标题。"""
        st = self._tracks.get(instance_id)
        if st is None:
            return
        name = instances.load_instance_name(instance_id)
        st['name'] = name
        st['dock'].setWindowTitle(name)
        st['page'].refresh_name()
        runtime = st['runtime']
        if runtime is not None and runtime.ok is not None:
            app = runtime.ok._app
            cfg = runtime.ok.config
            old = cfg.get('gui_title') or ''
            new = instances.window_title(name)
            cfg['gui_title'] = new
            window = app.main_window
            if window is not None:
                full = window.windowTitle()
                if full.startswith(old):
                    window.setWindowTitle(new + full[len(old):])
                window.title_bar.set_title(new)

    # ---------- 切换 ----------

    def focus_instance(self, instance_id):
        """把某个实例的 Tab 激活。"""
        st = self._tracks.get(instance_id)
        if st is None:
            return False
        if st['dock'].isClosed():
            st['dock'].toggleView(True)
        st['dock'].setAsCurrentTab()
        self.activateWindow()
        return True

    # ---------- 布局持久化与退出 ----------

    def _restore_window_geometry(self):
        try:
            data = read_json_file(self._layout_path())
        except (OSError, ValueError):
            data = None
        geo = data.get('geometry') if isinstance(data, dict) else None
        if isinstance(geo, list) and len(geo) == 4:
            self.setGeometry(*[int(v) for v in geo])
        else:
            self.resize(1240, 780)

    def _restore_dock_layout(self):
        try:
            data = read_json_file(self._layout_path())
        except (OSError, ValueError):
            return
        if isinstance(data, dict) and isinstance(data.get('layout'), str):
            try:
                self.manager.restoreState(bytes.fromhex(data['layout']))
            except Exception as e:
                logger.warning(f"总控窗布局恢复失败: {e}")
        # 布局里可能还挂着已删除实例的 dock（objectName=实例 id 字符串）：清出布局
        track_names = {str(instance_id) for instance_id in self._tracks}
        try:
            for dock in list(self.manager.dockWidgets()):
                name = dock.objectName()
                if name and name not in track_names:
                    self.manager.removeDockWidget(dock)
                    dock.deleteLater()
        except Exception as e:
            logger.warning(f"总控窗清理失效布局失败: {e}")
        # 旧版布局可能带着关闭态：逐个拉起，别恢复出一张空页面
        for st in self._tracks.values():
            if st['dock'].isClosed():
                st['dock'].toggleView(True)
        # 恢复结果里现役 Tab 一个都不在 Dock 区域里（旧结构残留/全浮动布局）：
        # 放弃这份布局，全部收回同一个 Tab 栏
        anchored = [st['dock'] for st in self._tracks.values()
                    if st['dock'].dockAreaWidget() is not None and not st['dock'].isClosed()]
        target_area = anchored[0].dockAreaWidget() if anchored else None
        for st in self._tracks.values():
            dock = st['dock']
            if dock.dockAreaWidget() is not None:
                continue
            if target_area is not None and hasattr(target_area, 'addDockWidget'):
                target_area.addDockWidget(dock)
            else:
                self.manager.addDockWidgetTab(self._ads.DockWidgetArea(1), dock)
                if dock.dockAreaWidget() is not None:
                    target_area = dock.dockAreaWidget()

    @staticmethod
    def _layout_path():
        from ok.util.file import get_relative_path
        return get_relative_path(LAYOUT_FILE)

    def save_layout(self):
        data = {
            'geometry': [self.x(), self.y(), self.width(), self.height()],
            'layout': self.manager.saveState().toHex().data().decode('ascii'),
        }
        try:
            write_json_atomic(self._layout_path(), data)
        except OSError as e:
            logger.warning(f"总控窗布局保存失败: {e}")

    def closeEvent(self, event: QCloseEvent):
        if not getattr(self, '_restarting', False):
            self.save_layout()
        # 有序停掉全部运行中的实例（停任务 → 释放设备 → 摘控件），再关壳
        self._stop_all_instances()
        event.accept()

    def restart(self):
        """壳级有序重启（供「版本与更新 → 重启生效」等入口调用）：
        先停全部实例、放壳锁，再无参裸启动新壳进程，最后退出当前进程。"""
        if self._restarting:
            return
        self._restarting = True
        self.save_layout()
        self._stop_all_instances()
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        main_py = os.path.join(root, 'main.py')
        instances.release_shell_lock()
        if os.path.isfile(main_py):
            exe = instances.ensure_disguised_exe() or sys.executable
            try:
                subprocess.Popen(
                    [exe, main_py],
                    cwd=root,
                    creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0,
                )
            except OSError as e:
                logger.error(f"总控窗重启拉起新进程失败: {e}")
        else:
            logger.error(f"总控窗重启未找到入口文件: {main_py}")
        app = QApplication.instance()
        if app is not None:
            app.quit()


def _activate_existing_shell():
    """已有总控窗在跑：把它切到前台（按窗口标题找，找不到就随它去）。"""
    if sys.platform != 'win32':
        return
    import win32con
    import win32gui

    def visit(hwnd, _):
        if win32gui.GetWindowText(hwnd) == WINDOW_TITLE:
            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            try:
                win32gui.SetForegroundWindow(hwnd)
            except Exception:
                pass

    win32gui.EnumWindows(visit, None)


def _enable_faulthandler():
    """原生崩溃（采集/OCR/驱动）落盘堆栈，便于事后排查。"""
    global _fault_log_file
    try:
        import faulthandler
        os.makedirs('logs', exist_ok=True)
        _fault_log_file = open('logs/faulthandler.log', 'a', encoding='utf-8')
        faulthandler.enable(file=_fault_log_file, all_threads=True)
    except Exception as e:
        logger.warning(f"faulthandler 启用失败: {e}")


def _init_qt_process():
    """进程级 Qt 初始化（缩放取整、翻译/主题、应用名与图标），DPI 感知交给 Qt 6 默认 PMv2。"""
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_EnableHighDpiScaling)
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_UseHighDpiPixmaps)
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_DontCreateNativeWidgetSiblings)
    app = QApplication(sys.argv)
    from ok.ui.qt.util.app import init_app_config
    init_app_config()
    app.setApplicationName(WINDOW_TITLE)
    app.setApplicationDisplayName(WINDOW_TITLE)
    icon = None
    try:
        from ok import get_path_relative_to_exe, resolve_gui_icon
        from src.config import make_config
        icon = QIcon(get_path_relative_to_exe(resolve_gui_icon(make_config(1))))
        if not icon.isNull():
            app.setWindowIcon(icon)
    except Exception as e:
        logger.debug(f"加载总控窗图标失败（忽略）: {e}")
    return app, icon


def run(focus_instance=None):
    """壳入口（裸启动/main.py --shell/main.py --instance N）：只装配壳与嵌入实例。

    focus_instance 非 None 时启动后把该实例的 Tab 切到前面（--instance N 兼容旧快捷
    方式；该实例已在跑则仅聚焦）。
    """
    global _shell_window
    if sys.platform != 'win32':
        logger.warning("总控窗只支持 Windows")
        return
    if not instances.hold_shell_lock():
        _activate_existing_shell()          # 已有总控窗：切过去而不是再开一个
        return
    instances.ensure_disguised_exe()        # 进程伪装（pythonw → 工具箱.exe 的副本）
    from src.bootstrap import assemble_process_patches
    assemble_process_patches()
    from ok.util.logger import config_logger
    config_logger({'debug': False})
    os.makedirs('logs', exist_ok=True)
    handler = logging.FileHandler('logs/shell.log', encoding='utf-8')
    handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
    logger.addHandler(handler)
    _enable_faulthandler()
    app, icon = _init_qt_process()
    _shell_window = ShellWindow(auto_start=False)
    if icon is not None and not icon.isNull():
        _shell_window.setWindowIcon(icon)
    _shell_window.show()
    QApplication.processEvents()
    if focus_instance is not None and focus_instance in _shell_window._tracks:
        _shell_window.start_instance(focus_instance)
        _shell_window.focus_instance(focus_instance)
    elif 1 in _shell_window._tracks and _shell_window._tracks[1]['runtime'] is None:
        _shell_window.start_instance(1)
        _shell_window.focus_instance(1)
    app.aboutToQuit.connect(_shell_window.save_layout)
    app.exec()
