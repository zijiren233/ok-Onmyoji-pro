import unittest
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tests._support import requires_ok
from tests._vision_frames import VisionFrameTest


@requires_ok
class BondlingModeTest(unittest.TestCase):
    def task(self, mode):
        from src.tasks.BondlingTask import BondlingTask

        task = BondlingTask(SimpleNamespace(scene=None), None)
        task.config = {**task.default_config, "Bondling Mode": "中级盘子", "Summon Mode": mode,
                       "AttackNumber": 10}
        task.in_home_and_back = Mock(return_value=True)
        task.Back_Home = Mock(return_value=True)
        task.log_info = task.log_warning = Mock()
        task.Bondling_page = task._goto_area = task._ensure_search_ui = Mock(return_value=True)
        task._daily_capped = task._time_up = task._cap_hit = Mock(return_value=False)
        task._preset_swap_team = Mock(return_value=None)
        task._apply_catch_settings = Mock(return_value=True)
        task._apply_spell_link = Mock()
        task._plate_left = Mock(return_value=4)
        task._run_catch = Mock(return_value='done')
        task.box_of_screen = lambda *bounds: bounds
        task.wait_ocr = Mock(return_value=[SimpleNamespace(name="探查")])
        task.wait_click_ocr = Mock(return_value=True)
        task.Lock_team = Mock(return_value=True)
        task.change_auto = Mock()
        task.click_green = Mock()
        task._wait_battle_entry = Mock(return_value='battle')
        task._grind_rest = Mock()
        task.Find_finish = Mock(return_value=1)
        return task

    def test_invalid_mode_and_failed_navigation_do_not_start_play(self):
        for setting, value in (('Bondling Mode', '失效盘子'), ('Bondling Class', '未知契灵')):
            with self.subTest(setting=setting):
                task = self.task("直接结束")
                task.config[setting] = value
                self.assertFalse(task._run_impl())
                task.in_home_and_back.assert_not_called()
        task = self.task("直接结束")
        task.in_home_and_back.return_value = False
        self.assertFalse(task._run_impl())
        task.Bondling_page.assert_not_called()
        task.in_home_and_back.return_value = True
        task._click_ball_slot = Mock(return_value='empty')
        task.Back_Home.return_value = False
        self.assertFalse(task._run_impl())

    def test_stamina_and_timeout_leave_search_budget_untouched(self):
        from src.tasks.BaseBattleTask import BaseBattleTask

        for reason in ('stamina_before', 'stamina_at_finish', 'no_start', 'timeout'):
            with self.subTest(reason=reason):
                task = self.task("只刷探查")
                task.config.update({'Bondling Mode': '只刷探查', 'AttackNumber': 1})
                if reason == 'stamina_before':
                    task._stamina_recent = Mock(return_value=True)
                elif reason == 'stamina_at_finish':
                    task._stamina_recent = Mock(side_effect=[False, True, True])
                    task.Find_finish.side_effect = lambda limit: BaseBattleTask.Find_finish(task, limit)
                elif reason == 'no_start':
                    task._wait_battle_entry.return_value = 'error'
                else:
                    task.Find_finish.return_value = 3
                self.assertEqual(task._run_impl(), reason.startswith('stamina'))
                self.assertEqual(task.count, 1)
                self.assertEqual(task.Find_finish.call_count, int(reason in ('timeout', 'stamina_at_finish')))
                if reason == 'stamina_before':
                    task.wait_click_ocr.assert_not_called()

    def test_exploration_loss_counts_and_retries_only_with_budget(self):
        for budget in (1, 2):
            with self.subTest(budget=budget):
                task = self.task("探查")
                task.config.update({'Bondling Mode': '只刷探查', 'AttackNumber': budget})
                task.Find_finish.side_effect = [2, 1]
                self.assertTrue(task._run_impl())
                self.assertEqual(task.Find_finish.call_count, budget)
                self.assertEqual(task.count, budget + 1)

    def test_exploration_preset_can_land_at_home_or_in_battle(self):
        for screen in ('search', 'battle', 'result', 'error'):
            with self.subTest(screen=screen):
                task = self.task("探查")
                task.config.update({'Bondling Mode': '只刷探查', 'AttackNumber': 1,
                                    'Explore Preset Enable': True, 'Explore Team Name': '探查队'})
                actions = []
                task.Lock_team.side_effect = lambda *args, **kwargs: actions.append('lock') or True
                task.switch_team_by_page_panel = Mock(side_effect=lambda *a, **kw: actions.append('preset') or True)
                task.wait_click_ocr.side_effect = lambda **kw: actions.append('search') or True
                task._wait_battle_entry.side_effect = [screen, 'battle']
                self.assertEqual(task._run_impl(), screen != 'error')
                self.assertEqual(actions, ['lock', 'preset'] + (['search'] if screen == 'search' else []))
                self.assertEqual(task.Find_finish.call_count, int(screen != 'error'))
                self.assertEqual(task.change_auto.call_count, int(screen in ('search', 'battle')))

    def test_refill_and_capture_recheck_the_lock_on_page_changes(self):
        from src.tasks.BondlingTask import BondlingTask

        task = self.task("探查")
        task.config["AttackNumber"] = 5
        task._click_ball_slot = Mock(side_effect=['empty', 'catch', 'catch', 'empty'])
        task._run_catch = BondlingTask._run_catch.__get__(task)
        task._wait_stone_screen = Mock(side_effect=['catch', 'catch', 'search', 'catch', 'search'])
        task._ensure_catch_ui = task._target_matches = task._confirm_low_plates = Mock(return_value=True)
        task._catch_battle_wait = Mock(return_value=True)
        checks = []

        def lock(box, *, confirm):
            self.assertEqual((box, confirm), (task.LOCK_BOX, 2))
            checks.append(task.count)
            return True

        task.Lock_team.side_effect = lock
        self.assertTrue(task._run_impl())
        self.assertEqual(task.Find_finish.call_count, 2)
        self.assertEqual(task._catch_battle_wait.call_count, 3)
        self.assertEqual(checks, [1, 2, 4, 5])

    def test_search_retries_an_unconfirmed_lock(self):
        task = self.task("探查")
        task.config.update({"Bondling Mode": "只刷探查", "AttackNumber": 3})
        task.Lock_team.side_effect = [False, True]
        self.assertTrue(task._run_impl())
        self.assertEqual(task.Find_finish.call_count, 3)
        self.assertEqual(task.Lock_team.call_count, 2)

    def test_catch_preconditions_stop_before_challenge(self):
        from src.tasks.BondlingTask import BondlingTask

        for reason, ok in (('wrong_target', False), ('unknown_stock', False), ('exhausted', True),
                           ('purchase_error', False), ('spell', False), ('covered', False)):
            with self.subTest(reason=reason):
                task = self.task("直接结束")
                task._run_catch = BondlingTask._run_catch.__get__(task)
                task._click_ball_slot = Mock(return_value='catch')
                task._wait_stone_screen = Mock(return_value='catch')
                task._target_matches = Mock(return_value=reason != 'wrong_target')
                task._ensure_catch_ui = Mock(return_value=reason != 'covered')
                if reason == 'unknown_stock':
                    task._plate_left.return_value = None
                if reason in ('purchase_error', 'exhausted'):
                    task._plate_left.return_value = 0
                    task._try_buy_plate = Mock(return_value='exhausted' if ok else 'error')
                task._apply_spell_link.return_value = reason != 'spell'
                self.assertEqual(task._run_impl(), ok)
                task.wait_click_ocr.assert_not_called()
                task._wait_battle_entry.assert_not_called()

    def test_empty_slot_only_searches_in_the_two_search_modes(self):
        for mode, searches in (("直接结束", 0), ("鸣契石召唤", 0), ("探查", 1), ("优先召唤再探查", 1)):
            with self.subTest(mode=mode):
                task = self.task(mode)
                task._click_ball_slot = Mock(side_effect=['empty', 'catch'])
                self.assertTrue(task._run_impl())
                self.assertEqual(task.Find_finish.call_count, searches)
                self.assertEqual(task._click_ball_slot.call_count, searches + 1)
                self.assertEqual(task._run_catch.call_count, searches)

    def test_direct_end_catches_existing_targets_before_finishing(self):
        task = self.task("直接结束")
        task._click_ball_slot = Mock(side_effect=['catch', 'catch', 'empty'])
        task._run_catch = Mock(return_value='next')
        self.assertTrue(task._run_impl())
        self.assertEqual(task._run_catch.call_count, 2)
        task.Find_finish.assert_not_called()

    def test_exploration_limit_or_missing_button_ends_refill(self):
        for stop in ('budget', 'no_button', 'daily'):
            with self.subTest(stop=stop):
                task = self.task("优先召唤再探查")
                task._click_ball_slot = Mock(side_effect=['empty'])
                if stop == 'budget':
                    task.config["AttackNumber"] = 1
                elif stop == 'daily':
                    task._cap_hit = Mock(return_value=True)
                else:
                    task.wait_ocr = Mock(return_value=[])
                self.assertTrue(task._run_impl())
                self.assertEqual(task.Find_finish.call_count, int(stop == 'budget'))
                task._run_catch.assert_not_called()

    def test_unknown_slot_does_not_trigger_a_search_or_report_success(self):
        task = self.task("优先召唤再探查")
        task._click_ball_slot = Mock(return_value='error')
        task.snapshot = Mock()
        self.assertFalse(task._run_impl())
        task.Find_finish.assert_not_called()

    def test_known_daily_limit_stops_before_entering_a_slot(self):
        task = self.task("鸣契石召唤")
        task.config["Buy Summon Stone"] = True
        task._daily_capped = Mock(return_value=True)
        task._click_ball_slot = Mock()
        self.assertTrue(task._run_impl())
        task.Bondling_page.assert_not_called()
        task._click_ball_slot.assert_not_called()

    def test_weekly_cap_survives_restart_and_expires_on_monday(self):
        sunday = date.fromisocalendar(2030, 1, 7)
        monday = sunday + timedelta(days=1)
        with TemporaryDirectory() as folder:
            path = str(Path(folder) / 'limit.json')
            task = self.task("鸣契石召唤")
            task.day_state_path = lambda _: path
            with patch.object(task, '_game_day', return_value=sunday.isoformat()):
                self.assertFalse(task._stone_purchase_capped())
                week = task._stone_purchase_week()
                task._mark_stone_purchase_capped(week)
            reopened = self.task("优先召唤再探查")
            reopened.day_state_path = lambda _: path
            with patch.object(reopened, '_game_day', return_value=sunday.isoformat()):
                self.assertTrue(reopened._stone_purchase_capped())
            with patch.object(reopened, '_game_day', return_value=monday.isoformat()):
                reopened._mark_stone_purchase_capped(week)
                self.assertFalse(reopened._stone_purchase_capped())
                reopened._mark_stone_purchase_capped()
                self.assertTrue(reopened._stone_purchase_capped())

    def test_purchase_toggle_visibility_tracks_both_modes(self):
        from ok.ui.qt.tasks.config_form import ConfigForm
        from ok.util.config import Config
        from tests.test_instances import _qapp

        app = _qapp()
        task = self.task("探查")
        with TemporaryDirectory() as folder:
            cfg = Config("BondlingTask", task.default_config, folder=folder)
            form = ConfigForm(task, cfg, task.default_config, task.config_description, task.config_type)
            widgets = form.config_widget_by_key
            mode = widgets["Summon Mode"]
            buy = widgets["Buy Summon Stone"]
            self.assertFalse(cfg["Buy Summon Stone"])
            for plate in ("低级盘子", "中级盘子", "高级盘子", "只刷探查"):
                selector = widgets["Bondling Mode"]
                selector.combo_box.setCurrentIndex(selector.options.index(plate))
                for choice in task.SUMMON_MODES:
                    mode.combo_box.setCurrentIndex(mode.options.index(choice))
                    app.processEvents()
                    self.assertEqual(mode.isHidden(), plate == "只刷探查")
                    self.assertEqual(buy.isHidden(), plate == "只刷探查" or choice in ("直接结束", "探查"))
            form.close()


