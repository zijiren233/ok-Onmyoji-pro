"""回归测试：任务生命周期、登录恢复标志与真实鼠标滑动清理。"""
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from datetime import datetime
from unittest.mock import Mock, patch

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from tests._support import OK_AVAILABLE, requires_ok

if OK_AVAILABLE:
    from ok import TaskDisabledException
    from src.tasks.AutoLoginTask import AutoLoginTask
    from src.tasks.BaseOmjTask import BaseOmjTask
    from src.tasks.BatchRunnerTask import BatchRunnerTask
    from src.tasks.mixins.swipe_backend import SwipeBackendMixin
    from src.tasks.verify.runner import VerifyRunner


@requires_ok
class RunSafeLifecycleTest(unittest.TestCase):
    """run_safe 结束后应恢复实例原有的嵌套状态。"""

    def _task(self, initial, body):
        class Probe(BaseOmjTask):
            def __init__(self):
                self._in_run_safe = initial
                self.body_seen = None
                self.recorded = 0

            def _run_safe_body(self):
                self.body_seen = self._in_run_safe
                return body()

            def _record_active(self, _elapsed):
                self.recorded += 1

        return Probe()

    def test_restores_false_after_success(self):
        task = self._task(False, lambda: True)
        self.assertTrue(task.run_safe())
        self.assertTrue(task.body_seen)
        self.assertFalse(task._in_run_safe)
        self.assertEqual(task.recorded, 1)

    def test_restores_existing_true_after_exception(self):
        def fail():
            raise RuntimeError("probe")

        task = self._task(True, fail)
        with self.assertRaises(RuntimeError):
            task.run_safe()
        self.assertTrue(task._in_run_safe)
        self.assertEqual(task.recorded, 1)


@requires_ok
class SessionRecoveryTest(unittest.TestCase):
    def task(self, logged_in=False, connected=True):
        task = Mock()
        task.logged_in = logged_in
        task.executor.device_manager.device_connected.return_value = connected
        task.fail_count = {}
        task.name = '测试任务'
        task.find_feature.return_value = []
        task.run.return_value = True
        return task

    def test_cold_start_runs_only_after_success_without_a_second_login_wait(self):
        for started in (True, False):
            with self.subTest(started=started):
                task = self.task(connected=False)
                task.start_game.return_value = started
                self.assertEqual(BaseOmjTask._run_safe_body(task), started)
                self.assertEqual(task.run.call_count, int(started))
                task._wait_for_login.assert_not_called()

    def test_reconnected_process_must_reach_a_game_scene(self):
        for ready in (True, False):
            with self.subTest(ready=ready):
                task = self.task(logged_in=True)
                task.unexpected_error.side_effect = lambda: setattr(task, 'logged_in', False)
                task._wait_for_login.return_value = ready
                self.assertEqual(BaseOmjTask._run_safe_body(task), ready)
                task._wait_for_login.assert_called_once()
                task.find_feature.assert_not_called()
                self.assertEqual(task.run.call_count, int(ready))

    def test_restart_interrupted_after_launch_propagates_stop(self):
        task = self.task(logged_in=True)
        task.executor.config = {'adb': {'packages': ['test.game']}}
        task.sleep.side_effect = [None, TaskDisabledException()]
        with self.assertRaises(TaskDisabledException):
            BaseOmjTask.restart_game(task)
        self.assertFalse(task.logged_in)

    def test_other_device_login_preserves_dialog(self):
        task = self.task(logged_in=True)
        task.ocr.return_value = [types.SimpleNamespace(name='您的账号已在其他设备上登录')]
        task._kick_check.side_effect = RuntimeError('被挤下线')
        with self.assertRaisesRegex(RuntimeError, '被挤下线'):
            BaseOmjTask.unexpected_error(task)
        task.restart_game.assert_not_called()

    def test_connecting_popup_defers_to_outer_timeout_without_accepting_background(self):
        task = self.task(logged_in=True)
        task.ocr.return_value = [types.SimpleNamespace(name='正在连接')]
        task.unexpected_error.side_effect = lambda: BaseOmjTask.unexpected_error(task)
        self.assertFalse(BaseOmjTask.log_page(task))
        self.assertFalse(task.logged_in)
        task.base_scene.assert_not_called()
        task.sleep.assert_called_once()
        task.ocr.assert_called_once()
        task.restart_game.assert_not_called()

    def test_return_home_after_reconnect_must_leave_exploration(self):
        for arrived in (True, False):
            with self.subTest(arrived=arrived):
                task = self.task()
                task._dismiss_top_right_cancel.return_value = False
                task.Back_Home_loop.side_effect = [False, arrived]
                task.In_Home.return_value = False
                task._wait_for_login.return_value = True
                self.assertEqual(BaseOmjTask.Back_Home(task), arrived)
                task.restart_game.assert_not_called()


