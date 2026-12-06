import unittest
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tests._support import requires_ok


@requires_ok
class BondlingModeTest(unittest.TestCase):
    def task(self, mode):
        from src.tasks.BondlingTask import BondlingTask

        task = BondlingTask(SimpleNamespace(scene=None), None)
        task.config = {**task.default_config, "Bondling Mode": "中级盘子", "Summon Mode": mode,
                       "AttackNumber": 10}
        task.in_home_and_back = task.Back_Home = Mock()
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
        task.click_box = task.Lock_team = task.change_auto = task.click_green = Mock()
        task._grind_rest = Mock()
        task.Find_finish = Mock(return_value=1)
        return task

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
