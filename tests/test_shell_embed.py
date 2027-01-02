"""总控窗（src/shell）与实例侧收编自适配（src/embed_awareness）的纯逻辑。

Win32 交互层（收编/摆放/样式写入）依赖真实窗口，不在单测范围；这里测样式换算、
三态判定、壳锁语义与 --shell 进程的实例识别排除。"""
import os
import sys
import types
import unittest
from unittest import mock

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from tests._support import requires_ok as _requires_ok

if _requires_ok:
    from src import instances
    from src.embed_awareness import FREE, MANAGED, ORPHAN, embed_state
    from src.shell import embed


@_requires_ok
class EmbedStyleTest(unittest.TestCase):
    """收编/释放的扩展样式换算：加摘 toolwindow，别的样式位不许动。"""

    def test_managed_sets_toolwindow_and_keeps_other_bits(self):
        ex = 0x10000000                                   # WS_VISIBLE 之类既有样式位
        managed = embed.managed_exstyle(ex)
        self.assertTrue(managed & embed.WS_EX_TOOLWINDOW)
        self.assertEqual(managed & ~embed.WS_EX_TOOLWINDOW, ex)

    def test_managed_is_idempotent(self):
        ex = embed.managed_exstyle(0x10000000)
        self.assertEqual(embed.managed_exstyle(ex), ex)

    def test_free_clears_only_toolwindow(self):
        ex = embed.managed_exstyle(0x10000000)
        self.assertEqual(embed.free_exstyle(ex), 0x10000000)
        self.assertEqual(embed.free_exstyle(0), 0)        # 本来就没收编过


@_requires_ok
class EmbedStateTest(unittest.TestCase):
    """实例侧三态：样式在 + 壳活着=收编；样式在 + 壳没了=孤儿（自愈）；样式不在=自由。"""

    def test_three_states(self):
        self.assertEqual(embed_state(False, True), FREE)
        self.assertEqual(embed_state(False, False), FREE)
        self.assertEqual(embed_state(True, True), MANAGED)
        self.assertEqual(embed_state(True, False), ORPHAN)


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


@_requires_ok
class ShellProcessExclusionTest(unittest.TestCase):
    """--shell 进程不是任何实例：实例 1 找窗口/找进程时不能把总控窗认成自己。"""

    def test_instance_pids_skip_shell_process(self):
        entry = instances._entry_script()
        py = sys.executable
        procs = [(1, [py, entry]), (2, [py, entry, '--shell']),
                 (3, [py, entry, '--shell', '--instance', '1'])]
        with mock.patch.dict(sys.modules, {'psutil': _fake_psutil(
                procs, cwd=lambda: os.path.dirname(entry))}):
            self.assertEqual(instances._instance_pids(1), {1})
            self.assertEqual(instances._instance_pids(2), set())


def _fake_win32(windows):
    """win32gui / win32process 桩：windows = {hwnd: (进程号, 所有者, (l, t, r, b), 标题
    [, 是否可见])}。可见性缺省视为可见。"""
    import types
    proc = types.SimpleNamespace()
    proc.GetWindowThreadProcessId = lambda hwnd: (0, windows[hwnd][0])

    def visible(hwnd):
        spec = windows[hwnd]
        return spec[4] if len(spec) > 4 else True

    gui = types.SimpleNamespace(
        EnumWindows=lambda fn, _arg: [fn(hwnd, None) for hwnd in list(windows)],
        GetWindow=lambda hwnd, _flag: windows[hwnd][1],
        GetWindowRect=lambda hwnd: windows[hwnd][2],
        GetWindowText=lambda hwnd: windows[hwnd][3],
        IsWindowVisible=visible,
    )
    return gui, proc


