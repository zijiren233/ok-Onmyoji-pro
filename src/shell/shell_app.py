"""总控窗：单窗口多 Tab 管理全部多开实例（python main.py --shell 启动）。

每个实例一个 Tab（Qt Advanced Docking System），Tab 可拖出成独立浮窗、拖回、布局
自动持久化。实例窗口不真正嵌入（跨进程 WS_CHILD 键盘到不了子进程），而是「受控弹窗」：
实例进程与输入队列原样独立，壳只负责按当前 Tab 的占位区几何摆放它、切 Tab 时显示/
隐藏、z 序抬到占位区所在顶层窗口之上——细节与权衡见 src/shell/embed.py。

Tab 不设关闭钮（ADS 里 dock 一旦关掉就没有任何 UI 途径再打开，全关了就是一张空页面，
而收编态实例的窗口归壳管、Tab 关着它就整个不可见）：切 Tab 即弹窗显隐，占位页常在，
启动/查状态都在页上。真正退出实例走实例自己的窗口 ✕。壳进程退出时释放全部实例窗口
（摘 toolwindow、恢复显示）；壳若崩溃，实例侧的收编自适配（src/embed_awareness）靠
壳的存活互斥量自愈。
"""
import logging
import sys

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication, QMainWindow, QVBoxLayout, QWidget

import src.instances as instances
from ok.util.file import read_json_file
from src.config_store import write_json_atomic
from src.shell import embed

logger = logging.getLogger("ok")

LAYOUT_FILE = 'configs/shell_window.json'
SYNC_MS = 60            # 弹窗几何/显隐跟随：跟着 Tab 切换与窗口拖动走，要快
POLL_MS = 1000          # 实例集合与生命周期对账
LAUNCH_HINT = '等窗口出现后会自动收进 Tab，一般要十几秒'
WINDOW_TITLE = instances.APP_NAME


def _layout_path():
    from ok.util.file import get_relative_path
    return get_relative_path(LAYOUT_FILE)


class InstancePlaceholder(QWidget):
    """Tab 的占位区：壳在跑时它的几何就是弹窗的摆放目标；实例没起来时给出入口。"""

    def __init__(self, instance_id, start_callback):
        super().__init__()
        self._instance_id = instance_id
        self._start_callback = start_callback
        from qfluentwidgets import SubtitleLabel, CaptionLabel, PrimaryPushButton
        layout = QVBoxLayout(self)
        layout.addStretch(2)
        self.title_label = SubtitleLabel(self._name())
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.title_label)
        self.state_label = CaptionLabel('')
        self.state_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.state_label)
        layout.addSpacing(8)
        self.start_btn = PrimaryPushButton('启动窗口')
        self.start_btn.clicked.connect(self._on_start)
        layout.addWidget(self.start_btn, 0, Qt.AlignmentFlag.AlignCenter)
        layout.addStretch(3)
        self.set_stopped()

    def _name(self):
        for instance in instances.list_instances():
            if instance.id == self._instance_id:
                return instance.name
        return str(self._instance_id)

    def refresh_name(self):
        self.title_label.setText(self._name())

    def set_running(self):
        self.state_label.setText('运行中 · 切到本 Tab 即显示窗口')
        self.start_btn.setVisible(False)

    def set_starting(self):
        self.state_label.setText(f'启动中… {LAUNCH_HINT}')
        self.start_btn.setVisible(False)

    def set_stopped(self):
        self.state_label.setText(LAUNCH_HINT)
        self.start_btn.setVisible(True)

    def _on_start(self):
        self.set_starting()
        self._start_callback(self._instance_id)


class ShellWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self._tracks = {}           # instance_id → {'dock','host','hwnd','live'}（必须先于
        self.setWindowTitle(WINDOW_TITLE)   # setWindowTitle：构造期的 changeEvent 会进 _sync）
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        self.setCentralWidget(central)

        import PySide6QtAds as ads
        self._ads = ads
        self.manager = ads.CDockManager(self)

        self._restore_window_geometry()
        for instance in instances.list_instances():
            self._add_instance(instance.id)
        self._restore_dock_layout()

        self._sync_timer = QTimer(self)
        self._sync_timer.timeout.connect(self._sync)
        self._sync_timer.start(SYNC_MS)
        self._poll_timer = QTimer(self)
        self._poll_timer.timeout.connect(self._poll)
        self._poll_timer.start(POLL_MS)
        # 1 号是主窗口：总控窗作为默认界面打开时自动把它拉起来，落到第一个 Tab
        if not instances.is_instance_running(1):
            self._start_instance(1)

    # ---------- Tab 组装 ----------

    def _add_instance(self, instance_id):
        if instance_id in self._tracks:
            return
        name = instances.load_instance_name(instance_id)
        dock = self._ads.CDockWidget(name)
        dock.setObjectName(str(instance_id))
        # ADS 的 dock 关掉后 UI 上没有再打开的途径，而收编态实例的窗口归壳管、Tab 关着
        # 它就整个不可见：去掉关闭钮，切 Tab 本身就是显隐弹窗
        dock.setFeature(self._ads.CDockWidget.DockWidgetFeature.DockWidgetClosable, False)
        placeholder = InstancePlaceholder(instance_id, self._start_instance)
        dock.setWidget(placeholder)
        dock.viewToggled.connect(lambda _on, i=instance_id: self._on_view_toggled(i))
        self.manager.addDockWidgetTab(self._ads.DockWidgetArea(1), dock)
        st = {'dock': dock, 'host': placeholder, 'hwnd': 0, 'live': False, 'name': name}
        self._tracks[instance_id] = st
        self._refresh_track(st, instance_id)

    def _drop_instance(self, instance_id):
        st = self._tracks.pop(instance_id, None)
        if st is None:
            return
        if embed.is_window(st['hwnd']):
            embed.release(st['hwnd'])
        st['dock'].deleteLater()

    def _refresh_track(self, st, instance_id):
        """生命周期对账：进程起来没、窗口句柄找没找到、收编与占位页状态。"""
        name = instances.load_instance_name(instance_id)
        if name != st['name']:      # 停着的实例被别的窗口改名：Tab 标题与占位页跟着换
            st['name'] = name
            st['dock'].setWindowTitle(name)
            st['host'].refresh_name()
        live = instances.is_instance_running(instance_id)
        if live != st['live']:
            st['live'] = live
            if live:
                st['host'].set_starting()
            else:
                st['host'].set_stopped()
                if embed.is_window(st['hwnd']):
                    embed.show(st['hwnd'], False)
                    embed.release(st['hwnd'])
                st['hwnd'] = 0
                st['host'].refresh_name()
        if live and not embed.is_window(st['hwnd']):
            hwnd = instances.find_instance_window(instance_id)
            if hwnd:
                if not embed.is_managed(hwnd):
                    embed.take_over(hwnd)
                st['hwnd'] = hwnd
                instances.end_starting(instance_id)
                st['host'].set_running()
                logger.info(f"总控窗已收编窗口 #{instance_id}（hwnd={hwnd}）")

    def _poll(self):
        try:
            ids = {i.id for i in instances.list_instances()}
            for instance_id in sorted(ids - set(self._tracks)):
                self._add_instance(instance_id)
            for instance_id in set(self._tracks) - ids:
                self._drop_instance(instance_id)
            for instance_id, st in self._tracks.items():
                self._refresh_track(st, instance_id)
        except Exception as e:
            logger.warning(f"总控窗实例对账异常: {e}")

    # ---------- 受控弹窗同步 ----------

    def _on_view_toggled(self, instance_id):
        st = self._tracks.get(instance_id)
        if st is not None and embed.is_window(st['hwnd']) and not st['dock'].isClosed():
            embed.show(st['hwnd'], True)

    def _sync(self):
        if not self._tracks:
            return
        for st in self._tracks.values():
            hwnd = st['hwnd']
            if not embed.is_window(hwnd):
                continue
            dock = st['dock']
            visible = (st['live'] and not dock.isClosed()
                       and (dock.isFloating() or dock.isCurrentTab())
                       and (dock.isFloating() or not self.isMinimized()))
            if visible:
                # mapToGlobal 是逻辑像素，SetWindowPos 要物理像素：按宿主屏的 DPR 换算
                host = st['host']
                dpr = host.devicePixelRatioF()
                tl = host.mapToGlobal(host.rect().topLeft())
                br = host.mapToGlobal(host.rect().bottomRight())
                embed.show(hwnd, True)
                embed.place_above(hwnd, embed.root_of(int(host.winId().__int__())),
                                  tl.x() * dpr, tl.y() * dpr,
                                  (br.x() - tl.x()) * dpr, (br.y() - tl.y()) * dpr)
            else:
                embed.show(hwnd, False)

    # ---------- 启动与跳转 ----------

    def _start_instance(self, instance_id):
        try:
            if not instances.begin_starting(instance_id):
                return                      # 别的窗口已在启动
            instances.launch_instance(instance_id)
            st = self._tracks.get(instance_id)
            if st is not None:
                st['host'].set_starting()
        except (OSError, ValueError) as e:
            st = self._tracks.get(instance_id)
            if st is not None:
                st['host'].set_stopped()
            logger.warning(f"总控窗启动窗口 #{instance_id} 失败: {e}")

    def focus_instance(self, instance_id):
        """把某个实例的 Tab 激活（占位区当前即弹窗覆盖处），等价于切到那个窗口。"""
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
            data = read_json_file(_layout_path())
        except (OSError, ValueError):
            data = None
        geo = data.get('geometry') if isinstance(data, dict) else None
        if isinstance(geo, list) and len(geo) == 4:
            self.setGeometry(*[int(v) for v in geo])
        else:
            self.resize(1240, 780)

    def _restore_dock_layout(self):
        try:
            data = read_json_file(_layout_path())
        except (OSError, ValueError):
            return
        if isinstance(data, dict) and isinstance(data.get('layout'), str):
            try:
                self.manager.restoreState(bytes.fromhex(data['layout']))
            except Exception as e:
                logger.warning(f"总控窗布局恢复失败: {e}")
        # 旧版布局可能带着关闭态（那时 Tab 有关闭钮）：逐个拉起，别恢复出一张空页面
        for st in self._tracks.values():
            if st['dock'].isClosed():
                st['dock'].toggleView(True)

    def save_layout(self):
        data = {
            'geometry': [self.x(), self.y(), self.width(), self.height()],
            'layout': self.manager.saveState().toHex().data().decode('ascii'),
        }
        try:
            write_json_atomic(_layout_path(), data)
        except OSError as e:
            logger.warning(f"总控窗布局保存失败: {e}")

    def moveEvent(self, event):
        super().moveEvent(event)
        self._sync()                    # 拖动壳窗时弹窗即时跟随，不等 60ms 节拍

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync()

    def changeEvent(self, event):
        super().changeEvent(event)
        self._sync()                    # 最小化/恢复：弹窗跟着藏/显

    def closeEvent(self, event: QCloseEvent):
        self.save_layout()
        for st in self._tracks.values():
            if embed.is_window(st['hwnd']):
                embed.release(st['hwnd'])
                embed.show(st['hwnd'], True)
        event.accept()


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


def run():
    """--shell 入口：不启动任务框架，只跑壳与收编同步。"""
    handler = logging.FileHandler('logs/shell.log', encoding='utf-8')
    handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
    logger.addHandler(handler)
    if sys.platform != 'win32':
        logger.warning("总控窗只支持 Windows")
        return
    if not instances.hold_shell_lock():
        _activate_existing_shell()          # 已有总控窗：切过去而不是再开一个
        return
    app = QApplication(sys.argv)
    window = ShellWindow()
    window.show()
    app.aboutToQuit.connect(window.save_layout)
    app.exec()
