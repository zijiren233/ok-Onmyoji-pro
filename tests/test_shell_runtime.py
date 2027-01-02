"""同进程总控窗（src/shell/shell_app.py）的壳锁、实例页宿主协议与运行时编排测试。"""
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from tests._support import offscreen_app as _qapp, requires_ok as _requires_ok


@_requires_ok
class ShellLockTest(unittest.TestCase):
    """壳的存活锁：第二个总控窗占不到；探活口径与实例锁一致（互斥量语义）。"""

    def setUp(self):
        from src import instances
        self.instances = instances
        self.instances._shell_lock = None
        self.held = set()

        def fake_mutex(name):
            if name in self.held:
                return None
            self.held.add(name)
            return object()

        patcher = mock.patch.object(self.instances, '_mutex', side_effect=fake_mutex)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self._cleanup_lock)

    def _cleanup_lock(self):
        self.instances._shell_lock = None

    def test_hold_once_and_probe(self):
        self.assertTrue(self.instances.hold_shell_lock())
        self.assertTrue(self.instances.hold_shell_lock())    # 同进程幂等（与实例锁同语义）
        self.assertTrue(self.instances.is_shell_running())

    def test_second_shell_process_cannot_hold(self):
        self.assertTrue(self.instances.hold_shell_lock())
        self.instances._shell_lock = None                    # 换个进程再来：名字已被占
        self.assertFalse(self.instances.hold_shell_lock())
        self.assertTrue(self.instances.is_shell_running())   # 第一个壳的锁还挂着

    def test_shell_lock_names_share_dir_tag(self):
        self.assertIn(self.instances._dir_tag(), self.instances.shell_lock_name())
        self.assertIn(self.instances.APP_NAME, self.instances.shell_lock_name())
        self.assertNotEqual(self.instances.shell_lock_name(),
                            self.instances.lock_name(1))


class _FakeDock:
    """ADS CDockWidget 轻量桩：记录标题、关闭态、当前 Tab 与删除。"""

    class DockWidgetFeature:
        DockWidgetClosable = 1

    def __init__(self, name):
        self._title = name
        self._closed = False
        self._current = False
        self._area = None
        self.features = {}
        self.widget = None
        self.deleted = False

    def objectName(self):
        return self._object_name

    def setObjectName(self, name):
        self._object_name = name

    def dockAreaWidget(self):
        return self._area

    def setFeature(self, feature, on):
        self.features[feature] = on

    def setWidget(self, widget):
        self.widget = widget

    def setWindowTitle(self, title):
        self._title = title

    def windowTitle(self):
        return self._title

    def isClosed(self):
        return self._closed

    def toggleView(self, show):
        self._closed = not show

    def setAsCurrentTab(self):
        self._current = True

    def deleteLater(self):
        self.deleted = True


class _FakeDockManager:
    def __init__(self, restore_hook=None):
        self.docks = []
        self.restored = []
        self.removed = []
        self.restored_bytes = None
        self._restore_hook = restore_hook

    def addDockWidgetTab(self, _area, dock):
        self.docks.append(dock)

    def dockWidgets(self):
        return list(self.restored) + list(self.docks)

    def removeDockWidget(self, dock):
        self.removed.append(dock)
        if dock in self.restored:
            self.restored.remove(dock)

    def saveState(self):
        return b'dock-state'

    def restoreState(self, raw):
        self.restored_bytes = raw
        # 模拟 restoreState 为布局里已删除实例的 dock 造出的关闭态幽灵占位
        phantom = _FakeDock('幽灵')
        phantom.setObjectName('999')
        phantom._closed = True
        self.restored.append(phantom)
        if self._restore_hook is not None:
            self._restore_hook()


class _FakeMainWindow:
    def __init__(self, title):
        self._title = title
        self.title_bar = types.SimpleNamespace(title=None)
        self.title_bar.set_title = lambda text: setattr(self.title_bar, 'title', text)

    def windowTitle(self):
        return self._title

    def setWindowTitle(self, title):
        self._title = title


