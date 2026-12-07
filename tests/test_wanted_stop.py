"""悬赏封印手动停止后的退场识别回放。"""
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from tests._support import requires_ok
from tests._vision_frames import VisionFrameTest


@requires_ok
class WantedStopFramesTest(VisionFrameTest):
    def test_known_pages_offer_safe_exit_actions(self):
        from src.tasks.WantedQuestsTask import WantedQuestsTask
        from src.tasks.wanted_stop import wanted_return_action

        task = self.task(WantedQuestsTask)
        expected = {
            '80': ('close', 'Mail_Close'),
            '81': ('close', 'Mail_Close'),
            '83': ('back', 'Home_Button'),
            '84': ('close_preset', None),
            '85': ('close', 'Mail_Close'),
            '86': ('close', None),
            '214': ('close', 'Mail_Close'),
            '216': ('close', 'Mail_Close'),
            '218': ('back', 'Back'),
            '219': ('leave', None),
            '220': ('close_preset', None),
            '221': ('close', 'Mail_Close'),
            '298': ('close', 'Mail_Close'),
            '299': ('cancel', '取消'),
            '60': ('dialog', '确认'),
            '61': ('dialog', '确定'),
            '05': ('cancel', '取消'),
            '315': ('settle', None),
            '318': ('close', 'Mail_Close'),
            '319': ('race_back', None),
            '79': ('home', None),
        }
        for frame_id, (action, button_name) in expected.items():
            with self.subTest(frame=frame_id):
                self.set_frame(frame_id)
                result, button = wanted_return_action(task, self.executor.frame)
                self.assertEqual(result, action)
                if button_name:
                    self.assertEqual(button.name, button_name)

    def test_preset_panels_exit_via_the_visible_back_arrow(self):
        from src.tasks.WantedQuestsTask import WantedQuestsTask
        from src.tasks.wanted_stop import wanted_return_action

        task = self.task(WantedQuestsTask)
        for frame_id in ('84', '220'):
            with self.subTest(frame=frame_id):
                self.set_frame(frame_id)
                action, button = wanted_return_action(task, self.executor.frame)
                self.assertEqual(action, 'close_preset')
                self.assertLess((button.x + button.width) / task.width, 0.06)
                self.assertLess((button.y + button.height) / task.height, 0.08)

    def test_stopped_job_leaves_the_result_then_the_layer_table_and_hub(self):
        from src.tasks.WantedQuestsTask import WantedQuestsTask
        from src.tasks.stop_navigation import _return_home
        from src.tasks.wanted_stop import wanted_return_action

        task = self.task(WantedQuestsTask)
        pages = iter(('315', '319', '34', '79'))
        capture = Mock()

        def get_frame():
            self.set_frame(next(pages))
            self.executor.method = capture
            return self.executor.frame

        capture.get_frame.side_effect = get_frame
        capture.width, capture.height = 1920, 1080
        self.executor.method = capture
        self.executor.current_job = SimpleNamespace(cancel_requested=False)
        self.executor.current_task = self.executor.exclusive_owner = None
        self.executor.interaction = object()
        self.executor.paused = False
        self.executor.exit_event = Mock()
        self.executor.exit_event.is_set.return_value = False
        self.executor.can_capture = Mock(return_value=True)
        task.click_box = Mock()
        owner = SimpleNamespace(enabled=False)
        self.assertTrue(_return_home(task, owner, capture, self.executor.interaction,
                                     wanted_return_action, '悬赏封印'))
        self.assertEqual(task.click_box.call_count, 3)
        self.assertEqual(task.click_box.call_args.args[0].name, 'Home_Button')


@requires_ok
class WantedStopLifecycleTest(unittest.TestCase):
    def test_manual_stop_queues_cleanup_and_reraises(self):
        from ok import TaskDisabledException
        from src.tasks.WantedQuestsTask import WantedQuestsTask

        executor = SimpleNamespace(
            scene=None, current_task=None, current_job=None, exclusive_owner=None, paused=False,
            exit_event=Mock(), method=object(), interaction=object(),
            can_capture=Mock(return_value=True), submit=Mock(),
            lock=threading.RLock(), _job_queue=[], onetime_tasks=[],
        )
        executor.exit_event.is_set.return_value = False
        task = WantedQuestsTask(executor, None)
        task.config = task.default_config.copy()
        task._enabled = True
        executor.current_task = task
        task.log_summary = Mock()

        def stop():
            task._enabled = False
            raise TaskDisabledException()

        task.in_home_and_back = stop
        with self.assertRaises(TaskDisabledException):
            task.run()
        executor.submit.assert_called_once()
        self.assertIn('悬赏封印停止后回庭院', executor.submit.call_args.kwargs['name'])
