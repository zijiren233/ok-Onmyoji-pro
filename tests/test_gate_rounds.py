# -*- coding: utf-8 -*-
"""阴界之门从顶部轮次判断提前退出；打满和提前退出都经过游戏结算。"""
import unittest

from tests._support import OK_AVAILABLE
from tests.test_team_hub import FakeFrame, FakePrimitives

if not OK_AVAILABLE:
    raise unittest.SkipTest('需要 ok-script 框架')

from src.tasks.BaseBattleTask import BaseBattleTask
from src.tasks.GateTask import GateTask

DRUM = (0.91, 0.85, '准备')
TITLE = (0.49, 0.09, '阴界之门')
SETTLE = (0.727, 0.403, '共击退了51轮妖怪')
CONFIRM = (0.589, 0.607, '确定')   # 退出确认弹窗「确定」（POPUP_OK_BOX 内，实机 19:27）
# 中心按 3 位小数取整：桩 click_relative 落账同口径取整，两边才能精确相等
EXIT_CENTER = (round((BaseBattleTask.BATTLE_EXIT_RECT[0] + BaseBattleTask.BATTLE_EXIT_RECT[2]) / 2, 3),
               round((BaseBattleTask.BATTLE_EXIT_RECT[1] + BaseBattleTask.BATTLE_EXIT_RECT[3]) / 2, 3))
CONTINUE_CENTER = (0.51, 0.89)     # 结算页点屏幕继续矩形中心