@_requires_ok
class FindInstanceWindowTest(unittest.TestCase):
    """总控窗收编用的窗口查找：同 activate_instance 的口径——无主最大窗，别的实例不能认错。"""

    def test_picks_largest_unowned_window_of_that_process(self):
        entry = instances._entry_script()
        psutil = _fake_psutil([
            (11, [sys.executable, entry, '--instance', '2']),
            (33, [sys.executable, entry, '--instance', '3']),
        ], cwd=lambda: REPO_ROOT)
        gui, proc = _fake_win32({
            101: (11, 0, (0, 0, 0, 0), ''),                        # 零尺寸辅助窗口
            102: (11, 101, (0, 0, 900, 600), ''),                  # 对话框（带所有者）
            103: (11, 0, (0, 0, 1200, 800), '工具箱 · 默认 v1.8.3'),  # 这个进程的主窗口
            104: (33, 0, (0, 0, 1400, 900), '工具箱 · 二号 v1.8.3'),  # 别的实例的窗口更大：不能认错
        })
        con = types.SimpleNamespace(GW_OWNER=4)
        with mock.patch.dict(sys.modules, {'psutil': psutil, 'win32gui': gui,
                                           'win32process': proc, 'win32con': con}):
            self.assertEqual(instances.find_instance_window(2), 103)
            self.assertEqual(instances.find_instance_window(3), 104)
            self.assertEqual(instances.find_instance_window(9), 0)

    def test_prefers_titled_window_over_larger_overlay(self):
        """进程里更大的无主覆盖窗不能认成主窗口：标题以应用名开头的优先。"""
        entry = instances._entry_script()
        psutil = _fake_psutil([(11, [sys.executable, entry, '--instance', '2'])],
                              cwd=lambda: REPO_ROOT)
        gui, proc = _fake_win32({
            201: (11, 0, (0, 0, 2560, 1440), ''),                        # 全屏尺寸的无主覆盖窗
            202: (11, 0, (0, 0, 1200, 800), '工具箱 · 默认 v1.8.3'),      # 真正的主窗口
        })
        con = types.SimpleNamespace(GW_OWNER=4)
        with mock.patch.dict(sys.modules, {'psutil': psutil, 'win32gui': gui,
                                           'win32process': proc, 'win32con': con}):
            self.assertEqual(instances.find_instance_window(2), 202)

    def test_skips_hidden_titled_window(self):
        """隐藏的覆盖/采集窗即使带同前缀标题（版本串退化成分支名时标题构成会变）也不许收：
        实测它在启动数秒后才有标题，抢在收编前就位就会被摆出来，变成挡在界面上的幽灵窗。"""
        entry = instances._entry_script()
        psutil = _fake_psutil([(11, [sys.executable, entry, '--instance', '2'])],
                              cwd=lambda: REPO_ROOT)
        gui, proc = _fake_win32({
            401: (11, 0, (0, 0, 1920, 1080), '工具箱 · 默认 full-fixed - 工具箱 · 默认', False),
            402: (11, 0, (0, 0, 1200, 800), '工具箱 · 默认 v1.8.3', True),   # 真正的主窗口
        })
        con = types.SimpleNamespace(GW_OWNER=4)
        with mock.patch.dict(sys.modules, {'psutil': psutil, 'win32gui': gui,
                                           'win32process': proc, 'win32con': con}):
            self.assertEqual(instances.find_instance_window(2), 402)

    def test_falls_back_to_largest_when_no_title_matches(self):
        """没有标题命中的兜底口径与旧版一致（最大无主窗）。"""
        entry = instances._entry_script()
        psutil = _fake_psutil([(11, [sys.executable, entry, '--instance', '2'])],
                              cwd=lambda: REPO_ROOT)
        gui, proc = _fake_win32({
            301: (11, 0, (0, 0, 500, 400), ''),
            302: (11, 0, (0, 0, 900, 600), ''),
        })
        con = types.SimpleNamespace(GW_OWNER=4)
        with mock.patch.dict(sys.modules, {'psutil': psutil, 'win32gui': gui,
                                           'win32process': proc, 'win32con': con}):
            self.assertEqual(instances.find_instance_window(2), 302)

    def test_no_process_is_zero(self):
        with mock.patch.dict(sys.modules, {'psutil': _fake_psutil(
                [], cwd=lambda: REPO_ROOT)}):
            self.assertEqual(instances.find_instance_window(2), 0)


def _fake_psutil(procs, cwd):
    """psutil.process_iter 桩：procs = [(进程号, 命令行)]（同 test_instances 的口径）。"""
    import types
    return types.SimpleNamespace(process_iter=lambda _attrs: [
        types.SimpleNamespace(info={'pid': pid, 'cmdline': cmd}, cwd=lambda: cwd())
        for pid, cmd in procs])


if __name__ == '__main__':
    unittest.main()
