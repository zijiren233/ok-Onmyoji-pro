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
        task.log_info = Mock()
        task.ready_drum_button = lambda rect=None: '准备' if task.frame[0] == '亮' else None
        sequence = iter(frames)

        def wait(check, **_):
            for frame in sequence:
                task.frame = frame
                if found := check():
                    return found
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
                self.assertEqual(task.wait_click_ready_drum(6), expected)
                self.assertEqual(task.click_box.call_count, int(expected))

    def test_each_click_needs_its_own_three_confirmations(self):
        # 首击无响应，缩短消失等待以便回放补点分支。
        frames = [['亮'] for _ in range(6)] + [['战斗']]
        task = self.task(frames)
        poll = task.wait_until

        def wait(check, *, time_out, **kwargs):
            if time_out == 2 and task.click_box.call_count == 1:
                return None
            return poll(check, **kwargs)

        task.wait_until = wait
        self.assertTrue(task.prep_enter_battle())
        self.assertEqual(task.click_box.call_count, 2)


class ReadyDrumFrameTest(VisionFrameTest):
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