class BondlingBattleEntryFrames(VisionFrameTest):
    def test_capture_timeout_only_opens_exit_on_a_confirmed_battle(self):
        from src.tasks.BondlingTask import BondlingTask

        task = self.task(BondlingTask)
        task.wait_until = Mock(return_value=None)
        task.snapshot = Mock()
        task._exit_no_plate = Mock(return_value=True)
        for number, battle in (('05', False), ('266', False), ('286', False), ('276', False),
                               ('76', True), ('274', True)):
            with self.subTest(frame=number):
                self.set_frame(number)
                task._exit_no_plate.reset_mock()
                self.assertIs(task._catch_battle_wait(), False if battle else None)
                if battle:
                    task._exit_no_plate.assert_called_once_with(exhausted=False)
                else:
                    task._exit_no_plate.assert_not_called()

    def test_entry_requires_battle_controls_in_the_gameplay_corner(self):
        from src.tasks.BondlingTask import BondlingTask

        task = self.task(BondlingTask)
        task.wait_until = lambda check, **_: check()
        for number, expected in (('44', 'error'), ('102', 'error'), ('144a', 'error'),
                                 ('302', 'error'), ('306', 'error'), ('76', 'battle'), ('211', 'battle')):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertEqual(task._wait_battle_entry(), expected)

    def test_auto_entry_and_manual_fallback_on_captured_frames(self):
        from src.tasks.BondlingTask import BondlingTask

        for frames, expected in ((('313', '313', '313', '76'), 0),
                                 (('314', '313', '314', '76'), 0),
                                 (('314', '314', '313', '314', '76'), 1),
                                 (('314', '314', '314', '76'), 1)):
            with self.subTest(frames=frames):
                task = self.task(BondlingTask)
                sequence = iter(frames)
                task.click_box = Mock()

                def poll(check, **_):
                    for number in sequence:
                        self.set_frame(number)
                        self.executor.frame = self.executor.frame.copy()
                        if result := check():
                            return result
                    return None

                task.wait_until = poll
                self.assertEqual(task._wait_battle_entry(capture=True), 'battle')
                self.assertEqual(task.click_box.call_count, expected)
