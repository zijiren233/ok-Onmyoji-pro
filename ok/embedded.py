"""同进程嵌入运行时：一个实例 = 一套局部框架栈，塞进宿主（总控窗 Dock）的真 Tab。

上游 ok-script 是「一进程一实例」：全局 og 槽位 + Config.config_folder 类属性 +
共享 ExitEvent + 全局事件总线 + QApplication 独占。本模块在 fork 里新增一种嵌入
模式，让 N 个实例共存于一个进程：

- 每个运行时持有自己的 ``OkGlobals`` 语境袋、自己的 ``EventBus``、自己的
  ``ExitEvent``，框架对象全部经 ``self.og`` / ``self.communicate`` 读写语境，
  模块级 ``og`` 完全不被触碰（headless / 单实例老路径零改动）。
- 实例 UI 以 QWidget 形态挂进宿主给的容器（host.set_main_widget），不再创建
  顶层窗口：无边框/DWM/托盘/全局退出都由宿主管（见 MainWindow 的 embedded 分支）。
- ``shutdown()`` 有序停一个实例：UI dispose → 实例 quit（exit_event → 设备释放）
  → 摘出控件，其余实例无感。

崩溃语义（接受的设计代价）：任一实例的原生崩溃（采集/OCR/驱动）会带走整个进程；
任务计划与配置持续落盘，重开壳后按盘上状态续跑。
"""
import os
import threading

from ok import OkGlobals, _resolve
from ok.core.events import EventBus
from ok.util.handler import ExitEvent
from ok.util.logger import Logger

logger = Logger.get_logger(__name__)