@requires_ok
class AutoLoginRecoveryFlagTest(unittest.TestCase):
    """登录探测不能吞掉等待自动恢复消费的手动失败标志。"""

    def test_base_scene_keeps_onetime_failure(self):
        class Probe(AutoLoginTask):
            def __init__(self):
                self._logged_in = False
                self._onetime_failed = True

            @property
            def logged_in(self):
                return self._logged_in

            @logged_in.setter
            def logged_in(self, value):
                self._logged_in = value

            @property
            def onetime_failed(self):
                return self._onetime_failed

            @onetime_failed.setter
            def onetime_failed(self, value):
                self._onetime_failed = value

            def _humanize_reset(self):
                pass

            def base_scene(self):
                return True

        task = Probe()
        task.run()
        self.assertTrue(task.logged_in)
        self.assertTrue(task.onetime_failed)


@requires_ok
class SwipeFallbackCleanupTest(unittest.TestCase):
    """真实鼠标回退在移动异常后必须释放已按下的左键。"""

    def test_device_backend_receives_one_native_swipe_without_moving_desktop_mouse(self):
        from ok.device.interaction_methods.adb import ADBInteraction

        class Framework:
            swipe = Mock()

        class Probe(SwipeBackendMixin, Framework):
            _coop_gate = Mock()
            _swipe_real_mouse = Mock(side_effect=AssertionError('ADB 设备不使用桌面鼠标'))
            executor = types.SimpleNamespace(interaction=Mock(spec=ADBInteraction), reset_scene=Mock())

        Probe().swipe(20, 40, 20, 200, duration=0.6, after_sleep=0.2, settle_time=1)
        Framework.swipe.assert_called_once_with(20, 40, 20, 200, duration=0.6, after_sleep=0.2, settle_time=1)

    def test_release_before_framework_fallback(self):
        events = []

        class Controller:
            def __init__(self):
                self.position_count = 0

            @property
            def position(self):
                return None

            @position.setter
            def position(self, value):
                self.position_count += 1
                events.append(("position", value))
                if self.position_count == 2:
                    raise RuntimeError("move failed")

            def press(self, button):
                events.append(("press", button))

            def release(self, button):
                events.append(("release", button))

        left = object()
        fake_pynput = types.ModuleType("pynput")
        fake_pynput.mouse = types.SimpleNamespace(
            Button=types.SimpleNamespace(left=left),
            Controller=Controller,
        )

        class FrameworkSwipe:
            def swipe(self, *args, **kwargs):
                events.append(("fallback", args, kwargs))

        class Probe(SwipeBackendMixin, FrameworkSwipe):
            def __init__(self):
                self.executor = types.SimpleNamespace(
                    reset_scene=lambda: None,
                    interaction=types.SimpleNamespace(
                        capture=types.SimpleNamespace(
                            get_abs_cords=lambda x, y: (x, y)
                        )
                    )
                )

            def _coop_gate(self):
                pass

            def log_warning(self, message):
                events.append(("warning", message))

        with patch.dict(sys.modules, {"pynput": fake_pynput}):
            with patch("src.tasks.mixins.swipe_backend.time.sleep"):
                Probe()._swipe_real_mouse(10, 20, 30, 40, duration=0.1, after_sleep=0)

        kinds = [event[0] for event in events]
        self.assertLess(kinds.index("release"), kinds.index("fallback"))


