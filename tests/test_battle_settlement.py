from unittest.mock import Mock, patch

from tests._vision_frames import VisionFrameTest


class BattleSettlementFrameTest(VisionFrameTest):
    def battle(self, first, clicks=(), cls=None):
        from src.tasks.BaseBattleTask import BaseBattleTask

        self.set_frame(first)
        task = self.task(cls or BaseBattleTask)
        task.sleep = task.snapshot = Mock()

        def replay(check, **_):
            for _ in range(4):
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
                if reads == 3:
                    self.set_frame('67')
            return original(**kwargs)

        task._settlement_page = read
        self.assertEqual(task.Find_finish(1), 1)
        self.assertEqual(task.click.call_count, 2)

    def test_stuck_reward_stops_without_recording_victory(self):
        task = self.battle('194', ('194',) * 3)
        self.assertEqual(task.Find_finish(1), 3)
        self.assertEqual(task.click.call_count, 3)   # 缺省同类页预算 3 次
        self.assertEqual(task._stat_dict, {'timeout_fight': 1})

    def test_raid_budget_rides_out_stuck_reward(self):
        from src.tasks.RealmRaidTask import RealmRaidTask

        task = self.battle('194', ('194',) * 5, cls=RealmRaidTask)
        self.assertEqual(task.Find_finish(1), 3)
        self.assertEqual(task.click.call_count, 5)   # 突破调高预算扛聚宝盆动画锁定
        self.assertEqual(task._stat_dict, {'timeout_fight': 1})

    def test_unrelated_continue_after_victory_is_left_for_its_owner(self):
        task = self.battle('66', ('179',))
        with patch('src.tasks.mixins.battle_settlement.time.monotonic', side_effect=range(100)):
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
                task.click_box = Mock()
                self.assertEqual(task._exit_via_topleft_confirm(), page in ('61', '276'))
                self.assertEqual(task.click_box.called, page in ('61', '276'))
