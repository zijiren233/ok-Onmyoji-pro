"""准备鼓的亮度、连续新帧和补点时序。"""

import unittest
from unittest.mock import Mock, patch

from tests._support import requires_ok
from tests._vision_frames import VisionFrameTest


@requires_ok
class ReadyDrumSequenceTest(unittest.TestCase):
    def task(self, frames):
        from src.tasks.BaseBattleTask import BaseBattleTask

        class Replay(BaseBattleTask):
            frame = None

        task = object.__new__(Replay)
        task.click_box = Mock()
        task.sleep = Mock()
        task.log_info = Mock()
        task.log_warning = Mock()
        task.ready_drum_button = lambda rect=None: '准备' if task.frame[0] == '亮' else None
        task.battle_entry_state = lambda: task.frame[0] if task.frame and task.frame[0] in ('battle', 'settled') else None
        sequence = iter(frames)

        def wait(check, *, post_action, **_):
            for frame in sequence:
                task.frame = frame
                if found := check():
                    return found
                post_action()
            return None

        task.wait_until = wait
        return task

    def test_only_three_distinct_consecutive_bright_frames_allow_a_click(self):
        bright = ['亮']
        for frames, expected in (
                ([['暗'], ['暗'], ['暗']], False),
                ([bright, bright, bright], False),
                ([['亮'], ['亮'], ['暗'], ['亮'], ['亮']], False),
                ([['亮'], ['亮'], None, ['亮'], ['亮']], False),
                ([['亮'], ['亮'], ['战斗']], False),
                ([['暗'], ['亮'], ['亮'], ['亮']], True)):
            with self.subTest(frames=frames):
                task = self.task(frames)
                self.assertEqual(task.wait_battle_start(), (None, expected))
                self.assertEqual(task.click_box.call_count, int(expected))

    def test_each_click_needs_its_own_three_confirmations(self):
        frames = [['亮'] for _ in range(6)] + [['battle']]
        task = self.task(frames)
        self.assertEqual(task.wait_battle_start(), ('battle', True))
        self.assertEqual(task.click_box.call_count, 2)
        self.assertEqual([c.args[0] for c in task.sleep.call_args_list], [0.22, 0.22, 0.5] * 2)

    def test_terminal_frame_skips_drum_and_unknown_page_checks(self):
        for terminal in ('battle', 'settled'):
            task = self.task([['亮'], ['亮'], [terminal]])
            task.ready_drum_button = Mock(wraps=task.ready_drum_button)
            other = Mock(side_effect=AssertionError('已识别当前页面'))
            self.assertEqual(task.wait_battle_start(on_unknown=other), (terminal, False))
            self.assertEqual(task.ready_drum_button.call_count, 2)
            task.click_box.assert_not_called()

    def test_unknown_pages_before_and_after_click(self):
        task = self.task([['暗'], ['亮'], ['亮'], ['亮'], ['奖励']])
        other = Mock(side_effect=[None, 'reward'])
        self.assertEqual(task.wait_battle_start(on_unknown=other), ('reward', True))
        self.assertEqual([c.args for c in other.call_args_list], [(False,), (True,)])

    def test_stuck_drum_stops_after_three_clicks_even_with_long_room_timeout(self):
        task = self.task([['亮'] for _ in range(12)] + [['battle']])
        other = Mock(side_effect=AssertionError('亮鼓始终在场'))
        self.assertEqual(task.wait_battle_start(timeout=180, on_unknown=other), (None, True))
        self.assertEqual(task.click_box.call_count, 3)

    def test_can_return_after_ready_to_set_room_auto_ready(self):
        task = self.task([['亮'], ['亮'], ['亮'], ['battle']])
        self.assertEqual(task.wait_battle_start(return_on_ready=True), ('ready', True))
        task.click_box.assert_called_once_with('准备', after_sleep=0.5)


