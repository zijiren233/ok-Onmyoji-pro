"""输入拟人化补丁：二维落点抖动、按压时长、nemu 滑动节拍、PostMessage 按压、
等待抖动分布、进程伪装换壳。"""

import math
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tests._support import requires_ok

HUMANIZE_SRC = """
import random


class Base:
    def __init__(self):
        self.slept = []

    def sleep(self, timeout):
        self.slept.append(timeout)
        return True


class Stub(HumanizeMixin, Base):
    def __init__(self, config=None, team=False):
        Base.__init__(self)
        self.config = dict(config or {})
        self.TEAM_SESSION = team
"""


def _stub_class():
    """动态构造混入 HumanizeMixin 的桩任务类（带可记录 sleep 的基类）。"""
    import src.tasks.mixins.humanize as hm
    namespace = {'HumanizeMixin': hm.HumanizeMixin}
    exec(HUMANIZE_SRC, namespace)
    return namespace['Stub']


@requires_ok
class SleepJitterTest(unittest.TestCase):
    """等待抖动：下限、幅度边界、多人减半、走神停顿单人多人都做。"""

    def setUp(self):
        self.stub_cls = _stub_class()

    def _sample(self, timeout, config=None, team=False, n=60):
        values = []
        for _ in range(n):
            task = self.stub_cls(config, team=team)
            task.sleep(timeout)
            values.append(task.slept[0])
        return values

    def test_small_waits_pass_through(self):
        self.assertEqual(self._sample(0.04, n=5), [0.04] * 5)

    def _pinned(self, timeout, config=None, team=False, z=2.0, wander=True):
        """钉死随机源做一次等待：节拍抖动恒取 z 个 σ，走神停顿恒做（wander=False 恒不做）、
        做了取上限 0.6 秒。返回 (节拍抖动实际用到的 σ 列表, 实际睡的秒数)。"""
        import src.tasks.mixins.humanize as hm
        sigmas = []
        fixed = SimpleNamespace(gauss=lambda mu, sigma: sigmas.append(sigma) or (mu + z * sigma),
                                random=lambda: 0.0 if wander else 1.0,
                                uniform=lambda a, b: b)
        task = self.stub_cls(config, team=team)
        with patch.object(hm, 'random', fixed):
            task.sleep(timeout)
        return sigmas, task.slept[0]

    def test_mid_waits_stay_in_band(self):
        """单人 1 秒等待的两头：节拍抖动取到 +2σ 又走了神是最长的时候，仍在带内；取到
        −2σ 是最短的时候，不低于下限。"""
        sigmas, value = self._pinned(1.0)
        self.assertEqual(sigmas, [0.15])
        self.assertAlmostEqual(value, math.exp(0.30) + 0.6)        # ≈1.95
        self.assertGreater(value, 1.15)
        self.assertLess(value, 2.1)
        sigmas, value = self._pinned(1.0, z=-2.0, wander=False)
        self.assertAlmostEqual(value, math.exp(-0.30))            # ≈0.74
        self.assertGreaterEqual(value, 0.5)

    def test_solo_mean_close_to_one(self):
        values = self._sample(2.0, n=200)
        mean = sum(values) / len(values)
        self.assertLess(abs(mean - 2.0), 0.3)

    def test_team_session_half_amplitude(self):
        """多人会话的节拍抖动减半到 σ=0.08（这里先不算走神停顿）：取到 ±2σ 都落在 0.75~1.3。"""
        sigmas, value = self._pinned(1.0, team=True, wander=False)
        self.assertEqual(sigmas, [0.08])
        self.assertAlmostEqual(value, math.exp(0.16))             # ≈1.17
        self.assertLess(value, 1.3)
        sigmas, value = self._pinned(1.0, team=True, z=-2.0, wander=False)
        self.assertAlmostEqual(value, math.exp(-0.16))            # ≈0.85
        self.assertGreaterEqual(value, 0.75)

    def test_long_wait_only_grows(self):
        values = self._sample(40, n=30)
        self.assertGreaterEqual(min(values), 40.0)
        self.assertLessEqual(max(values), 40 * 1.16)

    def test_user_status_team_gets_half(self):
        """身份不是「单人」时与整任务多人同口径：σ 用 0.08。"""
        for role in ('队长', '队员', '自动匹配', '公开组队'):
            with self.subTest(role=role):
                self.assertEqual(self._pinned(1.0, config={'UserStatus': role}, wander=False),
                                 ([0.08], math.exp(0.16)))
        self.assertEqual(self._pinned(1.0, config={'UserStatus': '单人'})[0], [0.15])
        self.assertEqual(self._pinned(1.0, config={'UserStatus': '队长'}, team=True)[0], [0.08])

    def _pinned_sleep(self, timeout, config=None, team=False):
        """钉死随机源：节拍抖动取中位（高斯 0），走神判定恒成立、停顿取上限 0.6 秒。"""
        return self._pinned(timeout, config, team, z=0.0)[1]

    def test_mind_wandering_pause_in_every_session(self):
        """走神停顿是仿人类行为，和摸鱼不是一回事：单人、多人玩法任务、身份不是「单人」
        时照样会走神，也不看「Humanize Enable」；不到 0.8 秒的等待本来就不走神。"""
        sessions = [(False, None), (False, {'UserStatus': '单人'}), (True, {'UserStatus': '单人'})]
        sessions += [(False, {'UserStatus': role, 'Humanize Enable': enable})
                     for role in ('队长', '队员', '自动匹配', '公开组队') for enable in (True, False)]
        for team, config in sessions:
            with self.subTest(team=team, config=config):
                self.assertAlmostEqual(self._pinned_sleep(1.0, config, team), 1.6)      # 1.0 + 走神 0.6
        self.assertAlmostEqual(self._pinned_sleep(0.7), 0.7)
        self.assertAlmostEqual(self._pinned_sleep(0.7, {'UserStatus': '队长'}), 0.7)


