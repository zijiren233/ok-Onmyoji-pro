"""弹窗巡检（HomeNavMixin.sweep_prompts）桩单测。

不启动窗口、不截图、不连接游戏：识别器/处理函数都是可编程桩，断言同帧识别（一轮里所有
识别器读的是同一张新帧）、按登记顺序定优先、每个弹窗只处理一次、连续两张新帧读到才动手
（弹窗展开动画中途文字可读而按钮未注册点击）、迟到的弹窗仍能收到、都没有时等满窗口收工、
收掉一个之后其余的只再留一小段、调用方报这一页已经离开就收工。
需 ok-script 框架环境运行（缺失时整模块跳过）。
"""
import os
import sys
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from tests._support import OK_AVAILABLE, requires_ok as _requires_ok

if OK_AVAILABLE:
    from unittest.mock import patch

    from src.tasks.mixins.navigation import HomeNavMixin
    from tests.test_team_hub import FakeFrame, _make_fake


class _Clock:
    """每读一次时钟前进一个轮询间隔（0.3 秒）。"""

    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        self.now += 0.3
        return self.now


@_requires_ok
class SweepPromptsTest(unittest.TestCase):
    def _task(self):
        t = _make_fake(HomeNavMixin)
        self.clock = _Clock()
        t.frame = FakeFrame()
        t.sleep = lambda seconds: setattr(t, 'frame', FakeFrame())   # 每次轮询换一张新帧
        return t

    def _sweep(self, t, prompts, wait=6, **kw):
        with patch('src.tasks.mixins.navigation.time', self.clock):
            return t.sweep_prompts(prompts, wait=wait, **kw)

    def test_every_detector_reads_the_same_frame_and_registration_order_wins(self):
        t = self._task()
        seen, handled = [], []

        def detector(name):
            def detect(frame):
                seen.append((name, frame))
                return name if self.clock.now >= 1.0 else None   # 一秒后两个弹窗同时出现
            return detect

        prompts = [(name, detector(name), lambda token, frame: handled.append(token))
                   for name in ('乙', '甲')]      # 同时在场：先登记的先处理
        self.assertEqual(self._sweep(t, prompts), ['乙', '甲'])
        self.assertEqual(handled, ['乙', '甲'])
        # 弹窗出现前的每一轮里两个识别器读的是同一张帧；认出「乙」的那一轮不再往下认「甲」
        idle_passes = [frame for _, frame in seen[:6]]
        self.assertEqual(len({id(frame) for frame in idle_passes[0::2]}), 3)
        self.assertEqual(idle_passes[0::2], idle_passes[1::2])
        # 「乙」要连续两张新帧读到才处理（中间那轮不再往下认「甲」），处理后下一轮才轮到「甲」
        self.assertEqual([name for name, _ in seen[6:9]], ['乙', '乙', '甲'])

    def test_each_prompt_is_handled_only_once_and_the_sweep_ends_early(self):
        t = self._task()
        calls = []
        prompts = [('一直都在', lambda frame: 'x', lambda token, frame: calls.append(token))]
        self.assertEqual(self._sweep(t, prompts), ['一直都在'])
        self.assertEqual(calls, ['x'])
        self.assertLess(self.clock.now, 6)          # 处理完就收工，不再等到超时

    def test_no_prompt_waits_out_the_window(self):
        t = self._task()
        prompts = [('从不出现', lambda frame: None, lambda *a: self.fail('没有弹窗不该处理'))]
        self.assertEqual(self._sweep(t, prompts), [])
        self.assertGreaterEqual(self.clock.now, 6)
        self.assertLess(self.clock.now, 6 + 0.3 * 3)

    def test_a_prompt_must_show_on_two_fresh_frames(self):
        """只在一张帧上一闪而过的文字不下手（展开动画中途）；stable=1 可放宽。"""
        t = self._task()
        flashes = iter(['x', None, None, None, None])

        def handle(*a):
            self.fail('单帧命中不该处理')

        self.assertEqual(self._sweep(t, [('一闪', lambda frame: next(flashes, None), handle)], wait=0.9), [])
        t = self._task()
        with patch('src.tasks.mixins.navigation.time', self.clock):
            self.assertEqual(t.sweep_prompts([('一闪', lambda frame: 'x', lambda *a: None)],
                                             wait=0.9, stable=1), ['一闪'])

    def test_a_late_prompt_is_still_caught_before_the_window_closes(self):
        t = self._task()

        def detect(frame):
            return 'x' if self.clock.now >= 4.5 else None

        self.assertEqual(self._sweep(t, [('迟到的', detect, lambda *a: None)]), ['迟到的'])

    def test_after_one_prompt_is_handled_the_rest_only_get_a_short_tail(self):
        """收掉一个弹窗后其余登记项只再等 tail 秒：两边的询问都登记了、只会来一种
        （自动匹配的默认邀请/默认接受），处理掉来的那种就收工，不陪另一种等满窗口。"""
        t = self._task()
        prompts = [('默认接受', lambda frame: None, lambda *a: self.fail('队员侧的询问不会来')),
                   ('默认邀请', lambda frame: 'x', lambda *a: None)]
        self.assertEqual(self._sweep(t, prompts, wait=30), ['默认邀请'])
        self.assertGreaterEqual(self.clock.now, 3)      # 同拨叠着的其余弹窗还有机会
        self.assertLess(self.clock.now, 6)

    def test_a_prompt_revealed_behind_the_handled_one_is_still_swept(self):
        """关掉前一个才露出来的弹窗（同拨叠着）照常处理：tail 从上一个处理完算起。"""
        t = self._task()
        closed = []

        def close_first(token, frame):
            closed.append(1)
            self.clock.now += 5          # 处理本身花时间（点默认、点确定）

        prompts = [('发现宝藏', lambda frame: 'x', close_first),
                   ('默认邀请', lambda frame: 'x' if closed else None, lambda *a: closed.append(2))]
        self.assertEqual(self._sweep(t, prompts, wait=0.9), ['发现宝藏', '默认邀请'])
        self.assertEqual(closed, [1, 2])

    def test_a_frozen_frame_does_not_hang_the_sweep(self):
        """帧不再刷新时靠超时收工，不会空转。"""
        t = self._task()
        t.sleep = lambda seconds: None
        self.assertEqual(self._sweep(t, [('不出', lambda frame: None, lambda *a: None)], wait=1.5), [])

    def test_the_sweep_ends_once_the_page_is_gone(self):
        """调用方说这一页已经离开（队员还在收弹窗，房主已经开战）：同样连两帧成立才收工，
        不陪还没来的弹窗等满窗口；只在一帧上闪一下的不算。弹窗压在战斗页上、或离页之后
        才露出来的，照常收掉，不因为已经离页就丢下它。"""
        prompts = [('不会来了', lambda frame: None, lambda *a: self.fail('离页后不该再处理'))]
        t = self._task()
        self.assertEqual(self._sweep(t, prompts, wait=30, gone=lambda: self.clock.now >= 3), [])
        self.assertGreaterEqual(self.clock.now, 3)
        self.assertLess(self.clock.now, 6)
        t = self._task()
        flashes = iter([True])
        self.assertEqual(self._sweep(t, prompts, wait=1.5, gone=lambda: next(flashes, False)), [])
        self.assertGreaterEqual(self.clock.now, 1.5)
        t = self._task()
        self.assertEqual(self._sweep(t, [('压在战斗上的弹窗', lambda frame: 'x', lambda *a: None)],
                                     wait=1.5, gone=lambda: True), ['压在战斗上的弹窗'])
        t = self._task()
        late = iter([None])                         # 离页之后才露出来的弹窗同样照常收掉
        self.assertEqual(self._sweep(t, [('晚来一步的弹窗', lambda frame: next(late, 'x'), lambda *a: None)],
                                     wait=1.5, gone=lambda: True), ['晚来一步的弹窗'])


if __name__ == "__main__":
    unittest.main()