@_requires_ok
class InstancePageTest(unittest.TestCase):
    """_InstancePage：占位页三态切换与 ok.embedded 宿主协议（set/remove_main_widget）。"""

    def setUp(self):
        self.app = _qapp()
        from src import instances
        self.instances = instances
        self._tmp = tempfile.TemporaryDirectory()
        self._real_root = instances.instances_root
        instances.instances_root = lambda configs_dir=None: self._real_root(configs_dir or self._tmp.name)
        self.addCleanup(setattr, instances, 'instances_root', self._real_root)
        os.makedirs(os.path.join(self._tmp.name, 'instance_2'), exist_ok=True)
        with open(os.path.join(self._tmp.name, 'instance_2', 'instance.json'), 'w', encoding='utf-8') as f:
            json.dump({'name': '大号'}, f)

    def tearDown(self):
        self._tmp.cleanup()

    def test_placeholder_states_and_name_refresh(self):
        from src.shell.shell_app import LAUNCH_HINT, _InstancePage
        starts, stops = [], []
        page = _InstancePage(2, starts.append, stops.append)
        self.addCleanup(page.close)
        self.addCleanup(page.deleteLater)

        self.assertEqual(page.title_label.text(), '大号')
        self.assertEqual(page.state_label.text(), LAUNCH_HINT)
        self.assertFalse(page.start_btn.isHidden())
        self.assertTrue(page.stop_btn.isHidden())

        page.set_starting()
        self.assertIn('加载中', page.state_label.text())
        self.assertTrue(page.start_btn.isHidden())
        self.assertTrue(page.stop_btn.isHidden())

        page.set_running()
        self.assertIn('运行中', page.state_label.text())
        self.assertTrue(page.start_btn.isHidden())
        self.assertFalse(page.stop_btn.isHidden())

        with open(os.path.join(self._tmp.name, 'instance_2', 'instance.json'), 'w', encoding='utf-8') as f:
            json.dump({'name': '二号'}, f)
        page.refresh_name()
        self.assertEqual(page.title_label.text(), '二号')

    def test_host_protocol_mounts_and_removes_widget(self):
        from PySide6.QtWidgets import QWidget
        from src.shell.shell_app import _InstancePage
        page = _InstancePage(2, lambda _i: None, lambda _i: None)
        self.addCleanup(page.close)
        self.addCleanup(page.deleteLater)
        self.assertIs(page.currentWidget(), page.placeholder)

        child = QWidget()
        page.set_main_widget(child)
        self.assertIs(page._widget, child)
        self.assertIs(page.currentWidget(), child)

        page.remove_main_widget()
        self.assertIsNone(page._widget)
        self.assertIs(page.currentWidget(), page.placeholder)
        page.remove_main_widget()                                # 重复摘除安全无错

    def test_buttons_trigger_start_and_stop_callbacks(self):
        from src.shell.shell_app import _InstancePage
        starts, stops = [], []
        page = _InstancePage(2, starts.append, stops.append)
        self.addCleanup(page.close)
        self.addCleanup(page.deleteLater)
        page.start_btn.click()
        page.stop_btn.click()
        self.assertEqual(starts, [2])
        self.assertEqual(stops, [2])