@requires_ok
class BoxJitterTest(unittest.TestCase):
    """Box.relative_with_variance：二维独立高斯，钳位盒内，x/y 不相关。"""

    def _sample_points(self, width=200, height=40, n=80):
        from src.bootstrap import install_humanize_input_fix
        install_humanize_input_fix()
        from ok.feature.Box import Box
        box = Box(1000, 500, width, height, name='t')
        return [box.relative_with_variance() for _ in range(n)]

    def test_points_inside_box(self):
        for x, y in self._sample_points():
            self.assertTrue(1001 <= x <= 1199, x)
            self.assertTrue(501 <= y <= 539, y)

    def test_x_and_y_independent(self):
        points = self._sample_points()
        xs = sorted(x - 1100 for x, _ in points)
        ys = sorted(y - 520 for _, y in points)
        # 抖动真实生效：x/y 方向都有明显散布（旧实现 ±0.1px 取整后恒为 0）
        self.assertGreater(xs[-1] - xs[0], 8)
        self.assertGreater(ys[-1] - ys[0], 4)
        # x/y 不相关：同一落点的 x 偏移与 y 偏移不应同号同值成对出现
        corr = sum(1 for (x, y) in points if x != 1100 and y != 520)
        self.assertGreater(corr, 5)

    def test_tiny_box_clamped(self):
        for x, y in self._sample_points(width=6, height=4, n=30):
            self.assertTrue(1001 <= x <= 1005, x)
            self.assertTrue(501 <= y <= 503, y)


