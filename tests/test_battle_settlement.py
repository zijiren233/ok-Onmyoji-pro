import time
from unittest.mock import Mock, patch

from tests._vision_frames import VisionFrameTest


class BattleSettlementFrameTest(VisionFrameTest):
    def battle(self, first, clicks=(), cls=None):
        from src.tasks.BaseBattleTask import BaseBattleTask

        self.set_frame(first)
        task = self.task(cls or BaseBattleTask)
        task.sleep = task.snapshot = Mock()

        def replay(check, time_out=0, **_):
            deadline = time.monotonic() + (time_out or 2)
            while time.monotonic() < deadline:
                self.executor.frame = self.executor.frame.copy()
                if result := check():
                    return result
            return None

        task.wait_until = replay
        next_pages = iter(clicks)
        task.click_rect_random = task.click_box = task.click = Mock(
            side_effect=lambda *a, **kw: self.set_frame(next(next_pages)))
        return task

    def test_entry_recognizes_reward_without_victory_banner(self):
        for page in ('67', '194'):
            with self.subTest(page=page):
                task = self.battle(page)
                self.assertEqual(task.battle_entry_state(), 'settled')
                task.click.assert_not_called()

    def test_experience_page_and_streak_reward_are_one_victory(self):
        task = self.battle('195', ('194', '193'))
        self.assertEqual(task.Find_finish(1), 1)
        self.assertEqual(task.click.call_count, 2)
        self.assertEqual(task._stat_dict, {'win': 1})

    def test_continue_prompt_without_battle_evidence_is_not_a_win(self):
        task = self.battle('179')
        self.assertEqual(task.Find_finish(1), 3)
        task.click.assert_not_called()

    def test_victory_waits_through_transition_for_delayed_reward(self):
        task = self.battle('66', ('193', '193'))
        reads = 0
        original = task._settlement_page

        def read(**kwargs):
            nonlocal reads
            if task.click.call_count == 1:
                reads += 1
                if reads == 2:   # 观察窗的契约：转场一拍即接续，下一拍必须接住奖励页
                    self.set_frame('67')
            return original(**kwargs)

        task._settlement_page = read
        self.assertEqual(task.Find_finish(1), 1)
        self.assertEqual(task.click.call_count, 2)

    def test_sekiji_team_victory_banner_higher_than_legacy_box(self):
        """石距组队胜利页：横幅比常规结算高约 8% 高度（帧 340 实测模板 0.997 但
        旧搜索框上缘裁掉），LV 行也整体上移——两路识别都必须接住。"""
        task = self.battle('340', ('193',))
        self.assertEqual(task.Find_finish(1), 1)
        self.assertEqual(task.click.call_count, 1)

    def test_stuck_reward_stops_without_recording_victory(self):
        task = self.battle('194', ('194',) * 8)
        self.assertEqual(task.Find_finish(1), 3)
        self.assertEqual(task.click.call_count, 8)   # 全局预算 8 次，用尽后扫描仍见奖励页才算未关闭
        self.assertEqual(task._stat_dict, {'timeout_fight': 1})

    def test_frame_drift_does_not_block_close_verdict(self):
        """检测期间画面推进（多段 OCR 慢于采集）不得阻断净空计数——探索经验结算
        tip 页曾因此「净空两帧」凑不齐，误报结算未确认并中止探索段。"""
        task = self.battle('195', ('194', '193'))
        original = task._settlement_page

        def drifting_read(**kwargs):
            self.executor.frame = self.executor.frame.copy()   # 检测期间帧推进
            return original(**kwargs)

        task._settlement_page = drifting_read
        self.assertEqual(task.Find_finish(1), 1)
        self.assertEqual(task.click.call_count, 2)

    def test_unrelated_continue_after_victory_is_left_for_its_owner(self):
        task = self.battle('66', ('179',))
        # patch 的是共享 time 模块，时钟桩必须给递增序列（replay 也走同一 monotonic）
        stamps = iter(t * 0.1 for t in range(1000))
        with patch('src.tasks.mixins.battle_settlement.time.monotonic',
                   side_effect=lambda: next(stamps)):
            self.assertEqual(task.Find_finish(1), 1)
        task.click.assert_called_once()

    def test_exit_text_cannot_authorize_button_on_another_frame(self):
        task = self.battle('276')
        original = task.ocr

        def read(**kwargs):
            found = original(**kwargs)
            if kwargs['match'] is task.BATTLE_EXIT_PROMPT_RE:
                self.set_frame('266')
            return found

        task.ocr = read
        self.assertIsNone(task._exit_confirmation())
        task.click.assert_not_called()

    def test_only_battle_exit_dialog_allows_confirm(self):
        for page in ('05', '266', '286', '60', '61', '276'):
            with self.subTest(page=page):
                task = self.battle(page)
                task.click_rect_random = Mock()
                confirmed = {'done': False}
                orig_confirmation = task._exit_confirmation

                def confirmation_after_click(*args, **kwargs):
                    # 点中确定/确认后弹窗消失（真实行为）：消失类信号依赖此建模
                    return None if confirmed['done'] else orig_confirmation(*args, **kwargs)

                task._exit_confirmation = confirmation_after_click
                task.click_box = Mock(side_effect=lambda box=None, **kw:
                                      confirmed.__setitem__('done', True)
                                      if getattr(box, 'name', '') in ('确定', '确认') else None)
                self.assertEqual(task._exit_via_topleft_confirm(), page in ('61', '276'))
                self.assertEqual(task.click_box.called, page in ('61', '276'))