class EmbeddedOK:
    """OK 的嵌入变体：不碰进程级出口（mutex/pyappify 版本/config_logger/DPI/signal），
    装配链与 OK.__init__ + do_init 同构，但全部挂在本运行时自己的语境袋上。
    Qt 事件循环由宿主壳持有：本类不创建 QApplication、不 exec、不退 Qt。"""

    def __init__(self, config, og, communicate, exit_event):
        self.og = og
        self.communicate = communicate
        self.exit_event = exit_event
        self.args = {}
        self.debug = bool(config.get('debug'))
        self.init_error = None
        self._mcp_server = None
        self._mcp_start_deferred = False
        self._runtime_start_lock = threading.Lock()
        self._runtime_started = False
        self.task_executor = None
        self.device_manager = None
        self.feature_set = None
        self.screenshot = None
        self._app = None
        self._log_handler = None

        config['gui_icon'] = config.get('gui_icon')
        config["config_folder"] = config.get("config_folder") or 'configs'
        self.config = config
        if config.get('config_logger', True):
            from ok.util.logger import config_logger
            config_logger(config)

        global_config_class = _resolve('GlobalConfig')
        register_launcher = _resolve('register_app_launcher_options')
        register_basic = _resolve('register_basic_options')
        register_notifications = _resolve('register_notification_options')
        default_start_method = _resolve('WINDOWS_START_METHOD_START')
        wgc_available = _resolve('windows_graphics_available')

        self.global_config = global_config_class(config.get('global_configs'),
                                                 config_folder=config.get('config_folder'))
        windows_config = config.get('windows')
        if windows_config:
            windows_config.setdefault('start_exe', True)
            windows_config.setdefault('start_method', default_start_method)

        register_basic(self.global_config, enable_blur=callable(config.get('blur_area')))
        register_launcher(self.global_config, self._pyappify())
        register_notifications(self.global_config)
        self.og.global_config = self.global_config
        self.og.config = config
        self.og.ok = self
        self.og.set_use_dml()
        self._attach_instance_log()

        try:
            self.do_init()
        except Exception as e:
            logger.error(f'embedded init error', e)
            self.quit()
            raise

    @staticmethod
    def _pyappify():
        import pyappify
        return pyappify

    @property
    def app(self):
        if self._app is None:
            from ok import App
            app = App(self.config, self.task_executor, self.exit_event,
                      communicate=self.communicate, og=self.og, embedded=True)
            self._app = app
            self.og.app = app
        return self._app

    def do_init(self):
        from ok.feature.FeatureSet import FeatureSet
        from ok.task.TaskExecutor import TaskExecutor
        from ok.util.file import install_path_isascii

        self.init_device_manager()
        from ok.core.screenshot import Screenshot
        self.screenshot = Screenshot(self.exit_event, self.debug,
                                     og=self.og, communicate=self.communicate)

        template_matching = self.config.get('template_matching')
        if template_matching is not None:
            coco_feature_json = template_matching.get('coco_feature_json')
            self.feature_set = FeatureSet(self.debug, coco_feature_json,
                                          default_horizontal_variance=template_matching.get(
                                              'default_horizontal_variance', 0.002),
                                          default_vertical_variance=template_matching.get(
                                              'default_vertical_variance', 0.002),
                                          default_threshold=template_matching.get('default_threshold', 0.8),
                                          feature_processor=template_matching.get('feature_processor'),
                                          hcenter_features=template_matching.get('hcenter_features'),
                                          vcenter_features=template_matching.get('vcenter_features'),
                                          template_folder=template_matching.get(
                                              'template_folder', os.path.join('assets', 'templates')),
                                          og=self.og, communicate=self.communicate)
        ocr_target_height = 0
        if ocr := self.config.get('ocr'):
            isascii, path = install_path_isascii()
            ocr_target_height = ocr.get('target_height', 0)
            if not isascii:
                logger.error(f'Install dir {path} must be an English path')
                self.init_error = True
                raise RuntimeError(f'Install dir {path} must be an English path.')

        self.task_executor = TaskExecutor(self.device_manager, exit_event=self.exit_event,
                                          wait_until_settle_time=self.config.get('wait_until_settle_time', 1),
                                          feature_set=self.feature_set,
                                          config_folder=self.config.get("config_folder"), debug=self.debug,
                                          global_config=self.global_config, ocr_target_height=ocr_target_height,
                                          config=self.config, og=self.og, communicate=self.communicate)
        onetime_tasks = list(self.config.get('onetime_tasks', []))
        from ok.ui.qt.tasks.TaskManger import TaskManager
        self.og.task_manager = TaskManager(task_executor=self.task_executor, app=self.app,
                                           onetime_tasks=onetime_tasks,
                                           trigger_tasks=self.config.get('trigger_tasks', []),
                                           scene=self.config.get('scene'))
        self.og.executor = self.task_executor

    def _attach_instance_log(self):
        """本实例的工作线程日志落 logs/{instance_id}/ok-script.log（GUI 线程日志走进程级）。"""
        import logging as _logging
        from ok.util.logger import InstanceFileHandler, _ok_log_formatter

        tag = str(self.config.get('instance_id', 0))
        self._log_tag = tag
        self._log_handler = InstanceFileHandler(os.path.join('logs', tag, 'ok-script.log'), tag)
        self._log_handler.setFormatter(_ok_log_formatter)
        _logging.getLogger('ok').addHandler(self._log_handler)

    def _detach_instance_log(self):
        if self._log_handler is not None:
            import logging as _logging
            _logging.getLogger('ok').removeHandler(self._log_handler)
            self._log_handler.close()
            self._log_handler = None

    def should_init_task_manager_headless(self):
        return False        # 嵌入实例恒用 GUI 版 TaskManager

    def init_device_manager(self):
        if self.device_manager is None:
            from ok.device.DeviceManager import DeviceManager
            self.device_manager = DeviceManager(self.config, self.exit_event, self.global_config,
                                                communicate=self.communicate)
            self.og.device_manager = self.device_manager

    def quit(self):
        """停掉本实例（壳与其余实例继续跑）。"""
        if self._mcp_server is not None:
            self._mcp_server.stop()
            self._mcp_server = None
        if self._app is not None:
            self._app.quit()
        self._detach_instance_log()

    def start_runtime(self):
        """MainWindow 首次显示后的启动钩子（OK.start_runtime 的嵌入同构，无 -t 参数分支）。"""
        with self._runtime_start_lock:
            if self._runtime_started:
                return False
            self._runtime_started = True

        app = self.app
        app.initialize_overlay()
        self.communicate.start_success.emit()
        from ok.util.GlobalConfig import basic_options
        if self.global_config.get_config(basic_options).get('Auto Start Game When App Starts'):
            logger.info('embedded start runtime with Auto Start Game When App Starts')
            app.start_controller.start()
        else:
            self.device_manager.refresh()
        return True

    def take_deferred_mcp_start(self):
        deferred = getattr(self, '_mcp_start_deferred', False)
        self._mcp_start_deferred = False
        return deferred and self._mcp_server is None and self._mcp_enabled()

    def start_mcp_server(self):
        if not self._mcp_enabled() or self._mcp_server is not None:
            return
        from ok.core.mcp_server import LocalMcpServer
        server = LocalMcpServer(self, self.config.get('mcp') or {})
        server.start()
        self._mcp_server = server

    def set_mcp_enabled(self, enabled):
        from ok.util.GlobalConfig import ENABLE_MCP_SERVER, basic_options
        previous = self.config.get('mcp')
        self.config['mcp'] = {**(previous or {}), 'enabled': enabled}
        try:
            if enabled:
                self.start_mcp_server()
            else:
                self.stop_mcp_server()
        except Exception:
            if previous is None:
                self.config.pop('mcp', None)
            else:
                self.config['mcp'] = previous
            raise
        self.global_config.get_config(basic_options)[ENABLE_MCP_SERVER] = enabled

    def stop_mcp_server(self):
        server = self._mcp_server
        if server is None:
            return
        server.stop()
        server.join()
        if server._thread is not None and server._thread.is_alive():
            raise RuntimeError('MCP server is still stopping; try again shortly')
        self._mcp_server = None

    def _mcp_enabled(self):
        from ok.util.GlobalConfig import ENABLE_MCP_SERVER, basic_options
        config = self.config.get('mcp') or {}
        return bool(config.get('enabled', False)
                    or self.global_config.get_config(basic_options).get(ENABLE_MCP_SERVER, False))


