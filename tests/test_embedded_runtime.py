"""同进程双 InstanceRuntime 集成测试（offscreen Qt）。

验证同进程内装配两份 ok.embedded.InstanceRuntime 时的核心隔离不变量：
- src.config.make_config 构造的两份配置 config_folder 互不相同且嵌套 dict 不共享；
- 两实例的 runtime.og 互相独立且不触碰模块级 ok.og，各自 og.app 指向自己的 App；
- 两实例的 runtime.communicate 是不同的 EventBus，不共享全局总线；
- 两实例各自持有独立的嵌入实例锁，重复启动同编号会被锁拒绝；
- 停掉其中一个实例（shutdown）只置位它自己的 exit_event 并释放它的锁与挂载控件，
  另一实例的 exit_event 与锁保持不受影响。
"""
import copy
import os
import sys
import tempfile
import types
import unittest
from importlib.util import find_spec
from unittest import mock

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from tests._support import offscreen_app as _qapp, requires_ok as _requires_ok

# 测试用实例编号：避开真机可能在跑的 1/2 号互斥量
ID_1 = 7101
ID_2 = 7102


class _HostStub:
    """ok.embedded 宿主协议桩：记录挂入与摘除的主控件。"""

    def __init__(self):
        self.widget = None
        self.mounted = []
        self.removed = 0

    def set_main_widget(self, widget):
        self.widget = widget
        self.mounted.append(widget)

    def remove_main_widget(self, widget=None):
        self.widget = None
        self.removed += 1


def _make_isolated_config(template_id, instance_id, root_dir, *, config_logger=False):
    """基于 src.config.make_config 构造隔离配置：重定向目录到 tmp 并跳过重型 OCR/设备枚举。"""
    from src.config import make_config

    raw = copy.deepcopy(make_config(template_id, config_logger=config_logger))
    cfg_dir = os.path.join(root_dir, f'configs_{instance_id}')
    shots_dir = os.path.join(root_dir, f'screenshots_{instance_id}')
    click_dir = os.path.join(root_dir, f'click_screenshots_{instance_id}')
    os.makedirs(cfg_dir, exist_ok=True)
    os.makedirs(shots_dir, exist_ok=True)
    os.makedirs(click_dir, exist_ok=True)
    raw.update(
        instance_id=instance_id,
        config_folder=cfg_dir,
        screenshots_folder=shots_dir,
        click_screenshots_folder=click_dir,
        ocr=None,
        windows=None,
        adb=None,
        template_matching=None,
        onetime_tasks=[],
        trigger_tasks=[],
        my_app=None,
        custom_tabs=[],
        gui_icon=None,
    )
    return raw


def _ensure_pyappify_patch():
    """本地源码/离线测试环境若未装 pyappify，给 EmbeddedOK 提供空桩（launcher 选项自动跳过）。"""
    if find_spec('pyappify') is not None:
        return mock.MagicMock()
    stub = types.ModuleType('pyappify')
    stub.app_version = None
    stub.app_profile = None
    return mock.patch.dict(sys.modules, {'pyappify': stub})


def _release_locks(*instance_ids):
    from src import instances
    for instance_id in instance_ids:
        instances.release_embedded_instance_lock(instance_id)