@requires_ok
class InteractionPressTest(unittest.TestCase):
    """adb/nemu/PostMessage 三条链路的按压时长与命令形态。"""

    def _adb_interaction(self, packages=None, nemu=False):
        from src.bootstrap import install_adb_input_fix, install_humanize_input_fix
        install_adb_input_fix()
        install_humanize_input_fix()
        from ok.device.interaction_methods.adb import ADBInteraction
        from ok.device.capture_methods.nemu_ipc import NemuIpcCaptureMethod

        class FakeDevice:
            serial = '127.0.0.1:16384'

        presses = []
        capture = NemuIpcCaptureMethod.__new__(NemuIpcCaptureMethod) if nemu else object()

        if nemu:
            class FakeNemu:
                def down(self, x, y):
                    presses.append(('down', x, y))

                def up(self):
                    presses.append(('up',))

            capture.nemu_impl = FakeNemu()

        dm = type('DM', (), {})()
        dm.packages = packages
        dm.device = FakeDevice()
        dm.cmds = []
        dm.shell_device = lambda device, cmd, encoding=None, timeout=10: dm.cmds.append(cmd) or ''
        dm.shell = lambda cmd, **kw: dm.shell_device(dm.device, cmd, **kw)
        inter = ADBInteraction(dm, capture, 0, 0)
        return inter, dm, presses

    def test_adb_shell_click_has_press_duration(self):
        with patch('time.sleep'):
            inter, dm, _ = self._adb_interaction(packages=['com.netease.onmyoji'])
            inter.click(300, 400)
        m = re.fullmatch(r"input(?: -d \d+)? swipe 300 400 (-?\d+) (-?\d+) (\d+)", dm.cmds[-1])
        self.assertIsNotNone(m, dm.cmds)
        self.assertTrue(60 <= int(m.group(3)) <= 160, dm.cmds[-1])
        self.assertTrue(all(abs(int(m.group(i)) - start) <= 2 for i, start in ((1, 300), (2, 400))),
                        dm.cmds[-1])

    def test_nemu_click_press_range(self):
        with patch('time.sleep') as fake_sleep:
            inter, _, presses = self._adb_interaction(nemu=True)
            inter.click(120, 240)
        self.assertEqual(presses, [('down', 120, 240), ('up',)])
        sleeps = [c.args[0] for c in fake_sleep.call_args_list]
        self.assertTrue(0.06 <= sleeps[0] <= 0.16, sleeps)
        self.assertTrue(0.04 <= sleeps[1] <= 0.10, sleeps)

    def test_nemu_swipe_point_delays_vary(self):
        with patch('time.sleep') as fake_sleep:
            inter, _, presses = self._adb_interaction(nemu=True)
            inter.swipe(0, 0, 0, 600, 500)  # 500ms 竖滑
        downs = [p for p in presses if p[0] == 'down']
        self.assertGreaterEqual(len(downs), 20)
        delays = [c.args[0] for c in fake_sleep.call_args_list[:-2]]  # 去掉收尾两段
        self.assertGreater(len(set(round(d, 4) for d in delays)), 5)  # 节拍不恒定
        self.assertTrue(all(0.0025 <= d <= 0.045 for d in delays), max(delays))

    def test_post_message_click_press(self):
        from src.bootstrap import install_humanize_input_fix
        install_humanize_input_fix()
        from ok.device.interaction_methods.post_message import PostMessageInteraction

        inter = PostMessageInteraction.__new__(PostMessageInteraction)
        posts = []
        inter.move = lambda x, y: (int(y) << 16) | int(x)
        inter.post = lambda msg, wp, lp: posts.append(msg)
        with patch('time.sleep') as fake_sleep:
            inter.click(90, 130)
        self.assertEqual(posts, [0x0201, 0x0202])  # WM_LBUTTONDOWN / UP
        sleeps = [c.args[0] for c in fake_sleep.call_args_list]
        self.assertTrue(0.02 <= sleeps[0] <= 0.06, sleeps)   # 移动→按下反应停顿
        self.assertTrue(0.05 <= sleeps[1] <= 0.13, sleeps)   # 按压时长

    def test_post_message_send_key_press(self):
        from src.bootstrap import install_humanize_input_fix
        install_humanize_input_fix()
        from ok.device.interaction_methods.post_message import PostMessageInteraction

        inter = PostMessageInteraction.__new__(PostMessageInteraction)
        inter._last_key_log_times = {}
        keys = []
        inter.send_key_down = lambda key, activate=True: keys.append(('down', key))
        inter.send_key_up = lambda key: keys.append(('up', key))
        with patch('time.sleep') as fake_sleep:
            inter.send_key('KEYCODE_BACK')
        self.assertEqual(keys, [('down', 'KEYCODE_BACK'), ('up', 'KEYCODE_BACK')])
        self.assertTrue(0.05 <= fake_sleep.call_args_list[0].args[0] <= 0.13)