class ReadyDrumFrameTest(VisionFrameTest):
    def test_unchanged_drum_regions_in_new_captures_reuse_recognition(self):
        from src.tasks.BaseBattleTask import BaseBattleTask

        task = self.task(BaseBattleTask)
        self.set_frame('314')
        check = task.new_ready_drum_check()
        with patch.object(task, 'ready_drum_button', wraps=task.ready_drum_button) as read:
            for i in range(3):
                self.executor.frame = self.executor.frame.copy()
                self.executor.frame[10, 10] ^= 255
                self.assertEqual(bool(check()), i == 2)
            self.assertEqual(read.call_count, 1)
            self.set_frame('220')
            self.assertFalse(check())
            self.assertEqual(read.call_count, 2)

    def test_battle_controls_in_game_and_menu_frames(self):
        from src.tasks.BaseBattleTask import BaseBattleTask

        task = self.task(BaseBattleTask)
        for number, expected in (('76', 'battle'), ('211', 'battle'), ('274', 'battle'), ('275', 'battle'),
                                 ('65', 'settled'), ('66', 'settled'), ('44', None), ('102', None),
                                 ('306', None), ('313', None), ('314', None), ('276', None), ('61', None)):
            with self.subTest(number=number):
                self.set_frame(number)
                self.assertEqual(task.battle_entry_state(), expected)

    def test_exit_dialog_disables_auto_and_green_on_scaled_frames(self):
        import cv2
        from types import SimpleNamespace
        from src.tasks.BaseBattleTask import BaseBattleTask

        task = self.task(BaseBattleTask)
        task.config['Green Enable'] = 5
        task.click_rect_random = Mock()
        task.wait_until = lambda check, **kw: check()
        self.set_frame('276')
        source = self.executor.frame
        for w, h in ((1920, 1080), (1280, 720), (960, 540)):
            with self.subTest(size=(w, h)):
                self.executor.frame = cv2.resize(source, (w, h))
                self.executor.method = SimpleNamespace(width=w, height=h)
                self.assertFalse(task.change_auto())
                self.assertFalse(task.click_green())
                task.click_rect_random.assert_not_called()

    def test_ocr_and_template_routes_on_game_frames(self):
        from src.tasks.BaseBattleTask import BaseBattleTask

        task = self.task(BaseBattleTask)
        for number, expected in (('313', False), ('314', True), ('219', True), ('75', True),
                                 ('202', True), ('234', True), ('76', False), ('211', False),
                                 ('33', False), ('274', False)):
            with self.subTest(number=number):
                self.set_frame(number)
                self.assertEqual(bool(task.ready_drum_button()), expected)
                with patch.object(task, 'ocr', return_value=[]):
                    self.assertEqual(bool(task.ready_drum_button()), expected)

    def test_dark_drum_is_readable_but_not_clickable_across_resolutions(self):
        import cv2
        from types import SimpleNamespace
        from src.tasks.BaseBattleTask import BaseBattleTask

        task = self.task(BaseBattleTask)
        for number in ('313', '314'):
            self.set_frame(number)
            source = self.executor.frame
            for width, height in ((1280, 720), (1600, 900), (1920, 1080), (2560, 1440)):
                with self.subTest(number=number, width=width):
                    self.executor.frame = cv2.resize(source, (width, height))
                    self.executor.method = SimpleNamespace(width=width, height=height)
                    self.assertTrue(task.ocr(match='准备', box=task.box_of_screen(*task.PREP_READY_BOX)))
                    self.assertEqual(bool(task.ready_drum_button()), number == '314')

    def test_already_ready_text_does_not_fall_back_to_a_partial_template(self):
        from types import SimpleNamespace
        from src.tasks.BaseBattleTask import BaseBattleTask

        task = self.task(BaseBattleTask)
        self.set_frame('314')
        with patch.object(task, 'ocr', return_value=[SimpleNamespace(name='已准备')]):
            self.assertIsNone(task.ready_drum_button())

    def test_visible_drum_behind_preset_panel_does_not_count(self):
        from src.tasks.BaseBattleTask import BaseBattleTask

        task = self.task(BaseBattleTask)
        check = task.new_ready_drum_check()
        for number, expected in (('314', False), ('219', False), ('220', False), ('256', False),
                                 ('257', False), ('258', False), ('34d', False),
                                 ('314', False), ('219', False), ('34c', True)):
            with self.subTest(number=number):
                self.set_frame(number)
                self.assertEqual(bool(check()), expected)