@requires_ok
class StopPropagationTest(unittest.TestCase):
    """批量运行器在项目间停止时必须把停止状态交给框架。"""

    def test_stopping_during_interval_does_not_start_next_batch_item(self):
        from src import batch_model as bm
        from src.globals import TASK_MAP

        task = BatchRunnerTask.__new__(BatchRunnerTask)
        task._enabled = True
        task.config = {"_batch_id": "b1", "_batch": ""}
        task._batch_chain = ()
        task.log_warning = lambda *_args, **_kwargs: None
        task.log_info = lambda *_args, **_kwargs: None
        task._config_folder = lambda: "configs"
        first, second = list(TASK_MAP)[:2]
        batch = {"id": "b1", "name": "批次", "items": [
            {"task": first, "interval": 5}, {"task": second}]}
        task._run_item = Mock(return_value=(True, ""))
        task.info_set = Mock()
        task.sleep = Mock(side_effect=lambda _: setattr(task, "_enabled", False))
        with patch.object(bm, "load_batches", return_value={"batches": [batch]}), \
                patch.object(bm, "find_batch_problems", return_value=[]):
            with self.assertRaises(TaskDisabledException):
                task.run()
        task.sleep.assert_called_once_with(5)
        task._run_item.assert_called_once_with(first, batch["items"][0], "b1")

    def test_verify_runner_raises_before_next_item_after_stop(self):
        task = VerifyRunner.__new__(VerifyRunner)
        task._enabled = False
        task.config = {"遇失败继续": True}
        task.log_info = lambda *_args, **_kwargs: None
        with self.assertRaises(TaskDisabledException):
            task._run_list([object])

    def test_stop_in_last_batch_item_propagates(self):
        from src import batch_model as bm
        from src.globals import TASK_MAP

        task = BatchRunnerTask(types.SimpleNamespace(scene=None, config_folder=""), None)
        task._enabled = True
        task.config = {"_batch_id": "b1", "_batch": ""}
        task.log_warning = task.log_info = Mock()
        name = next(iter(TASK_MAP))
        batch = {"id": "b1", "name": "日常", "items": [{"task": name}]}

        def finish(*_):
            task._enabled = False
            return True, ""

        task._run_item = finish
        with patch.object(bm, "load_batches", return_value={"batches": [batch]}), \
                patch.object(bm, "find_batch_problems", return_value=[]):
            with self.assertRaises(TaskDisabledException):
                task.run()
        self.assertNotIn("执行完毕", str(task.log_info.call_args_list))

    def test_stop_in_batch_child_setup_prevents_execution(self):
        from src.globals import TASK_MAP

        task = BatchRunnerTask(types.SimpleNamespace(scene=None), None)
        child = Mock()
        task._enabled = True
        child.after_init.side_effect = lambda **_: setattr(task, "_enabled", False)
        with patch.dict(TASK_MAP, {"日常": Mock(return_value=child)}):
            with self.assertRaises(TaskDisabledException):
                task._run_item("日常", {}, "b1")
        child.run_safe.assert_not_called()

    def test_stop_during_child_setup_preserves_idle_executor(self):
        task = VerifyRunner.__new__(VerifyRunner)
        task._executor = types.SimpleNamespace(current_task=None)
        task._app = task.scene = None
        task.config = {}
        task._enabled = True
        task.log_info = task.info_set = Mock()
        task.check = Mock()

        class Child:
            TITLE = "子项"
            run = Mock(return_value=True)
            disable = Mock()

            def __init__(self, *_):
                self.config = {}

            def after_init(self, **_):
                task._enabled = False

        with patch("src.tasks.verify.runner.communicate"):
            with self.assertRaises(TaskDisabledException):
                task._run_list([Child])
        Child.run.assert_not_called()
        self.assertIsNone(task.executor.current_task)
        self.assertIsNone(task._active_task)
        task.check.assert_not_called()


