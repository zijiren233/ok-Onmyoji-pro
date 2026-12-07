"""契灵手动停止后的串行退场与页面回放。"""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tests._support import requires_ok
from tests._vision_frames import VisionFrameTest


@requires_ok
class StopJobTest(unittest.TestCase):
    def setUp(self):
        from src.tasks.BondlingTask import BondlingTask

        self.capture = Mock()
        self.executor = SimpleNamespace(
            scene=None, method=self.capture, interaction=object(), paused=False,
            exit_event=Mock(), current_job=None, exclusive_owner=None, submit=Mock(),
            can_capture=Mock(return_value=True), is_executor_thread=lambda: True,
            blocked_by_pause=lambda: False, lock=__import__('threading').RLock(),
            _job_queue=[], onetime_tasks=[], current_task=None,
        )
        self.executor.exit_event.is_set.return_value = False
        self.task = BondlingTask(self.executor, None)
        self.task.config = self.task.default_config.copy()
        self.task.log_summary = Mock()
        self.task.log_info = Mock()
        self.task.log_warning = Mock()
        self.task.click_box = Mock()

    def test_framework_stop_clears_owner_and_preserves_stop_exception(self):
        from ok import TaskDisabledException
        from ok.task.TaskExecutor import TaskExecutor
        from src.tasks.BatchRunnerTask import BatchRunnerTask

        for owner in (self.task, BatchRunnerTask(self.executor, None)):
            with self.subTest(owner=type(owner).__name__):
                self.executor.current_task = owner
                owner._enabled = True
                self.executor.submit.reset_mock()

                def stop():
                    owner._enabled = False
                    TaskExecutor.check_enabled(self.executor)

                self.task._run_impl = stop
                with self.assertRaises(TaskDisabledException):
                    self.task.run()
                self.assertIsNone(self.executor.current_task)
                self.executor.submit.assert_called_once()
                self.assertFalse(owner.enabled)
                self.task.click_box.assert_not_called()

    def test_only_manual_stop_queues_cleanup(self):
        from src.tasks.bondling_stop import _return_action
        from src.tasks.stop_navigation import queue_return_home

        self.task._enabled = True
        self.executor.current_task = self.task
        queue_return_home(self.task, self.task, _return_action, '契灵')
        self.task._enabled = False
        self.executor.current_task = None
        queue_return_home(self.task, None, _return_action, '契灵')
        for field in ('paused', 'exclusive_owner', 'current_job'):
            with self.subTest(field=field), patch.object(self.executor, field, True):
                queue_return_home(self.task, self.task, _return_action, '契灵')
        self.executor.exit_event.is_set.return_value = True
        queue_return_home(self.task, self.task, _return_action, '契灵')
        self.executor.submit.assert_not_called()

    def test_new_owner_prevents_cleanup_submission(self):
        from src.tasks.bondling_stop import _return_action
        from src.tasks.stop_navigation import queue_return_home

        self.task._enabled = False
        new_owner = SimpleNamespace(enabled=True)
        self.executor.exit_event.is_set.return_value = False
        self.executor.current_task = new_owner
        queue_return_home(self.task, self.task, _return_action, '契灵')
        self.executor.submit.assert_not_called()
        self.executor.current_task = None
        self.executor.onetime_tasks.append(new_owner)
        queue_return_home(self.task, self.task, _return_action, '契灵')
        self.executor.submit.assert_not_called()
        self.executor.onetime_tasks.clear()
        self.executor._job_queue.append(object())
        queue_return_home(self.task, self.task, _return_action, '契灵')
        self.executor.submit.assert_not_called()

    def run_job(self, action):
        from src.tasks.stop_navigation import queue_return_home

        self.task._enabled = False
        self.now = 0
        self.executor.exit_event.wait.side_effect = lambda delay: setattr(self, 'now', self.now + delay)
        queue_return_home(self.task, self.task, action, '契灵')
        fn = self.executor.submit.call_args.args[0]
        self.executor.current_job = SimpleNamespace(cancel_requested=False)
        with patch('src.tasks.stop_navigation.time.monotonic', side_effect=lambda: self.now):
            return fn()

    def test_temporary_capture_loss_while_resting(self):
        from ok.task.exceptions import CaptureException

        self.executor.can_capture.side_effect = [False, True, True, True, True]
        self.capture.get_frame.side_effect = [CaptureException('窗口不可见'), 'catch', 'home']
        self.assertTrue(self.run_job(lambda _, frame: ('back', '主页') if frame == 'catch' else ('home', None)))
        self.task.click_box.assert_called_once_with('主页', after_sleep=0)
        self.assertFalse(self.task._coop_gate_suspend)

    def test_control_change_during_recognition_cancels_click(self):
        for field, value in (('method', object()), ('interaction', object()), ('exclusive_owner', '接管'),
                             ('paused', True), ('cancel_requested', True), ('exit', True)):
            with self.subTest(field=field):
                def change(*_):
                    if field == 'cancel_requested':
                        self.executor.current_job.cancel_requested = True
                    elif field == 'exit':
                        self.executor.exit_event.is_set.return_value = True
                    else:
                        setattr(self.executor, field, value)
                    return 'back', '主页'

                with patch.multiple(self.executor, current_job=None, exclusive_owner=None,
                                    method=self.capture, interaction=object(), paused=False):
                    self.assertFalse(self.run_job(change))
                self.task.click_box.assert_not_called()
                self.task.log_warning.assert_not_called()
                self.assertFalse(self.task._coop_gate_suspend)

    def test_unknown_screen_times_out_and_stuck_page_has_limited_clicks(self):
        self.capture.get_frame.return_value = None
        self.assertFalse(self.run_job(lambda *_: self.fail('缺帧时不应识别')))
        self.assertGreaterEqual(self.now, 30)
        self.task.click_box.assert_not_called()
        self.executor.current_job = None
        self.capture.get_frame.return_value = 'catch'
        self.assertFalse(self.run_job(lambda *_: ('back', '主页')))
        self.assertEqual(self.task.click_box.call_count, 10)
        self.assertEqual(self.task.log_warning.call_count, 2)


class StopScreenTest(VisionFrameTest):
    def test_stop_paths_from_real_frames(self):
        from src.tasks.BondlingTask import BondlingTask
        from src.tasks.bondling_stop import _return_action

        task = self.task(BondlingTask)
        for number, action, name in (
                ('44', 'back', 'Home_Button'), ('79', 'home', None), ('175', 'home', None),
                ('102', 'back', 'Home_Button'), ('103', 'back', 'Back'), ('76', 'leave', None),
                ('61', 'dialog', '确定'), ('60', 'dialog', '确认'), ('05', 'dialog', '取消'),
                ('144a', 'cancel', '取消'), ('44b', 'close', None),
                ('302', 'close', None), ('306', 'close', None), ('307', 'close', None)):
            with self.subTest(frame=number):
                self.set_frame(number)
                result, button = _return_action(task, self.executor.frame)
                self.assertEqual(result, action)
                if action == 'home':
                    self.assertIsNone(button)
                elif name is not None:
                    self.assertEqual(button.name, name)
                else:
                    rect = (task.BATTLE_EXIT_RECT if action == 'leave' else
                            task.SUMMON_CLOSE_BOX if number == '302' else task.REWARD_SCROLL_TAP_RECT)
                    self.assertEqual((button.x, button.y), (task.box_of_screen(*rect).x, task.box_of_screen(*rect).y))