class InstanceRuntime:
    """一个多开实例在同进程里的完整生命周期。

    用法（壳侧）::

        runtime = InstanceRuntime(instance_id, config, host=dock_page)
        runtime.boot()      # 装配框架并把实例 UI 挂进 host
        runtime.shutdown()  # 有序停掉并摘出

    宿主协议（duck typing）：``set_main_widget(widget)`` 把实例 UI 挂进 Dock；
    ``remove_main_widget(widget)`` 摘出。MainWindow 的 showEvent 经
    ``runtime.start_runtime()`` 转发首显启动钩子。
    """

    def __init__(self, instance_id, config, host):
        self.instance_id = instance_id
        self.host = host
        self._config = config
        self.og = OkGlobals()
        self.communicate = EventBus()
        self.exit_event = ExitEvent()
        self.ok = None
        self.main_window = None
        self._widget = None

    @property
    def config(self):
        return self._config

    def boot(self):
        """一次性装配（同步）。壳的分阶段启动改为依次调用下面四个方法，
        让宿主在阶段之间回到事件循环，界面保持可交互。"""
        self.prepare()
        self.init_framework()
        self.init_app()
        self.mount_ui()
        return self

    def prepare(self):
        """实例锁：headless 进程与双开总控窗据此被拦住（同一实例的配置/游戏窗口不可共享）。"""
        from src.instances import hold_embedded_instance_lock
        if not hold_embedded_instance_lock(self.instance_id, wait=0):
            raise RuntimeError(f'窗口 #{self.instance_id} 已经在运行了')

    def init_framework(self):
        """装配非 UI 框架栈（设备/截图/特征/执行器/任务管理）。"""
        self.ok = EmbeddedOK(self._config, self.og, self.communicate, self.exit_event)

    def init_app(self):
        """创建 App（应用层）并接上宿主。"""
        app = self.ok.app
        app.embed_host = self

    def mount_ui(self):
        """构造 MainWindow 并挂进宿主容器。"""
        app = self.ok.app
        app.do_show_main()          # _create_main_window → host.set_main_widget
        self.main_window = app.main_window
        logger.info(f'embedded runtime #{self.instance_id} booted')

    def set_main_widget(self, widget):
        self._widget = widget
        self.host.set_main_widget(widget)

    def remove_main_widget(self):
        widget = self._widget
        self._widget = None
        if widget is not None and hasattr(self.host, 'remove_main_widget'):
            self.host.remove_main_widget(widget)

    def start_runtime(self):
        """MainWindow.showEvent 的启动钩子转发（嵌入实例首次显示时）。"""
        if self.ok is not None:
            self.ok.start_runtime()

    def shutdown(self):
        logger.info(f'embedded runtime #{self.instance_id} shutting down')
        try:
            if self.ok is not None:
                app = self.ok._app
                if app is not None and app.main_window is not None:
                    app.main_window.update_ok_config()
                    app.main_window.dispose()
                self.ok.quit()
        except Exception as e:
            logger.error(f'embedded runtime #{self.instance_id} shutdown error', e)
        finally:
            self.remove_main_widget()
            self.main_window = None
            self.ok = None
            try:
                from src.instances import release_embedded_instance_lock
                release_embedded_instance_lock(self.instance_id)
            except Exception as e:
                logger.warning(f'release instance lock error: {e}')