@requires_ok
class OcrClickTest(unittest.TestCase):
    def test_wait_after_click_supports_existing_call_styles(self):
        task = BaseOmjTask.__new__(BaseOmjTask)
        task.wait_ocr = Mock(return_value=[types.SimpleNamespace(name="创建")])
        task.click_box = Mock()
        task.log_info = Mock()
        for args, kwargs, expected in (((), {}, 0.5), ((1.2,), {}, 1.2),
                                       ((), {"sleep": 2}, 2), ((), {"after_sleep": 0}, 0)):
            with self.subTest(args=args, kwargs=kwargs):
                self.assertTrue(task.ocr_and_click("创建", *args, **kwargs))
                self.assertEqual(task.click_box.call_args.kwargs["after_sleep"], expected)


@requires_ok
class VerifyBatchNameTest(unittest.TestCase):
    def test_punctuation_in_batch_name(self):
        from ok.util.config import Config
        from src.tasks.verify.config_checks import VerifyBatchConfig

        task = VerifyBatchConfig.__new__(VerifyBatchConfig)
        task.log_info = Mock()
        task._results = []
        with tempfile.TemporaryDirectory() as folder, patch.object(Config, "config_folder", folder):
            task._executor = types.SimpleNamespace(config_folder=folder)
            Path(folder, "batch.json").write_text(
                '{"batches":[{"id":"b1","name":"日常（上午）","items":[]}]}', encoding="utf-8")
            self.assertTrue(task.verify())
            self.assertIn("日常（上午）", str(task.log_info.call_args_list))


@requires_ok
class LoopSettingsTest(unittest.TestCase):
    def test_self_check_matches_task_settings(self):
        from ok.util.config import Config
        from src.tasks.verify.battle import VerifyLoopConfig

        with tempfile.TemporaryDirectory() as folder, patch.object(Config, "config_folder", folder):
            task = VerifyLoopConfig(types.SimpleNamespace(scene=None, config_folder=folder), None)
            task.log_info = Mock()
            path = Path(folder, "ExploreRaidLoopTask.json")
            for config, expected in (
                (None, True),
                ({"Tickets": 0, "Loop Minutes": 1, "Daily Active Hours": 0, "Long Rest Minutes": 0}, True),
                ({"Tickets": 30, "Loop Minutes": 1440, "Daily Active Hours": 24, "Long Rest Minutes": 1440}, True),
                ({"Tickets": -1}, False), ({"Tickets": 31}, False),
                ({"Loop Minutes": 0}, False), ({"Loop Minutes": 1441}, False),
                ({"Daily Active Hours": 25}, False), ({"Daily Active Hours": 1, "Long Rest Minutes": -1}, False),
                ({"Daily Active Hours": 1, "Long Rest Minutes": 1.5}, False),
                ({"Daily Active Hours": 0, "Long Rest Minutes": -1}, True),
                ({"RealmRaid": False, "Tickets": 31}, True),
            ):
                with self.subTest(config=config):
                    if config is not None:
                        path.write_text(json.dumps(config), encoding="utf-8")
                    task._results = []
                    self.assertEqual(task.verify(), expected)

    def test_zero_ticket_threshold_and_zero_rest_are_honored(self):
        from src.tasks.ExploreRaidLoopTask import ExploreRaidLoopTask

        app = types.SimpleNamespace()
        task = ExploreRaidLoopTask(types.SimpleNamespace(scene=None), app)
        task.config = {"Tickets": 0, "Long Rest Minutes": 0, "Daily Active Hours": 1}
        task._tickets_ocr_now = Mock(return_value=0)
        task.log_info = Mock()
        self.assertTrue(task._explore_stop_check(float("inf")))
        self.assertEqual(task._explore_stop_reason, "full")
        now = datetime(2026, 1, 4, 12)
        state = task._schedule_state()
        state.update(date=now.date(), active=3600)
        self.assertEqual(task.humanize_schedule_blocked(now), (False, ""))
        self.assertEqual(app._humanize_schedule_state["active"], 0)


