"""战斗任务手动停止回庭院：通用退场识别与共享 run 接线（真蛇为样本任务）。"""
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from tests._support import requires_ok
from tests._vision_frames import VisionFrameTest, requires_local_frames


def _hit(name):
    return SimpleNamespace(name=name)


@requires_ok
class DefaultReturnActionTest(unittest.TestCase):
    """default_return_action 分层决策：退出弹窗确定、非退出取消、战斗退出、庭院到位。"""

    def _task(self, ocr_hits=None, found=None, home=False, x_buttons=None):
        from src.tasks.TrueOrochiTask import TrueOrochiTask
        from tests.test_team_entry_q1 import _make_task

        t = _make_task(TrueOrochiTask)
        t.frame = object()

        def ocr(match=None, box=None, frame=None, **kw):
            if not ocr_hits:
                return []
            pattern = getattr(match, 'pattern', match) or ''
            return ocr_hits(pattern, box)

        t.ocr = Mock(side_effect=ocr)
        t.find_one = Mock(side_effect=lambda name, **kw: (found or {}).get(name))
        t.find_feature = Mock(return_value=list(x_buttons or []))
        t._find_home_features = Mock(return_value=home)
        return t

    def _action(self, task):
        from src.tasks.stop_navigation import default_return_action

        return default_return_action(task, task.frame)

    def test_exit_dialog_confirms_leave(self):
        def hits(pattern, box):
            if '确认|确定' in pattern:
                return [_hit('确定')]
            return [_hit('是否退出战斗')]

        t = self._task(ocr_hits=hits)
        action, button = self._action(t)
        self.assertEqual((action, button.name), ('dialog', '确定'))

    def test_game_exit_dialog_clicks_cancel_instead(self):
        def hits(pattern, box):
            if '确认|确定' in pattern:
                return [_hit('确定')]
            if '取消' in pattern:
                return [_hit('取消')]
            return [_hit('是否退出游戏')]

        action, button = self._action(self._task(ocr_hits=hits))
        self.assertEqual((action, button.name), ('dialog', '取消'))

    def test_unrelated_confirm_dialog_clicks_cancel(self):
        def hits(pattern, box):
            if '确认|确定' in pattern:
                return [_hit('确认')]
            if '取消' in pattern:
                return [_hit('取消')]
            return [_hit('是否领取奖励')]

        action, button = self._action(self._task(ocr_hits=hits))
        self.assertEqual((action, button.name), ('dialog', '取消'))

    def test_battle_mode_leaves_via_battle_exit(self):
        def hits(pattern, box):
            if '自动|手动' in pattern:
                return [_hit('自动')]
            return []

        t = self._task(ocr_hits=hits)
        action, button = self._action(t)
        self.assertEqual(action, 'leave')
        self.assertEqual(button, t.box_of_screen(*t.BATTLE_EXIT_RECT))

    def test_home_detected_and_back_button_follows(self):
        t = self._task(home=True)
        self.assertEqual(self._action(t), ('home', None))
        back = SimpleNamespace(name='Back')
        t = self._task(found={'Back': back})
        action, button = self._action(t)
        self.assertEqual((action, button), ('back', back))

    def test_top_right_cancel_and_wait_fallbacks(self):
        x = SimpleNamespace(name='Cancel_Old')
        t = self._task(x_buttons=[x])
        action, button = self._action(t)
        self.assertEqual((action, button), ('close', x))
        t = self._task()
        self.assertEqual(self._action(t), ('wait', None))


@requires_ok
class HubStopCancelsMatchingTest(unittest.TestCase):
    """组队类任务在排队中手动停止：退场识别先取消匹配（横幅的叉叉 → 弹窗的「确定」），横幅没了才算
    回到庭院；取消匹配弹窗上的「确定」不能让通用规则点成「取消」。"""

    def _task(self):
        from src.tasks.BuffBattleTask import BuffBattleTask
        from src.tasks.mixins.team_hub import TeamHubNavigator
        from tests.test_team_hub import FakeFrame, _make_fake

        task = _make_fake(TeamHubNavigator, BuffBattleTask)
        task.frame = FakeFrame()
        task._find_home_features = Mock(return_value=True)   # 庭院特征在，横幅也挂着
        return task

    def _action(self, task):
        from src.tasks.stop_navigation import default_return_action

        return default_return_action(task, task.frame)

    def test_the_banner_is_cancelled_before_the_courtyard_counts_as_home(self):
        task = self._task()
        task.add_text(0.5, 0.07, '前方约有0排队')
        action, button = self._action(task)
        self.assertEqual(action, 'cancel_match')
        self.assertEqual(button, task.box_of_screen(*task.MATCH_BANNER_CLOSE_RECT))

    def test_the_cancel_dialog_is_confirmed_not_cancelled(self):
        task = self._task()
        task.add_text(0.5, 0.07, '前方约有0排队')
        task.add_text(0.62, 0.72, '确定')            # 确认弹窗压在庭院上，横幅还在
        task.add_text(0.38, 0.72, '取消')
        action, button = self._action(task)
        self.assertEqual((action, button.name), ('cancel_match', '确定'))

    def test_a_courtyard_without_a_banner_is_home(self):
        task = self._task()
        self.assertEqual(self._action(task), ('home', None))


