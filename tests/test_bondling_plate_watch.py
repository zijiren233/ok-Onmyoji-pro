"""结契战斗中区分短暂选盘、卡住选盘和正常结算。"""

import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tests._support import requires_ok
from tests._vision_frames import VisionFrameTest
from tests.test_team_hub import FakePrimitives


@requires_ok
class PlateWatchTest(unittest.TestCase):
    def setUp(self):
        from src.tasks.BondlingTask import BondlingTask

        self.task = task = BondlingTask(SimpleNamespace(scene=None), None)
        self.ui = ui = FakePrimitives()
        self.probes = []
        task.config = {'Continuous Catch': False, 'BattleTime': 30}
        task.box_of_screen, task.B = ui.box_of_screen, ui.B
        task.ocr, task.wait_ocr = ui.ocr, ui.wait_ocr
        task.click_rect_random = ui.click_rect_random
        task.log_info = task.log_warning = Mock()
        task._exit_no_plate = Mock(return_value=True)
        task._bump = Mock()
        task._dismiss_continue_screens = Mock()

    def replay(self, frames):
        def find_one(name, **_):
            if name == 'Bondling_ManualPlate':
                self.probes.append(now)
                return plate
            return name == event

        def poll(check, **_):
            nonlocal now, plate, event
            for frame in frames:
                now, plate, event = frame
                self.ui.texts = [(0.5, 0.5, event)]
                if check():
                    return True
            self.fail('回放结束前应有结算或缺盘提示')

        now, plate, event = 0, False, ''
        self.task.find_one = find_one
        self.task.dismiss_reward_scroll = lambda **_: True if event == '获得奖励' else None
        self.task.wait_until = poll
        with patch('src.tasks.BondlingTask.time.monotonic', side_effect=lambda: now):
            return self.task._catch_battle_wait()

    def test_initial_misses_do_not_disarm_and_four_full_seconds_are_required(self):
        self.assertFalse(self.replay([(0, False, ''), (1, False, ''), (2, True, ''),
                                      (5.999, True, ''), (6, True, '')]))
        self.assertEqual(self.probes, [0, 1, 2, 5.999, 6])
        self.task._exit_no_plate.assert_called_once_with()

    def test_single_miss_restarts_the_four_second_interval(self):
        self.assertFalse(self.replay([(0, True, ''), (3, False, ''), (4, True, ''),
                                      (7.999, True, ''), (8, True, '')]))
        self.assertEqual(self.probes, [0, 3, 4, 7.999, 8])
        self.task._exit_no_plate.assert_called_once_with()

    def test_two_misses_disable_only_this_battles_template_probes(self):
        self.assertTrue(self.replay([(0, True, ''), (1, False, ''), (2, False, ''),
                                     (3, True, ''), (7, True, ''), (8, False, '捕获成功')]))
        self.assertEqual(self.probes, [0, 1, 2])
        self.task._exit_no_plate.assert_not_called()
        self.assertFalse(self.replay([(10, True, ''), (14, True, '')]))
        self.assertEqual(self.probes, [0, 1, 2, 10, 14])
        self.task._exit_no_plate.assert_called_once_with()

    def test_explicit_shortage_still_exits_after_template_probes_stop(self):
        self.assertFalse(self.replay([(0, True, ''), (0.2, False, ''), (0.4, False, ''),
                                      (0.6, False, '百物式盘不足')]))
        self.assertEqual(self.probes, [0, 0.2, 0.4])
        self.task._exit_no_plate.assert_called_once_with()

    def test_result_and_reward_take_priority_over_the_plate(self):
        for result, win in (('捕获成功', True), ('放弃结契', False), ('Battle_Success', True),
                            ('Battle_Failure', False), ('获得奖励', False)):
            with self.subTest(result=result):
                self.probes.clear()
                self.assertEqual(self.replay([(0, True, ''), (4, True, result)]), win)
                self.assertEqual(self.probes, [0])
                self.task._exit_no_plate.assert_not_called()
        self.probes.clear()
        self.assertFalse(self.replay([(0, True, ''), (4, True, '捕获失败'), (5, True, '放弃结契')]))
        self.assertEqual(self.probes, [0])
        self.task._exit_no_plate.assert_not_called()

    def test_retry_breaks_the_plate_timer(self):
        self.task.config['Continuous Catch'] = True
        self.assertTrue(self.replay([(0, True, ''), (4, True, '再次结契'), (5, True, ''),
                                     (6, False, '捕获成功')]))
        self.assertEqual(self.probes, [0, 5])
        self.assertIn(('rel', (0.615, 0.87)), self.ui.clicks)
        self.task._exit_no_plate.assert_not_called()

    def test_retry_rearms_after_two_misses_and_waits_for_the_buttons(self):
        self.task.config['Continuous Catch'] = True
        self.assertFalse(self.replay([(0, True, ''), (1, False, ''), (2, False, ''),
                                      (3, True, '结契失败'), (4, True, '再次结契'),
                                      (5, True, ''), (9, True, '')]))
        self.assertEqual(self.probes, [0, 1, 2, 5, 9])
        self.task._exit_no_plate.assert_called_once_with()

    def test_shortage_exit_requires_confirmation_to_finish_the_task(self):
        task = self.task
        del task._exit_no_plate  # 使用真实的退出及确认流程
        task.config.update({'Bondling Mode': '低级盘子', 'AttackNumber': 1})
        task._daily_capped = task._time_up = task._cap_hit = Mock(return_value=False)
        task.Bondling_page = task._goto_area = task._ensure_search_ui = Mock(return_value=True)
        task._apply_catch_settings = Mock(return_value=True)
        task._apply_spell_link = task.in_home_and_back = task.Lock_team = task.change_auto = Mock()
        task._preset_swap_team = Mock(return_value=None)
        task._click_ball_slot = Mock(return_value='catch')
        task._plate_left = Mock(return_value=2)
        task.executor.next_frame = lambda: object()
        task.wait_until = self.ui.wait_until
        task.wait_click_ocr, task.find_one = self.ui.wait_click_ocr, self.ui.find_one
        task.Back_Home, task.snapshot = Mock(), Mock()
        self.ui.texts = [(0.9, 0.85, '挑战'), (0.42, 0.32, '百物式盘不足')]
        self.assertFalse(task._run_impl())
        self.assertFalse(task._plate_exhausted)
        self.assertEqual(task.count, 1)
        task.snapshot.assert_called_once_with('契灵-未确认退出结契')
        task._bump.assert_not_called()
        task._dismiss_continue_screens.assert_not_called()
        task.Back_Home.assert_not_called()

        self.ui.texts.append((0.58, 0.6, '确认'))
        self.assertTrue(task._run_impl())
        self.assertTrue(task._plate_exhausted)
        self.assertEqual(task.count, 2)
        task.Back_Home.assert_called_once_with()

    def test_timeout_does_not_retry_when_exit_cannot_be_confirmed(self):
        self.task.wait_until = Mock(return_value=False)
        self.task._exit_no_plate.return_value = False
        self.assertIsNone(self.task._catch_battle_wait())
        self.task._exit_no_plate.assert_called_once_with(exhausted=False)
        self.task._bump.assert_called_once_with('timeout_fight')
        self.task._dismiss_continue_screens.assert_not_called()


