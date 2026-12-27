"""任务收尾回主页由基类统一保证：自己写 run() 的手动任务一经定义就被包上，返回、return False、
抛错之后人不在主页就回主页，已在主页不动作；要保留现场的收尾和声明不回主页的任务例外。
需要 ok-script 框架环境运行（缺失时整模块跳过）：

    python -m unittest tests.test_finish_at_home
"""
import importlib
import os
import re
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from tests._support import requires_ok

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def registered_tasks():
    """src/config.py 的 onetime_tasks 里登记的仓库内手动任务 (模块名, 类名, 类)。校验类是用表达式
    整批登记的，不在这里：它们自带 back_home_checked 收尾。"""
    with open(os.path.join(REPO_ROOT, 'src', 'config.py'), encoding='utf-8') as f:
        text = f.read()
    manual = text.split("'onetime_tasks'", 1)[1].split("'trigger_tasks'", 1)[0]
    pairs = re.findall(r'\[\s*"(src\.[\w\.]+)"\s*,\s*"(\w+)"\s*\]', manual)
    return [(module, name, getattr(importlib.import_module(module), name)) for module, name in pairs]


@requires_ok
class FinishAtHomeGuardTest(unittest.TestCase):
    # 结束时不该回主页的任务写在这里（带原因）；其余登记的手动任务都必须被包上收尾回主页
    OPTED_OUT = {'RestartGameTask': '重启失败时游戏可能还没起来，起来也可能停在探索场景'}

    def test_every_registered_manual_task_finishes_at_home(self):
        """守卫：新任务只要经 BaseOmjTask 定义、自己写 run()，就自动带收尾回主页；哪天有人绕开
        基类或把包拆了，这里先红。后台触发任务一轮一轮地跑，不包。"""
        from ok import TriggerTask
        from src.tasks.BaseOmjTask import BaseOmjTask
        from src.tasks.ScheduledTasksRunner import ScheduledTasksRunner
        tasks = registered_tasks()
        self.assertGreaterEqual(len(tasks), 30)
        for _module, name, cls in tasks:
            with self.subTest(task=name):
                self.assertTrue(issubclass(cls, BaseOmjTask), f'{name} 不是 BaseOmjTask 的子类')
                if name in self.OPTED_OUT:
                    self.assertFalse(cls.RETURN_HOME_AFTER, f'{name} 列在例外里却没有声明不回主页')
                    continue
                owner = next(c for c in cls.__mro__ if 'run' in c.__dict__).__name__
                self.assertTrue(getattr(cls.run, '_returns_home', False),
                                f'{name} 的 run()（{owner}.run）没有收尾回主页')
        self.assertTrue(issubclass(ScheduledTasksRunner, TriggerTask))
        self.assertFalse(getattr(ScheduledTasksRunner.run, '_returns_home', False))

    def _task(self, body, *, away=True, **attrs):
        """一个只带流程体 body 的任务：_home_visible 说在不在主页，回主页的动作记下来。"""
        from src.tasks.BaseOmjTask import BaseOmjTask

        class Task(BaseOmjTask):
            def run(self):
                return body(self)

        for key, value in attrs.items():
            setattr(Task, key, value)
        task = Task(SimpleNamespace(scene=None), None)
        task.log_info, task.log_warning = Mock(), Mock()
        task._home_visible = Mock(return_value=not away)
        task._back_home_after_task = Mock()
        return task

    def test_a_run_that_fails_away_from_home_returns_home_and_keeps_its_result(self):
        """中途 return False、抛错：人不在主页就回一次主页；返回值照旧、异常照旧上抛。"""
        task = self._task(lambda self: False)
        self.assertIs(task.run(), False)
        task._back_home_after_task.assert_called_once()
        task = self._task(lambda self: 1 / 0)
        with self.assertRaises(ZeroDivisionError):
            task.run()
        task._back_home_after_task.assert_called_once()

    def test_nothing_happens_when_the_run_already_ended_at_home(self):
        """流程自己回过庭院：收尾只确认一眼在主页，不再走回主页。"""
        def failing(self):
            raise RuntimeError('战斗失败')

        for body, outcome in ((lambda self: True, True), (lambda self: False, False), (failing, RuntimeError)):
            with self.subTest(outcome=outcome):
                task = self._task(body, away=False)
                if isinstance(outcome, type):
                    with self.assertRaises(outcome):
                        task.run()
                else:
                    self.assertIs(task.run(), outcome)
                task._back_home_after_task.assert_not_called()

    def test_a_kept_scene_is_left_alone_until_the_next_run(self):
        """流程把 _keep_scene 置 True（转场/结算待下次核对、战斗中失去画面）：这一轮收尾不回主页；
        任务实例会被下一轮复用，标记在每轮开头清掉，下一轮照常回主页。"""
        keep = [True]

        def body(self):
            if keep[0]:
                self._keep_scene = True
            return False

        task = self._task(body)
        self.assertFalse(task.run())
        task._back_home_after_task.assert_not_called()
        keep[0] = False
        self.assertFalse(task.run())
        task._back_home_after_task.assert_called_once()

    def test_a_task_that_must_not_go_home_opts_out(self):
        from src.tasks.RestartGameTask import RestartGameTask
        task = self._task(lambda self: False, RETURN_HOME_AFTER=False)
        self.assertIs(task.run(), False)
        task._back_home_after_task.assert_not_called()
        self.assertFalse(RestartGameTask.RETURN_HOME_AFTER)

    def test_an_unreadable_page_at_the_end_does_not_mask_the_result(self):
        """收尾时认不出当前页面（取不到画面等）：写一条告警，不回主页，也不盖掉任务的返回值；
        手动停止的异常原样上抛。"""
        from ok import TaskDisabledException
        task = self._task(lambda self: False)
        task._home_visible = Mock(side_effect=RuntimeError('no frame'))
        self.assertIs(task.run(), False)
        task._back_home_after_task.assert_not_called()
        task.log_warning.assert_called_once()
        task = self._task(lambda self: True)
        task._home_visible = Mock(side_effect=TaskDisabledException())
        with self.assertRaises(TaskDisabledException):
            task.run()

    def test_buff_tasks_return_home_even_when_no_buff_is_selected(self):
        """战斗任务族走 BuffBattleTask.run：收尾的关加成在没选加成时直接跳过，原先进页失败、战斗失败
        就停在哪是哪；现在关完加成接着回主页，小结最后出。"""
        from src.tasks.BuffBattleTask import BuffBattleTask

        class Dungeon(BuffBattleTask):
            outcome = False

            def _run_impl(self):
                return self.outcome

        task = Dungeon(SimpleNamespace(scene=None, current_task=None), None)
        task.config = task.default_config.copy()
        task.log_info, task.log_warning = Mock(), Mock()
        task._humanize_reset = Mock()
        task.close_buff_after_task = Mock()
        task.log_summary = Mock()
        task._home_visible = Mock(return_value=False)
        task._back_home_after_task = Mock()
        self.assertEqual(task.config['Buff Enable'], [])
        self.assertFalse(task.run())
        task.close_buff_after_task.assert_called_once()
        task._back_home_after_task.assert_called_once()
        task.outcome, task._home_visible.return_value = True, True
        self.assertTrue(task.run())
        task._back_home_after_task.assert_called_once()


@requires_ok
class BackHomeIfAwayTest(unittest.TestCase):
    def task(self):
        from src.tasks.BaseOmjTask import BaseOmjTask
        task = BaseOmjTask(SimpleNamespace(scene=None), None)
        task.log_warning = Mock()
        task._back_home_after_task = Mock()
        return task

    def test_returns_home_only_when_away(self):
        task = self.task()
        task._home_visible = Mock(return_value=True)
        task._back_home_if_away()
        task._back_home_after_task.assert_not_called()
        task._home_visible = Mock(return_value=False)
        task._back_home_if_away()
        task._back_home_after_task.assert_called_once()

    def test_an_unreadable_page_is_reported_without_raising(self):
        from ok import TaskDisabledException
        task = self.task()
        task._home_visible = Mock(side_effect=RuntimeError('no frame'))
        task._back_home_if_away()
        task._back_home_after_task.assert_not_called()
        task.log_warning.assert_called_once()
        task._home_visible = Mock(side_effect=TaskDisabledException())
        with self.assertRaises(TaskDisabledException):
            task._back_home_if_away()


if __name__ == '__main__':
    unittest.main()