@_requires_ok
class EmbeddedConfigAndConstructionTest(unittest.TestCase):
    """配置深拷贝隔离、InstanceRuntime 构造期语境隔离与嵌入实例锁排他。"""

    def setUp(self):
        _release_locks(ID_1, ID_2)
        self.addCleanup(_release_locks, ID_1, ID_2)

    def test_make_config_instances_do_not_share_nested_dicts(self):
        from src.config import make_config

        cfg1 = make_config(1, config_logger=False)
        cfg2 = make_config(2, config_logger=False)
        self.assertEqual(cfg1['config_folder'], 'configs')
        self.assertEqual(cfg2['config_folder'], 'configs/instance_2')
        self.assertEqual((cfg1['instance_id'], cfg2['instance_id']), (1, 2))
        for key in ('windows', 'adb', 'window_size', 'supported_resolution',
                    'links', 'template_matching', 'global_configs',
                    'onetime_tasks', 'trigger_tasks'):
            self.assertIsNot(cfg1[key], cfg2[key], f'嵌套配置 {key} 不应共享同一对象')
        # 改写 cfg1 的嵌套字典不影响 cfg2
        cfg1['windows']['require_bg'] = False
        cfg1['adb']['packages'].append('com.example.other')
        self.assertTrue(cfg2['windows']['require_bg'])
        self.assertNotIn('com.example.other', cfg2['adb']['packages'])

    def test_runtime_init_isolates_og_communicate_and_exit_event(self):
        import ok
        from ok.core.events import EventBus, communicate as global_communicate
        from ok.embedded import InstanceRuntime

        with tempfile.TemporaryDirectory() as tmp:
            cfg1 = _make_isolated_config(1, ID_1, tmp)
            cfg2 = _make_isolated_config(2, ID_2, tmp)
            rt1 = InstanceRuntime(ID_1, cfg1, _HostStub())
            rt2 = InstanceRuntime(ID_2, cfg2, _HostStub())

            self.assertIsNot(rt1.og, rt2.og)
            self.assertIsNot(rt1.og, ok.og)
            self.assertIsNot(rt2.og, ok.og)
            self.assertIsInstance(rt1.communicate, EventBus)
            self.assertIsInstance(rt2.communicate, EventBus)
            self.assertIsNot(rt1.communicate, rt2.communicate)
            self.assertIsNot(rt1.communicate, global_communicate)
            self.assertIsNot(rt2.communicate, global_communicate)
            self.assertIsNot(rt1.exit_event, rt2.exit_event)
            self.assertFalse(rt1.exit_event.is_set())
            self.assertFalse(rt2.exit_event.is_set())

    def test_embedded_lock_blocks_duplicate_boot_and_releases(self):
        from ok.embedded import InstanceRuntime
        from src import instances

        with tempfile.TemporaryDirectory() as tmp:
            cfg1 = _make_isolated_config(1, ID_1, tmp)
            # 模拟另一进程已持有该实例互斥量（不放进本进程 _embedded_locks，直接占内核句柄）
            handle = instances._mutex(instances.lock_name(ID_1))
            self.assertIsNotNone(handle)
            closed = [False]

            def close_handle():
                if not closed[0] and instances._kernel32 is not None:
                    closed[0] = True
                    instances._kernel32.CloseHandle(handle)

            self.addCleanup(close_handle)
            self.assertTrue(instances.is_instance_live(ID_1))
            rt = InstanceRuntime(ID_1, cfg1, _HostStub())
            with _ensure_pyappify_patch():
                with self.assertRaisesRegex(RuntimeError, '已经在运行了'):
                    rt.boot()
            close_handle()
            self.assertFalse(instances.is_instance_live(ID_1))


