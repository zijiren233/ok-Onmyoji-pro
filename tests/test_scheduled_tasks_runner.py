import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tests._support import OK_AVAILABLE, requires_ok

if OK_AVAILABLE:
    from ok import og
    from ok.util.config import Config

    from src import scheduler_model as sm
    from src.tasks.ScheduledTasksRunner import ScheduledTasksRunner


@requires_ok
class ScheduledTasksRunnerTest(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(Config, 'config_folder', folder))
        self.enterContext(patch.object(og, 'my_app', SimpleNamespace(logged_in=True)))
        self.runner = ScheduledTasksRunner(SimpleNamespace(scene=None), None)
        self.runner._enabled = True
        self.runner.sleep = Mock()  # 启动抖动不进真实等待（用例只验证调度语义）
        self.runner._humanize_reset = Mock()
        self.runner.humanize_schedule_blocked = Mock(return_value=(False, ''))
        self.runner.log_info = Mock()
        self.runner.log_warning = Mock()
        self.runner._start_task = Mock(return_value=object())

    @staticmethod
    def add_due(task='日常-签到', **fields):
        return sm.add_row({'task': task, 'enabled': True, 'cron': '0 8 * * *',
                           'next_run': '2020.1.1 08:00', **fields})

    def test_impossible_cron_is_removed_from_due_queue(self):
        self.add_due(cron='0 8 31 2 *')
        self.runner.run()
        row = sm.plan_rows()[0]
        self.assertEqual(row['next_run'], '')
        self.assertEqual(row['last_status'], 'failed')
        self.assertFalse(self.runner.run())
        self.runner._start_task.assert_not_called()
        self.runner.log_warning.assert_called_once()

    def test_same_poll_skips_rows_disabled_removed_or_rescheduled(self):
        first = self.add_due(priority=1)
        disabled = self.add_due()
        deleted = self.add_due()
        rescheduled = self.add_due()
        edited = self.add_due(profile='旧档案')

        def start(_task, row):
            if row['id'] == first['id']:
                sm.update_row(disabled['id'], {'enabled': False})
                sm.delete_row(deleted['id'])
                sm.update_row(rescheduled['id'], {'next_run': '2099.1.1 08:00'})
                sm.update_row(edited['id'], {'profile': ''})
            return object()

        self.runner._start_task.side_effect = start
        self.runner.run()
        self.assertEqual([call.args[1]['id'] for call in self.runner._start_task.call_args_list],
                         [first['id'], edited['id']])
        rows = {row['id']: row for row in sm.plan_rows()}
        self.assertEqual(rows[rescheduled['id']]['next_run'], '2099.1.1 08:00')
        self.assertEqual(rows[disabled['id']]['last_status'], '')

    def test_row_changed_during_claim_is_preserved(self):
        row = self.add_due()
        update = sm.update_row_in_plan

        def disable_before_write(*args, **kwargs):
            sm.update_row(row['id'], {'enabled': False, 'next_run': ''})
            return update(*args, **kwargs)

        with patch.object(sm, 'update_row_in_plan', side_effect=disable_before_write):
            self.runner.run()
        self.runner._start_task.assert_not_called()
        current = sm.plan_rows()[0]
        self.assertFalse(current['enabled'])
        self.assertEqual(current['next_run'], '')
        self.assertEqual(current['last_status'], '')

    def test_stop_during_child_setup_prevents_dispatch_and_marks_stopped(self):
        from ok import TaskDisabledException
        from src.globals import TASK_MAP

        self.add_due()
        child = Mock()
        child.after_init.side_effect = lambda **_: setattr(self.runner, '_enabled', False)
        del self.runner._start_task
        with patch.dict(TASK_MAP, {'日常-签到': Mock(return_value=child)}), self.assertRaises(TaskDisabledException):
            self.runner.run()
        child.run_safe.assert_not_called()
        self.assertEqual(sm.plan_rows()[0]['last_message'], '已被手动停止')

    def test_stop_in_last_child_does_not_mark_success(self):
        from ok import TaskDisabledException

        self.add_due()

        def stop(*_):
            self.runner._enabled = False
            return object()

        self.runner._start_task.side_effect = stop
        with self.assertRaises(TaskDisabledException):
            self.runner.run()
        self.assertEqual(sm.plan_rows()[0]['last_status'], 'failed')

    def test_result_from_old_schedule_does_not_overwrite_imported_history(self):
        from src import config_backup

        self.add_due()
        imported = sm.load_schedule(use_cache=False)
        imported['plans'][0]['rows'][0].update(last_status='failed', last_message='旧记录')

        def restore(*_):
            config_backup.import_bundle({'kind': 'global', 'schedule': imported})
            return object()

        self.runner._start_task.side_effect = restore
        self.runner.run()
        self.assertEqual(sm.plan_rows()[0]['last_message'], '旧记录')