@requires_ok
class ProcessDisguiseTest(unittest.TestCase):
    """进程伪装：解释器副本复制/复用与启动换壳。"""

    def _fake_pythonw_dir(self):
        tmp = Path(tempfile.mkdtemp())
        pydir = tmp / 'python'
        pydir.mkdir()
        src = pydir / 'pythonw.exe'
        src.write_bytes(b'MZ-fake-pythonw')
        return tmp, pydir, src

    def test_ensure_disguised_exe_copies_and_reuses(self):
        from src.instances import _DISGUISED_EXE_NAME, ensure_disguised_exe
        tmp, pydir, src = self._fake_pythonw_dir()
        with patch('sys.executable', str(src)):
            out = ensure_disguised_exe()
            self.assertEqual(Path(out), pydir / _DISGUISED_EXE_NAME)
            self.assertTrue(Path(out).exists())
            self.assertEqual(Path(out).read_bytes(), b'MZ-fake-pythonw')
            # 再次调用直接复用
            self.assertEqual(ensure_disguised_exe(), out)

    def test_ensure_disguised_exe_skips_console_python(self):
        from src.instances import ensure_disguised_exe
        tmp, pydir, _ = self._fake_pythonw_dir()
        console = pydir / 'python.exe'
        console.write_bytes(b'MZ-console')
        with patch('sys.executable', str(console)):
            self.assertIsNone(ensure_disguised_exe())
        self.assertFalse((pydir / '工具箱.exe').exists())

    def test_relaunch_swaps_to_disguised_exe(self):
        from src import bootstrap
        tmp, pydir, src = self._fake_pythonw_dir()
        entry = tmp / 'main.py'
        entry.write_text('', encoding='utf-8')
        popped = []
        exits = []
        with patch('sys.executable', str(src)), \
                patch('sys.argv', [str(entry), '--instance', '2']), \
                patch('subprocess.Popen', side_effect=lambda args, **kw: popped.append(args)), \
                patch('sys.exit', side_effect=exits.append):
            bootstrap.maybe_relaunch_disguised()
        self.assertEqual(len(popped), 1)
        exe, entry_arg, *rest = popped[0]
        self.assertEqual(Path(exe).name, '工具箱.exe')
        self.assertEqual(entry_arg, 'main.py')          # 相对入口：命令行不带安装路径
        self.assertEqual(rest, ['--instance', '2'])
        self.assertEqual(Path(exe).parent, pydir)
        self.assertTrue(exits)                          # 旧进程退出

    def test_relaunch_skips_debug_and_console(self):
        from src import bootstrap
        tmp, pydir, src = self._fake_pythonw_dir()
        debug_entry = tmp / 'main_debug.py'
        debug_entry.write_text('', encoding='utf-8')
        with patch('sys.executable', str(src)), \
                patch('sys.argv', [str(debug_entry)]), \
                patch('subprocess.Popen') as fake_popen:
            bootstrap.maybe_relaunch_disguised()
            self.assertFalse(fake_popen.called)
        console = pydir / 'python.exe'
        console.write_bytes(b'MZ-console')
        entry = tmp / 'main.py'
        entry.write_text('', encoding='utf-8')
        with patch('sys.executable', str(console)), \
                patch('sys.argv', [str(entry)]), \
                patch('subprocess.Popen') as fake_popen:
            bootstrap.maybe_relaunch_disguised()
            self.assertFalse(fake_popen.called)

    def test_pynput_send_key_press(self):
        from src.bootstrap import install_humanize_input_fix
        install_humanize_input_fix()
        from ok.device.interaction_methods.pynput import PynputInteraction

        inter = PynputInteraction.__new__(PynputInteraction)
        inter.clickable = lambda: True
        pressed = []
        controller = type('Ctl', (), {'press': lambda o, k: pressed.append(('down', k)),
                                      'release': lambda o, k: pressed.append(('up', k))})()
        inter._key_controller = lambda key: (controller, key)
        with patch('time.sleep') as fake_sleep:
            inter.send_key('KEYCODE_BACK')
        self.assertEqual(pressed, [('down', 'KEYCODE_BACK'), ('up', 'KEYCODE_BACK')])
        self.assertTrue(0.05 <= fake_sleep.call_args_list[0].args[0] <= 0.13)

    def test_pynput_swipe_step_jitter(self):
        from src.bootstrap import install_humanize_input_fix
        install_humanize_input_fix()
        from ok.device.interaction_methods.pynput import PynputInteraction

        inter = PynputInteraction.__new__(PynputInteraction)
        positions = []
        inter.capture = type('C', (), {'get_abs_cords': lambda c, x, y: (x, y)})()

        class Ctl:
            def press(self, b):
                positions.append(('down', None))

            def release(self, b):
                positions.append(('up', None))

        ctl = Ctl()
        # 用 property 捕获 position 赋值
        type(ctl).position = property(lambda o: None, lambda o, v: positions.append(('move', v)))
        with patch('pynput.mouse.Controller', return_value=ctl),                 patch('time.sleep') as fake_sleep:
            inter.swipe(0, 0, 0, 300, 300)
        moves = [v for kind, v in positions if kind == 'move']
        self.assertGreaterEqual(len(moves), 3)
        delays = [c.args[0] for c in fake_sleep.call_args_list if c.args]
        step = [d for d in delays if 0.005 <= d <= 0.016]
        self.assertGreater(len(step), 0)
        self.assertGreater(len(set(round(d, 4) for d in step)), 1)  # 步间隔有抖动


if __name__ == '__main__':
    unittest.main()