@requires_ok
class PlateTemplateTest(unittest.TestCase):
    def test_historical_template_at_supported_resolutions(self):
        import cv2
        from ok.feature.FeatureSet import FeatureSet
        from src.tasks.BondlingTask import BondlingTask
        from tools.ocr_audit import _load_image

        assets = Path(__file__).resolve().parents[1] / 'assets'
        source = _load_image(assets / 'images/manual_Bondling_ManualPlate.png')
        features = FeatureSet(False, str(assets / 'coco_annotations.json'), 0.002, 0.002,
                              template_folder=str(assets / 'templates'))
        executor = SimpleNamespace(scene=None, debug=False, feature_set=features,
                                   device_manager=SimpleNamespace(supported_ratio=None))
        task = BondlingTask(executor, None)
        task._coop_gate = lambda: None
        for size in ((1280, 720), (1600, 900), (1920, 1080), (2560, 1440)):
            with self.subTest(size=size):
                executor.frame = cv2.resize(source, size, interpolation=cv2.INTER_CUBIC)
                executor.method = SimpleNamespace(width=size[0], height=size[1])
                box = task.box_of_screen(*task.MANUAL_PLATE_BOX)
                self.assertTrue(task.find_one('Bondling_ManualPlate', threshold=0.82, box=box))


class BondlingPlateFrameTest(VisionFrameTest):
    def test_settings_and_summon_screens_are_not_manual_plate_prompts(self):
        from src.tasks.BondlingTask import BondlingTask

        task = self.task(BondlingTask)
        for frame in ('44', '102', '103', '144a', '144b', '144c', '145', *map(str, range(300, 313))):
            self.assert_template(task, frame, 'Bondling_ManualPlate', task.MANUAL_PLATE_BOX,
                                 expected=False, threshold=0.82)
        self.assert_ocr(task, '145', '式盘不足', task.CAP_RESULT_BOX)