@requires_ok
class VerifyOwnerSettingsTest(unittest.TestCase):
    def test_overrides_restore_on_return_and_on_error(self):
        from src.tasks.verify.mixin import VerifyMixin

        class Owner:
            def run(self):
                return self.body(dict(self.config))

        class Probe(VerifyMixin, Owner):
            pass

        task = Probe.__new__(Probe)
        task.config = {"AttackNumber": 5, "UserStatus": "队长"}
        task.check = Mock()
        for result in (True, RuntimeError("interrupted")):
            with self.subTest(result=result):
                task.body = Mock(side_effect=[result])
                if isinstance(result, Exception):
                    with self.assertRaises(RuntimeError):
                        task._run_owner()
                else:
                    self.assertTrue(task._run_owner())
                task.body.assert_called_once_with({"AttackNumber": 1, "UserStatus": "单人"})
                self.assertEqual(task.config, {"AttackNumber": 5, "UserStatus": "队长"})


@requires_ok
class UberBossResourceTest(unittest.TestCase):
    def setUp(self):
        from src.tasks.UberBossTask import UberBossTask

        self.task = UberBossTask(types.SimpleNamespace(scene=None), None)
        self.task.config = dict(self.task.default_config)
        self.task.box_of_screen = Mock()
        self.task.log_info = self.task.log_warning = Mock()
        self.task.sleep = self.task.click_rect_random = Mock()

    def test_missing_or_unreadable_resource_blocks_entry(self):
        for text in ([], [types.SimpleNamespace(name="体力")]):
            with self.subTest(text=text):
                self.task.wait_ocr = Mock(side_effect=[True, True, text])
                self.assertFalse(self.task.page())

    def test_zero_is_valid(self):
        self.task.wait_ocr = Mock(side_effect=[True, [types.SimpleNamespace(name="0/100")]])
        self.assertTrue(self.task.get_ap())
        self.assertEqual(self.task.ap, 0)

    def test_unreadable_resource_after_win_stops_before_next_summon(self):
        task = self.task
        task.two = 2
        task.select_boss = Mock(return_value=2)
        task._stamina_recent = Mock(return_value=False)
        task.wait_ocr = task.wait_click_ocr = task.wait_click_feature = task.wait_feature = Mock(return_value=True)
        task.find_one = Mock(return_value=True)
        task.wait_until = lambda check, **_: check()
        task.get_ap = Mock(return_value=False)
        task.snapshot = Mock()
        self.assertFalse(task.battle())
        self.assertEqual(task.two, 1)
        self.assertEqual(task.get_ap.call_count, 3)
        task.select_boss.assert_called_once()

    def test_stamina_dialog_after_challenge_ends_without_recording_a_win(self):
        task = self.task
        task.two = 2
        task.select_boss = Mock(return_value=2)
        task.wait_ocr = task.wait_click_ocr = task.wait_click_feature = Mock(return_value=True)
        task._stamina_recent = Mock(side_effect=(False, True, True))
        task.find_one = Mock(side_effect=AssertionError("体力不足，没有开战"))
        task.wait_until = lambda check, **_: check()
        self.assertTrue(task.battle())
        task.select_boss.assert_called_once()
        self.assertEqual(task.two, 2)


if __name__ == "__main__":
    unittest.main()