@requires_ok
class BattleTaskStopWiringTest(unittest.TestCase):
    """BuffBattleTask.run 捕获手动停止异常 → 排队共享回庭院动作 → 原样上抛。"""

    def setUp(self):
        from src.tasks.TrueOrochiTask import TrueOrochiTask

        self.capture = Mock()
        self.executor = SimpleNamespace(
            scene=None, method=self.capture, interaction=object(), paused=False,
            exit_event=Mock(), current_job=None, exclusive_owner=None, submit=Mock(),
            can_capture=Mock(return_value=True), is_executor_thread=lambda: True,
            blocked_by_pause=lambda: False, lock=threading.RLock(),
            _job_queue=[], onetime_tasks=[], current_task=None,
        )
        self.executor.exit_event.is_set.return_value = False
        self.task = TrueOrochiTask(self.executor, None)
        self.task.config = self.task.default_config.copy()
        self.task.log_summary = Mock()
        self.task.log_info = Mock()
        self.task.log_warning = Mock()
        self.task.click_box = Mock()

    def test_manual_stop_queues_generic_return_home(self):
        from ok import TaskDisabledException
        from ok.task.TaskExecutor import TaskExecutor

        self.executor.current_task = self.task
        self.task._enabled = True

        def stop():
            self.task._enabled = False
            TaskExecutor.check_enabled(self.executor)

        self.task._run_impl = stop
        with self.assertRaises(TaskDisabledException):
            self.task.run()
        self.executor.submit.assert_called_once()


@requires_ok
@requires_local_frames('79', '175', '44', '103', '61', '60', '05', '76', '331', '333')
class StopScreenReplayTest(VisionFrameTest):
    """通用退场识别在真实素材上的分层命中（含真蛇房间/准备页）。"""

    def test_generic_return_action_on_real_frames(self):
        from src.tasks.BaseBattleTask import BaseBattleTask
        from src.tasks.stop_navigation import default_return_action

        task = self.task(BaseBattleTask)
        for number, action, name in (
                ('79', 'home', None), ('175', 'home', None),
                ('44', 'back', 'Home_Button'), ('103', 'back', 'Back'),
                ('61', 'dialog', '确定'), ('60', 'dialog', '确认'), ('05', 'dialog', '取消'),
                ('76', 'leave', None),
                ('331', 'back', 'Back'), ('333', 'leave', None)):
            with self.subTest(frame=number):
                self.set_frame(number)
                result, button = default_return_action(task, self.executor.frame)
                self.assertEqual(result, action, number)
                if action == 'home':
                    self.assertIsNone(button)
                elif name is not None:
                    self.assertEqual(button.name, name)
                else:
                    expect = task.box_of_screen(*(task.BATTLE_EXIT_RECT if action == 'leave'
                                                  else task.CONTINUE_TAP_RECT))
                    self.assertEqual((button.x, button.y), (expect.x, expect.y))


@requires_ok
@requires_local_frames('190', '229', '357', '79', '175')
class HubStopReplayTest(VisionFrameTest):
    """组队类任务停止时的退场识别：庭院里挂着匹配横幅（御魂智能匹配、石距、妖气封印）先取消匹配，
    没有横幅的庭院才算到位；停止后的整段收尾从横幅开始，先点叉叉，横幅没了报回到庭院。"""

    def test_a_courtyard_with_a_matching_banner_cancels_first(self):
        from src.tasks.YoukiSealTask import YoukiSealTask
        from src.tasks.stop_navigation import default_return_action

        task = self.task(YoukiSealTask)
        for number in ('190', '229', '357'):
            with self.subTest(frame=number):
                self.set_frame(number)
                action, button = default_return_action(task, self.executor.frame)
                self.assertEqual(action, 'cancel_match')
                self.assertEqual(button, task.box_of_screen(*task.MATCH_BANNER_CLOSE_RECT))
        for number in ('79', '175'):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertEqual(default_return_action(task, self.executor.frame), ('home', None))

    def test_the_stopped_job_cancels_the_queue_before_reporting_home(self):
        from src.tasks.YoukiSealTask import YoukiSealTask
        from src.tasks.stop_navigation import _return_home, default_return_action

        task = self.task(YoukiSealTask)
        pages = iter(('357', '79'))                 # 点了叉叉横幅就没了（弹窗由识别的单测覆盖）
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
                                     default_return_action, '妖气封印'))
        task.click_box.assert_called_once()
        clicked = task.click_box.call_args.args[0]
        expect = task.box_of_screen(*task.MATCH_BANNER_CLOSE_RECT)
        self.assertEqual((clicked.x, clicked.y), (expect.x, expect.y))