@_requires_ok
class ShellRuntimeTest(unittest.TestCase):
    """ShellWindow 运行时编排、runtime_for/boot_instance、布局恢复与单壳守卫。"""

    def setUp(self):
        self.app = _qapp()
        from src import instances
        from src.shell import shell_app
        self.instances = instances
        self.shell_app = shell_app
        self._saved_shell_window = shell_app._shell_window
        shell_app._shell_window = None
        self.addCleanup(setattr, shell_app, '_shell_window', self._saved_shell_window)
        self._tmp = tempfile.TemporaryDirectory()
        self._real_root = instances.instances_root
        instances.instances_root = lambda configs_dir=None: self._real_root(configs_dir or self._tmp.name)
        self.addCleanup(setattr, instances, 'instances_root', self._real_root)
        os.makedirs(os.path.join(self._tmp.name, 'instance_2'), exist_ok=True)
        with open(os.path.join(self._tmp.name, 'instance_2', 'instance.json'), 'w', encoding='utf-8') as f:
            json.dump({'name': '大号'}, f)

    def tearDown(self):
        self._tmp.cleanup()

    def _bare_shell(self, restore_hook=None):
        """绕开 ADS 原生窗口构造：用轻量假 DockManager 组装最小 ShellWindow。"""
        from PySide6.QtWidgets import QWidget
        shell = self.shell_app.ShellWindow.__new__(self.shell_app.ShellWindow)
        QWidget.__init__(shell)
        self.addCleanup(shell.close)
        self.addCleanup(shell.deleteLater)
        shell._tracks = {}
        shell._ads = types.SimpleNamespace(
            CDockWidget=_FakeDock,
            DockWidgetArea=lambda n: n,
        )
        shell.manager = _FakeDockManager(restore_hook=restore_hook)
        shell.activateWindow = mock.Mock()
        shell.save_layout = mock.Mock()
        return shell

    def test_runtime_for_and_boot_instance(self):
        self.assertIsNone(self.shell_app.runtime_for(2))
        with self.assertRaisesRegex(RuntimeError, '总控窗未在运行'):
            self.shell_app.boot_instance(2)

        shell = self._bare_shell()
        shell._add_instance(2)
        self.shell_app._shell_window = shell
        self.assertIsNone(self.shell_app.runtime_for(2))

        fake_rt = types.SimpleNamespace(ok=None, shutdown=mock.Mock())

        def fake_async(instance_id, host, on_stage, on_done, on_error, should_cancel=None):
            on_stage('正在装配框架…')
            on_done(fake_rt)

        with mock.patch('src.bootstrap.create_instance_runtime_async', side_effect=fake_async) as create:
            self.shell_app.boot_instance(2)
        args, _kwargs = create.call_args
        self.assertEqual(args[0], 2)
        self.assertIs(args[1], shell._tracks[2]['page'])
        self.assertIs(self.shell_app.runtime_for(2), fake_rt)
        self.assertEqual(shell._tracks[2]['dock'].objectName(), '2')
        self.assertIs(shell._tracks[2]['dock'], shell.manager.docks[0])

    def test_start_instance_mounts_runtime_and_handles_failure(self):
        shell = self._bare_shell()
        shell._add_instance(2)
        page = shell._tracks[2]['page']
        self.addCleanup(page.close)
        self.addCleanup(page.deleteLater)

        # 锁被占等装配异常：回落 stopped，不写入 runtime，弹错误提示
        with mock.patch('src.bootstrap.create_instance_runtime_async',
                        side_effect=RuntimeError('窗口 #2 已经在运行了')), \
                mock.patch('src.shell.shell_app._toast_error') as toast:
            shell.start_instance(2)
        self.assertIsNone(shell._tracks[2]['runtime'])
        self.assertFalse(page.start_btn.isHidden())
        self.assertTrue(page.stop_btn.isHidden())
        toast.assert_called_once()

        # 分阶段装配完成的正常路径：runtime 就位，再次 start 只聚焦，不重复装配
        fake_rt = types.SimpleNamespace(ok=None, shutdown=mock.Mock())

        def fake_async(instance_id, host, on_stage, on_done, on_error, should_cancel=None):
            on_stage('正在装配框架…')
            on_done(fake_rt)

        with mock.patch('src.bootstrap.create_instance_runtime_async', side_effect=fake_async) as create:
            shell.start_instance(2)
            shell.start_instance(2)
        create.assert_called_once()
        self.assertIs(shell._tracks[2]['runtime'], fake_rt)
        self.assertFalse(page.stop_btn.isHidden())

    def test_start_instance_cancel_during_boot_cleans_up(self):
        """装配中途取消：链自检收尾，runtime 不落位，占位页回 stopped。"""
        from src.bootstrap import _BootCancelled

        shell = self._bare_shell()
        shell._add_instance(2)
        page = shell._tracks[2]['page']
        self.addCleanup(page.close)
        self.addCleanup(page.deleteLater)
        holder = {}

        def fake_async(instance_id, host, on_stage, on_done, on_error, should_cancel=None):
            holder['host'] = host
            holder['cancel'] = should_cancel
            # 模拟装配中途 stop_instance：取消回调为真 → 链静默收尾
            on_stage('正在装配框架…')
            self.assertTrue(should_cancel() is False or should_cancel() is True)
            shell.stop_instance(2)                       # 宿主在阶段间点「停止」
            self.assertTrue(should_cancel())
            on_error(_BootCancelled())

        with mock.patch('src.bootstrap.create_instance_runtime_async', side_effect=fake_async):
            shell.start_instance(2)
        self.assertIsNone(shell._tracks[2]['runtime'])
        self.assertFalse(page.start_btn.isHidden())
        self.assertIs(holder['host'], page)

    def test_stop_instance_shuts_down_and_releases_lock(self):
        shell = self._bare_shell()
        shell._add_instance(2)
        page = shell._tracks[2]['page']
        self.addCleanup(page.close)
        self.addCleanup(page.deleteLater)
        fake_rt = types.SimpleNamespace(ok=None, shutdown=mock.Mock())
        shell._tracks[2]['runtime'] = fake_rt
        page.set_running()

        with mock.patch.object(self.instances, 'release_embedded_instance_lock') as release:
            shell.stop_instance(2)
            shell.stop_instance(2)                               # 已停止再调为安全空操作
        fake_rt.shutdown.assert_called_once()
        release.assert_called_once_with(2)
        self.assertIsNone(shell._tracks[2]['runtime'])
        self.assertFalse(page.start_btn.isHidden())
        self.assertTrue(page.stop_btn.isHidden())

    def test_refresh_name_syncs_dock_page_and_runtime_window_title(self):
        shell = self._bare_shell()
        shell._add_instance(2)
        page = shell._tracks[2]['page']
        self.addCleanup(page.close)
        self.addCleanup(page.deleteLater)

        window = _FakeMainWindow('工具箱 · 大号 v1.8.3')
        cfg = {'gui_title': '工具箱 · 大号'}
        fake_rt = types.SimpleNamespace(
            ok=types.SimpleNamespace(_app=types.SimpleNamespace(main_window=window), config=cfg),
            shutdown=mock.Mock(),
        )
        shell._tracks[2]['runtime'] = fake_rt

        with open(os.path.join(self._tmp.name, 'instance_2', 'instance.json'), 'w', encoding='utf-8') as f:
            json.dump({'name': '新大号'}, f)
        shell.refresh_name(2)

        self.assertEqual(shell._tracks[2]['name'], '新大号')
        self.assertEqual(shell._tracks[2]['dock'].windowTitle(), '新大号')
        self.assertEqual(page.title_label.text(), '新大号')
        self.assertEqual(cfg['gui_title'], '工具箱 · 新大号')
        self.assertEqual(window.windowTitle(), '工具箱 · 新大号 v1.8.3')
        self.assertEqual(window.title_bar.title, '工具箱 · 新大号')

    def test_add_duplicate_and_drop_instance_track(self):
        shell = self._bare_shell()
        shell._add_instance(2)
        shell._add_instance(2)                                   # 已存在：忽略
        self.assertEqual(len(shell.manager.docks), 1)
        dock = shell._tracks[2]['dock']
        self.assertFalse(dock.features[_FakeDock.DockWidgetFeature.DockWidgetClosable])

        fake_rt = types.SimpleNamespace(ok=None, shutdown=mock.Mock())
        shell._tracks[2]['runtime'] = fake_rt
        with mock.patch.object(self.instances, 'release_embedded_instance_lock'):
            shell._drop_instance_track(2)
        fake_rt.shutdown.assert_called_once()
        self.assertTrue(dock.deleted)
        self.assertNotIn(2, shell._tracks)
        shell._drop_instance_track(999)                          # 不存在：安全空操作

    def test_restore_dock_layout_reopens_closed_docks(self):
        layout_path = os.path.join(self._tmp.name, 'shell_window.json')
        with open(layout_path, 'w', encoding='utf-8') as f:
            json.dump({'geometry': [10, 20, 1000, 700], 'layout': b'abc'.hex()}, f)

        shell = None

        def close_some_docks():
            for st in shell._tracks.values():
                st['dock']._closed = True

        shell = self._bare_shell(restore_hook=close_some_docks)
        shell._add_instance(1)
        shell._add_instance(2)
        for st in shell._tracks.values():
            self.addCleanup(st['page'].close)
            self.addCleanup(st['page'].deleteLater)

        with mock.patch.object(self.shell_app.ShellWindow, '_layout_path', return_value=layout_path):
            shell._restore_window_geometry()
            shell._restore_dock_layout()

        self.assertEqual(shell.manager.restored_bytes, b'abc')
        for st in shell._tracks.values():
            self.assertFalse(st['dock'].isClosed())              # 旧关闭态必须强制展开
        # 已删除实例的幽灵 dock 被清出布局（不占空区域）
        self.assertIn('999', [dock.objectName() for dock in shell.manager.removed])

    def test_close_event_stops_all_running_instances(self):
        shell = self._bare_shell()
        shell._add_instance(1)
        shell._add_instance(2)
        for st in shell._tracks.values():
            self.addCleanup(st['page'].close)
            self.addCleanup(st['page'].deleteLater)
        rt1 = types.SimpleNamespace(ok=None, shutdown=mock.Mock())
        rt2 = types.SimpleNamespace(ok=None, shutdown=mock.Mock())
        shell._tracks[1]['runtime'] = rt1
        shell._tracks[2]['runtime'] = rt2

        event = mock.Mock()
        with mock.patch.object(self.instances, 'release_embedded_instance_lock'):
            shell.closeEvent(event)

        shell.save_layout.assert_called_once()
        rt1.shutdown.assert_called_once()
        rt2.shutdown.assert_called_once()
        event.accept.assert_called_once()

    def test_run_activates_existing_shell_when_lock_held(self):
        with mock.patch.object(self.instances, 'hold_shell_lock', return_value=False), \
                mock.patch.object(self.shell_app, '_activate_existing_shell') as activate, \
                mock.patch.object(self.shell_app, 'ShellWindow') as win_cls, \
                mock.patch('logging.FileHandler', side_effect=lambda *a, **k: __import__('logging').NullHandler()):
            self.shell_app.run()
        activate.assert_called_once()
        win_cls.assert_not_called()


if __name__ == '__main__':
    unittest.main()