class GateReadyLoopTest(unittest.TestCase):
    """提前退出和自然结算都要确认游戏的结算页面。"""

    def _task(self, texts):
        class FakeGate(FakePrimitives, GateTask):
            frame = None

        task = FakeGate()
        task.frame = FakeFrame()
        task.texts = list(texts)
        task._enabled = True
        task.config = {"BattleTime": 300}
        task.trigger_count = 2
        task.order = []
        task.warnings = []
        task.log_warning = lambda msg, **kw: task.warnings.append(msg)
        task.infos = []
        task.log_info = lambda msg, **kw: task.infos.append(msg)
        task.change_auto = lambda: task.order.append('auto')
        task._read_ready_drum = lambda rect, **_: (next(iter(task.ocr(match='准备', box=rect)), None), False)
        return task

    def _wait_drum_confirmations(self, task, condition):
        for _ in range(2):
            task.frame = FakeFrame()
            self.assertIsNone(condition())
        task.frame = FakeFrame()
        return condition()

    def test_target_reached_exits_and_settles(self):
        task = self._task([DRUM])
        frames = iter(['第36轮', '第39轮', '第36轮', '第37轮', '', '第37轮', '第37轮'])
        observed = []

        def wait_until(condition, **_):
            if task.texts == [DRUM]:
                return self._wait_drum_confirmations(task, condition)
            if task.texts == [(0.455, 0.04, '第1轮')]:
                for current in frames:
                    task.texts = [(0.455, 0.04, current)]
                    observed.append(current)
                    if state := condition():
                        return state
            return condition()
        task.wait_until = wait_until

        def on_click(kind, key):
            k = (round(key[0], 3), round(key[1], 3)) if kind == 'rel' else key
            if kind == 'box' and key == '准备':
                task.texts = [(0.455, 0.04, '第1轮')]
            if kind == 'rel' and k == EXIT_CENTER:
                task.texts = [(0.50, 0.395, '退出后根据当前消灭数立即结算奖励，但今日将无法再参与阴界之门'), CONFIRM]
            if kind == 'box' and key == '确定':
                task.texts.append(SETTLE)    # 确认退出后落模式结算页
            if kind == 'rel' and k == CONTINUE_CENTER:
                task.texts.append(TITLE)     # 点屏幕继续后回主界面

        task.on_click = on_click
        res = task._ready_loop(target=36)
        self.assertTrue(res)
        self.assertEqual(observed, ['第36轮', '第39轮', '第36轮', '第37轮', '', '第37轮', '第37轮'])
        names = task.clicks
        self.assertIn(('box', '确定'), names)
        self.assertEqual(names.count(('rel', EXIT_CENTER)), 1)      # 左上退出按钮一次
        self.assertEqual(names.count(('rel', CONTINUE_CENTER)), 1)  # 结算页点屏幕继续一次
        # 顺序：退出按钮 → 确定 → 屏幕继续
        self.assertLess(names.index(('rel', EXIT_CENTER)), names.index(('box', '确定')))
        self.assertLess(names.index(('box', '确定')), names.index(('rel', CONTINUE_CENTER)))

    def test_unrelated_confirm_after_target_is_left_alone(self):
        task = self._task([(0.455, 0.04, '第37轮')])
        def wait_until(condition, **_):
            return condition() or condition()
        task.wait_until = wait_until
        task.on_click = lambda kind, key: setattr(task, 'texts', [CONFIRM, (0.50, 0.395, '确认退出探索吗？')])
        self.assertFalse(task._ready_loop(target=36))
        self.assertNotIn(('box', '确定'), task.clicks)

    def test_mode_settlement_wins_over_round_marker(self):
        task = self._task([(0.455, 0.04, '第37轮'), SETTLE])
        task.wait_until = lambda condition, **_: condition() or condition()
        task.on_click = lambda kind, key: task.texts.append(TITLE) if key == CONTINUE_CENTER else None
        self.assertTrue(task._ready_loop(target=36))
        self.assertNotIn(('rel', EXIT_CENTER), task.clicks)

    def test_exit_confirmation_rejects_a_frame_change_after_reading_the_prompt(self):
        task = self._task([(0.455, 0.04, '第37轮')])
        task.wait_until = lambda condition, **_: condition() or condition()
        prompt = (0.50, 0.395, '退出后根据当前消灭数立即结算奖励，但今日将无法再参与阴界之门')
        task.on_click = lambda *_: setattr(task, 'texts', [prompt, CONFIRM])
        original_read = task.ocr
        checked_frames = []

        def ocr(**kwargs):
            hits = original_read(**kwargs)
            if kwargs['box'] == task.EXIT_TEXT_BOX and any(hit.name == prompt[2] for hit in hits):
                checked_frames.append(kwargs['frame'])
                task.frame = FakeFrame()
                task.texts = [(0.50, 0.395, '确认切换阵容？'), CONFIRM]
            if kwargs.get('match') == '确定':
                self.assertIs(kwargs['frame'], checked_frames[-1])
            return hits

        task.ocr = ocr
        self.assertFalse(task._watch_target(36))
        self.assertEqual(len(checked_frames), 1)
        self.assertNotIn(('box', '确定'), task.clicks)

    def test_natural_end_settlement_clicked(self):
        for target in (0, 70):
            with self.subTest(target=target):
                task = self._task([DRUM])
                def on_click(kind, key):
                    if key == '准备':
                        task.texts = [(0.455, 0.04, '第70轮')]
                    elif key == CONTINUE_CENTER:
                        task.texts = [TITLE]
                def wait_until(condition, **_):
                    if task.texts == [DRUM]:
                        return self._wait_drum_confirmations(task, condition)
                    self.assertIsNone(condition())
                    self.assertIsNone(condition())
                    task.texts = [SETTLE]
                    return condition()
                task.on_click = on_click
                task.wait_until = wait_until
                self.assertTrue(task._ready_loop(target))
                self.assertNotIn(('rel', EXIT_CENTER), task.clicks)
                self.assertIn(('rel', CONTINUE_CENTER), task.clicks)
                self.assertEqual(task.warnings, [])

    def test_delayed_entry_can_show_ready_battle_or_settlement(self):
        for first_page in ([DRUM], [(0.455, 0.04, '第36轮')], [SETTLE]):
            with self.subTest(page=first_page):
                task = self._task([])
                task._watch_target = lambda target: target == 36

                def wait_until(condition, **_):
                    self.assertIsNone(condition())
                    task.texts = first_page.copy()
                    if DRUM in first_page:
                        return self._wait_drum_confirmations(task, condition)
                    return condition()

                task.wait_until = wait_until
                def on_click(kind, key):
                    if key == '准备':
                        task.texts = [(0.455, 0.04, '第36轮')]
                    elif key == CONTINUE_CENTER:
                        task.texts.append(TITLE)

                task.on_click = on_click
                self.assertTrue(task._ready_loop(36))
                self.assertEqual(('box', '准备') in task.clicks, DRUM in first_page)
                self.assertNotIn(('rel', EXIT_CENTER), task.clicks)
                self.assertEqual(task.order, [] if SETTLE in first_page else ['auto'])

    def test_drum_followed_by_settlement_skips_auto(self):
        task = self._task([DRUM])
        task.wait_until = lambda condition, **_: self._wait_drum_confirmations(task, condition)
        task.on_click = lambda kind, key: setattr(task, 'texts', [SETTLE] if key == '准备' else [TITLE])
        self.assertTrue(task._ready_loop(36))
        self.assertEqual(task.clicks, [('box', '准备'), ('rel', CONTINUE_CENTER)])
        self.assertEqual(task.order, [])

    def test_progress_extends_timeout_but_stuck_round_does_not(self):
        from unittest.mock import patch

        task = self._task([])
        task.config['BattleTime'] = 60
        with patch('src.tasks.GateTask.time.monotonic') as clock:
            clock.return_value = 0

            def wait_until(condition, **_):
                for now, number in ((0, 36), (1, 36), (12, 69), (13, 36),
                                    (54, 37), (55, 37), (68, 37), (111, 38), (112, 38), (160, 38)):
                    clock.return_value = now
                    task.texts = [(0.455, 0.04, f'第{number}轮')]
                    self.assertIsNone(condition())
                clock.return_value = 173
                return condition()

            task.wait_until = wait_until
            self.assertFalse(task._watch_target(50))
        self.assertEqual(task.clicks, [])

    def test_gate_map_banner_click_confirms(self):
        """寮活动地图横幅点击走 click_entry_confirm：点击后主界面标题出现即收口。"""
        task = self._task([])
        task.texts.append((0.92, 0.90, '阴界之门 攻打中'))   # 寮活动地图横幅（MAP_BANNER_BOX 内）

        def on_click(kind, key):
            if kind == 'box' and key == '阴界之门 攻打中':
                task.texts.append(TITLE)   # 点击横幅后进主界面

        task.on_click = on_click
        self.assertTrue(task._to_gate_main())
        self.assertIn(('box', '阴界之门 攻打中'), task.clicks)

    def test_stuck_drum_between_rounds_stops_after_three_clicks(self):
        task = self._task([DRUM])

        def replay(check, **_):
            for _ in range(16):
                task.frame = FakeFrame()
                if state := check():
                    return state

        task.wait_until = replay
        self.assertFalse(task._watch_target(51))
        self.assertEqual(task.clicks, [('box', '准备')] * 3)

    def test_title_without_settlement_cannot_complete_a_new_challenge(self):
        task = self._task([TITLE])
        task.Find_finish = lambda bt: self.fail('不应进战斗')
        res = task._ready_loop()
        self.assertFalse(res)
        self.assertNotIn(('ocr', '准备'), task.clicks)
        self.assertNotIn(('rel', EXIT_CENTER), task.clicks)