@_requires_ok
class DualInstanceRuntimeTest(unittest.TestCase):
    """同进程双 InstanceRuntime 完整装配与独立停机集成测试。

    使用 offscreen QApplication 与完整 MainWindow 挂载路径（关闭重型 OCR、设备枚举、
    模板加载与全量任务列表以保持耗时在数秒内）；工作目录临时切到 tmp 隔离 logs/ 写入。
    """

    def setUp(self):
        self.app = _qapp()
        _release_locks(ID_1, ID_2)
        self.addCleanup(_release_locks, ID_1, ID_2)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._orig_cwd = os.getcwd()
        os.chdir(self._tmp.name)
        self.addCleanup(os.chdir, self._orig_cwd)

    def test_dual_runtime_boot_isolation_and_independent_shutdown(self):
        import ok
        from ok.core.events import EventBus, communicate as global_communicate
        from ok.embedded import InstanceRuntime
        from src import instances

        cfg1 = _make_isolated_config(1, ID_1, self._tmp.name, config_logger=False)
        cfg2 = _make_isolated_config(2, ID_2, self._tmp.name, config_logger=False)
        # 额外写入不同嵌套键值，验证两份配置互不串改
        cfg1['links'] = {'default': {'github': 'https://example.invalid/1'}}
        cfg2['links'] = {'default': {'github': 'https://example.invalid/2'}}

        host1, host2 = _HostStub(), _HostStub()
        rt1 = InstanceRuntime(ID_1, cfg1, host1)
        rt2 = InstanceRuntime(ID_2, cfg2, host2)
        self.addCleanup(rt2.shutdown)
        self.addCleanup(rt1.shutdown)

        saved_global_ok = ok.og.ok
        saved_global_app = ok.og.app
        saved_global_tm = ok.og.task_manager

        with _ensure_pyappify_patch():
            rt1.boot()
            rt2.boot()

        try:
            # 1. 配置目录与嵌套 dict 隔离
            self.assertNotEqual(rt1.config['config_folder'], rt2.config['config_folder'])
            self.assertIsNot(rt1.config['links'], rt2.config['links'])
            self.assertIsNot(rt1.config['window_size'], rt2.config['window_size'])

            # 2. 宿主挂载与主窗口隔离
            self.assertIs(host1.widget, rt1.main_window)
            self.assertIs(host2.widget, rt2.main_window)
            self.assertIsNot(rt1.main_window, rt2.main_window)

            # 3. OkGlobals 隔离，且各自 og.app 指向自己的 App；全局 ok.og 未被污染
            self.assertIsNot(rt1.og, rt2.og)
            self.assertIsNot(rt1.og, ok.og)
            self.assertIsNot(rt2.og, ok.og)
            self.assertIs(rt1.og.app, rt1.ok._app)
            self.assertIs(rt2.og.app, rt2.ok._app)
            self.assertIsNot(rt1.og.app, rt2.og.app)
            self.assertIs(ok.og.ok, saved_global_ok)
            self.assertIs(ok.og.app, saved_global_app)
            self.assertIs(ok.og.task_manager, saved_global_tm)

            # 4. EventBus 隔离
            self.assertIsInstance(rt1.communicate, EventBus)
            self.assertIsInstance(rt2.communicate, EventBus)
            self.assertIsNot(rt1.communicate, rt2.communicate)
            self.assertIsNot(rt1.communicate, global_communicate)
            self.assertIsNot(rt2.communicate, global_communicate)

            # 5. 两实例各自持有独立实例锁
            self.assertTrue(instances.is_instance_live(ID_1))
            self.assertTrue(instances.is_instance_live(ID_2))

            # 6. 停掉实例 1：实例 1 exit_event 置位、锁释放、控件摘除；实例 2 完全不受影响
            rt1.shutdown()
            self.assertTrue(rt1.exit_event.is_set())
            self.assertFalse(rt2.exit_event.is_set())
            self.assertFalse(instances.is_instance_live(ID_1))
            self.assertTrue(instances.is_instance_live(ID_2))
            self.assertGreaterEqual(host1.removed, 1)
            self.assertEqual(host2.removed, 0)
            self.assertIsNone(rt1.main_window)
            self.assertIsNotNone(rt2.main_window)
        finally:
            rt1.shutdown()
            rt2.shutdown()

        self.assertTrue(rt2.exit_event.is_set())
        self.assertFalse(instances.is_instance_live(ID_2))

    def test_shutdown_is_idempotent(self):
        from ok.embedded import InstanceRuntime
        from src import instances

        cfg = _make_isolated_config(1, ID_1, self._tmp.name, config_logger=False)
        host = _HostStub()
        rt = InstanceRuntime(ID_1, cfg, host)
        self.addCleanup(rt.shutdown)

        with _ensure_pyappify_patch():
            rt.boot()
        self.assertTrue(instances.is_instance_live(ID_1))

        rt.shutdown()
        rt.shutdown()                                    # 二次 shutdown 幂等无错
        self.assertTrue(rt.exit_event.is_set())
        self.assertFalse(instances.is_instance_live(ID_1))
        self.assertIsNone(rt.ok)
        self.assertIsNone(rt.main_window)


if __name__ == '__main__':
    unittest.main()