class GateEntryTest(unittest.TestCase):
    """gate_page 入口编排（HomeNavMixin.enter_lodge_schedule_card 单源，与狭间暗域共用）：
    寮首页入口横幅直达 / 兜底底栏神社排期卡 / 两路都找不到按失败收。"""

    LODGE = (0.5, 0.917, 'YinYang_Lodge')
    SHRINE = (0.705, 0.91, 'YinYang_Shrine')
    ENTRY = (0.3, 0.3, '阴界之门')       # 寮首页入口横幅
    CARD = (0.27, 0.6, '阴界之门')       # 神社排期卡（GATE_CARD_BOX 内）

    def _task(self, features, texts):
        class FakeGate(FakePrimitives, GateTask):
            frame = None

        task = FakeGate()
        task.features = list(features)
        task.texts = list(texts)
        task.order = []
        task.warnings = []
        task.log_warning = lambda msg, **kw: task.warnings.append(msg)
        task._to_gate_main = lambda: task.order.append('main') or True
        return task

    def test_direct_from_guild_home(self):
        """寮首页 OCR 到「阴界之门」入口直接点入：不进神社、不上滑。"""
        task = self._task([self.LODGE], [self.ENTRY])
        self.assertTrue(task.gate_page())
        self.assertEqual(task.order, ['main'])
        self.assertIn(('box', 'YinYang_Lodge'), task.clicks)
        self.assertLess(task.clicks.index(('box', 'YinYang_Lodge')),
                        task.clicks.index(('ocr', '阴界之门')))
        self.assertNotIn(('feature', 'YinYang_Shrine'), task.clicks)
        self.assertEqual(task.swipes, 0)

    def test_shrine_board_fallback(self):
        """寮首页无入口：底栏神社 → 排期卡点入 → 主界面。"""
        task = self._task([self.LODGE, self.SHRINE], [])

        def on_click(kind, key):
            if kind == 'feature' and key == 'YinYang_Shrine':
                task.texts.append(self.CARD)       # 进神社后才看得见排期卡

        task.on_click = on_click
        self.assertTrue(task.gate_page())
        self.assertEqual(task.order, ['main'])
        self.assertLess(task.clicks.index(('feature', 'YinYang_Shrine')),
                        task.clicks.index(('ocr', '阴界之门')))

    def test_no_card_anywhere_fails(self):
        """寮首页与神社排期板都没有（不在开放时段）：告警一次、不进主界面、False。"""
        task = self._task([self.LODGE, self.SHRINE], [])
        self.assertFalse(task.gate_page())
        self.assertEqual((task.order, len(task.warnings)), ([], 1))
        self.assertNotIn(('ocr', '阴界之门'), task.clicks)


if __name__ == "__main__":
    unittest.main()
