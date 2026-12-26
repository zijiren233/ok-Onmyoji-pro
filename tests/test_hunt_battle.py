from dataclasses import dataclass
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tests._support import requires_ok
from tests._vision_frames import VisionFrameTest


@dataclass
class Frame:
    live: int | None = None
    result: int | None = None
    victory: bool = False
    prompt: str = ""
    confirm: bool = False
    done: bool = False
    hunt_detail: bool = False


@requires_ok
class HuntBattleTest(unittest.TestCase):
    def setUp(self):
        from src.tasks.HuntTask import HuntTask

        self.task = HuntTask(SimpleNamespace(scene=None), None)
        self.task.config = self.task.default_config.copy()
        self.task.box_of_screen = lambda *bounds: bounds
        self.task.sleep = Mock()
        self.task.wait_ocr = Mock(return_value=[SimpleNamespace(name="挑战")])
        self.task.log_info = Mock()
        self.task.log_warning = Mock()
        self.task.info_set = Mock()
        self.task.click_rect_random = Mock()
        self.task.click_box = Mock()
        self.task.battle_controls_visible = Mock(return_value=False)
        self.task.change_auto = Mock()
        self.task.switch_team_by_page_preset = Mock(return_value=True)
        self.task.Back_Home = Mock()

    def play(self, frames, *, run=False, closes=True):
        task = self.task
        frame = Frame()
        upcoming = iter(enumerate(frames))
        frame_index = -1
        self.retreat_frames = []
        self.pressed = []
        self.timeouts = []

        def wait_until(condition, time_out, **_):
            nonlocal frame, frame_index
            self.timeouts.append(time_out)
            if frame_index >= 0 and (result := condition()):
                return result
            for sample in upcoming:
                frame_index, frame = sample
                task.executor.frame = frame
                if result := condition():
                    return result
            return None

        def ocr(box, match=None, **_):
            texts = []
            if box == task.RESULT_BOX and frame.result is not None:
                texts = ["本次伤害", str(frame.result)]
            elif box == (0.041, 0.107, 0.135, 0.158) and frame.live is not None:
                texts = ["当前成绩"]
            elif box == task.DETAIL_CHALLENGE_BOX and frame.done:
                texts = ["已挑战"]
            elif box == task.TITLE_BOX and frame.hunt_detail:
                texts = ["狩猎战"]
            elif box == task.POPUP_OK_BOX and frame.confirm:
                texts = ["确定"]
            elif box == (0.29, 0.33, 0.73, 0.54) and frame.prompt:
                texts = [frame.prompt]
            if isinstance(match, str):
                texts = [text for text in texts if text == match]
            elif match is not None:
                texts = [text for text in texts if match.search(text)]
            return [SimpleNamespace(name=text) for text in texts]

        def click_rect(box, **_):
            nonlocal frame
            if box == task.CONTINUE_TAP_RECT:
                self.assertTrue(frame.victory or frame.result is not None)
                self.pressed.append("右下空白")
                if closes:
                    frame = Frame(hunt_detail=True, done=True)
                    task.executor.frame = frame
            else:
                self.assertEqual(box, task.BATTLE_EXIT_RECT)
                self.retreat_frames.append(frame_index)

        task.wait_until = wait_until
        task.ocr = ocr
        def find_one(name, **_):
            return SimpleNamespace(name=name) if frame.victory and name == "Battle_Success" else None

        task.find_one = find_one
        task.click_rect_random.side_effect = click_rect
        task.click_box.side_effect = lambda button, **_: self.pressed.append(button.name)
        with (patch("src.tasks.HuntTask.read_battle_score", side_effect=lambda _: frame.live),
              patch("src.tasks.HuntTask.time.monotonic", side_effect=lambda: 10 + frame_index)):
            return task.run() if run else task.battle()

    def test_touch_waits_for_one_point(self):
        self.task.config["Score Mode"] = "摸一下"
        frames = [Frame(1), Frame(), Frame(1), Frame(0), Frame(1), Frame(1), Frame(1),
                  Frame(prompt="退出本次战斗", confirm=True), Frame(result=1)]
        self.assertTrue(self.play(frames))
        self.assertEqual(self.retreat_frames, [6])
        self.assertEqual(self.pressed, ["挑战", "确定", "右下空白"])
        self.task.info_set.assert_called_once_with("本次伤害", "1")

    def test_custom_stops_at_exact_point_threshold(self):
        self.task.config.update({"Score Mode": "自定义成绩", "Hunt Target Score": 2})
        frames = [Frame(19_999), Frame(19_999), Frame(20_000), Frame(20_000), Frame(20_003), Frame(result=20_016)]
        self.assertTrue(self.play(frames))
        self.assertEqual(self.retreat_frames, [4])
        self.task.info_set.assert_called_once_with("本次伤害", "20,016")

    def test_full_battle_never_requests_retreat(self):
        # 旧配置没有成绩模式，且保存的 210 秒低于麒麟单场的 4 分钟时长。
        del self.task.config["Score Mode"]
        self.task.config["BattleTime"] = 210
        self.assertTrue(self.play([Frame(100_000), Frame(100_001), Frame(result=100_002)]))
        self.assertEqual(self.retreat_frames, [])
        self.assertGreaterEqual(max(self.timeouts), 270)
        self.task.info_set.assert_called_once_with("本次伤害", "100,002")

    def test_immediate_result_skips_auto(self):
        self.assertTrue(self.play([Frame(result=12)]))
        self.task.change_auto.assert_not_called()
        self.assertEqual(self.pressed, ["挑战", "右下空白"])
        self.task.info_set.assert_called_once_with("本次伤害", "12")

    def test_natural_result_precedes_live_score_from_same_frame(self):
        self.task.config["Score Mode"] = "摸一下"
        self.assertTrue(self.play([Frame(1233), Frame(1234, result=1234, victory=True)]))
        self.assertEqual(self.retreat_frames, [])
        self.assertEqual(self.pressed, ["挑战", "右下空白"])

    def test_unconfirmed_retreat_waits_for_natural_result(self):
        self.task.config["Score Mode"] = "摸一下"
        frames = [Frame(2), Frame(3), Frame(4), Frame(prompt="是否领取奖励", confirm=True), Frame(result=76)]
        self.assertTrue(self.play(frames))
        self.assertEqual(self.retreat_frames, [2])
        self.assertEqual(self.pressed, ["挑战", "右下空白"])
        self.task.info_set.assert_called_once_with("本次伤害", "76")

    def test_retreat_click_alone_cannot_complete_battle(self):
        self.task.config["Score Mode"] = "摸一下"
        for confirmed in (True, False):
            with self.subTest(confirmed=confirmed):
                frames = [Frame(1), Frame(1), Frame(1), Frame(prompt="退出本次战斗", confirm=confirmed),
                          Frame(done=True)]
                self.assertFalse(self.play(frames))
                self.assertEqual(self.retreat_frames, [2])
                self.assertEqual("确定" in self.pressed, confirmed)
                self.task.info_set.assert_not_called()

    def test_return_to_completed_hunt_detail_without_final_damage(self):
        self.task.config["Score Mode"] = "摸一下"
        frames = [Frame(2), Frame(3), Frame(4), Frame(prompt="退出本次战斗", confirm=True),
                  Frame(done=True, hunt_detail=True)]
        self.assertTrue(self.play(frames))
        self.assertEqual(self.retreat_frames, [2])
        self.task.info_set.assert_not_called()

    def test_victory_without_damage_does_not_report_target_as_result(self):
        self.task.config.update({"Score Mode": "自定义成绩", "Hunt Target Score": 2})
        self.assertTrue(self.play([Frame(19_999), Frame(victory=True)]))
        self.assertEqual(self.retreat_frames, [])
        self.task.info_set.assert_not_called()

    def test_daily_run_under_target_reports_result_and_does_not_restart(self):
        task = self.task
        task.config.update({"Score Mode": "自定义成绩", "Hunt Target Score": 2})
        task.in_home_and_back = Mock()
        task._humanize_reset = Mock()
        task.hunt_page = Mock(return_value=True)
        task.log_summary = Mock()
        self.assertTrue(self.play([Frame(15_000), Frame(result=19_999)], run=True))
        self.assertEqual(self.retreat_frames, [])
        self.assertEqual(self.pressed, ["挑战", "右下空白"])
        task.info_set.assert_called_once_with("本次伤害", "19,999")
        self.assertTrue(any("未达目标" in c.args[0] for c in task.log_warning.call_args_list))
        task.hunt_page.assert_called_once()
        task.Back_Home.assert_called_once()

    def test_persistent_result_does_not_start_home_navigation(self):
        self.task.in_home_and_back = Mock()
        self.task.hunt_page = Mock(return_value=True)
        self.task.log_summary = Mock()
        self.assertFalse(self.play([Frame(result=1234)], run=True, closes=False))
        self.assertEqual(self.pressed, ["挑战"] + ["右下空白"] * 3)
        self.task.Back_Home.assert_not_called()

    def test_invalid_settings_preserve_daily_attempt_and_team(self):
        task = self.task
        task.config.update({"Preset Enable": True, "Team Name": "麒麟"})
        for mode, value in (("自定义成绩", 0), ("自定义成绩", -1), ("自定义成绩", 1.5),
                            ("自定义成绩", True), ("自定义成绩", "坏值"),
                            ("自定义成绩", 100_000_000), ("未知模式", 1)):
            with self.subTest(mode=mode, value=value):
                task.config.update({"Score Mode": mode, "Hunt Target Score": value})
                self.assertFalse(task.battle())
                task.switch_team_by_page_preset.assert_not_called()
                task.click_box.assert_not_called()
                task.click_rect_random.assert_not_called()
                task.change_auto.assert_not_called()

    def test_completed_day_takes_precedence_over_invalid_settings(self):
        task = self.task
        task.config.update({"Score Mode": "自定义成绩", "Hunt Target Score": 0})
        task.wait_ocr.return_value = [SimpleNamespace(name="已挑战")]
        self.assertTrue(task.battle())
        task.click_box.assert_not_called()
        task.click_rect_random.assert_not_called()
        task.change_auto.assert_not_called()


class HuntResultFrameTest(VisionFrameTest):
    def test_ready_battle_and_fast_result(self):
        from src.tasks.HuntTask import HuntTask

        for frames, state, clicks in ((('75', '75', '75', '76'), 'battle', [1]),
                                      (('75', '77'), 'settled', []), (('76',), 'battle', [])):
            with self.subTest(frames=frames):
                task = self.task(HuntTask)
                pressed = []

                def poll(condition, **_):
                    for index, frame in enumerate(frames):
                        self.set_frame(frame)
                        self.executor.frame = self.executor.frame.copy()
                        task.click_box = lambda *a, **kw: pressed.append(index)
                        if result := condition():
                            return result

                task.wait_until = poll
                # 鼓面确认窗按时间计，机器负载高时两拍之间会超过窗口长度：钉住时钟只留帧数口径
                with patch("src.tasks.mixins.battle_entry.time", SimpleNamespace(monotonic=lambda: 0.0)):
                    self.assertEqual(task.wait_battle_start(task._hunt_entry_state), (state, bool(clicks)))
                self.assertEqual(pressed, clicks)

    def test_hunt_score_identifies_battle_when_controls_are_hidden(self):
        from src.tasks.HuntTask import HuntTask

        task = self.task(HuntTask)
        task.battle_controls_visible = Mock(return_value=False)
        for frame, state in (('75', None), ('76', 'battle'), ('77', 'settled')):
            with self.subTest(frame=frame):
                self.set_frame(frame)
                self.assertEqual(task._hunt_entry_state(), state)

    def test_retreat_confirmation_only_accepts_combat_exit(self):
        from src.tasks.HuntTask import HuntTask

        task = self.task(HuntTask)
        for frame, expected in (("61", True), ("276", True), ("60", False), ("266", False), ("76", False)):
            with self.subTest(frame=frame):
                self.set_frame(frame)
                self.assertEqual(bool(task._exit_confirmation()), expected)

    def test_completed_detail_reads_own_row_after_retreat(self):
        from src.tasks.HuntTask import HuntTask

        task = self.task(HuntTask)
        self.set_frame("76")
        task.click_rect_random = Mock(side_effect=lambda *a, **kw: self.set_frame("78"))
        task.click_box = Mock()
        task.info_set = Mock()
        def wait(condition, **_):
            for _ in range(4):
                if event := condition():
                    return event
        task.wait_until = wait
        with patch("src.tasks.HuntTask.read_battle_score", return_value=1):
            self.assertTrue(task._wait_hunt_result(1))
        task.info_set.assert_called_once_with("本次伤害", "71,160,000")
        task.click_box.assert_not_called()

    def test_natural_settlement_reports_final_damage_without_retreat(self):
        from src.tasks.HuntTask import HuntTask

        task = self.task(HuntTask)
        self.set_frame("77")
        task.wait_until = lambda condition, **_: condition()
        task.sleep = Mock()
        task.click_box = Mock()
        remaining = iter(("77", "78"))
        task.click_rect_random = Mock(side_effect=lambda *_, **__: self.set_frame(next(remaining)))
        task.info_set = Mock()
        self.assertTrue(task._wait_hunt_result(80_000_000))
        self.assertEqual([call.args for call in task.click_rect_random.call_args_list],
                         [(task.CONTINUE_TAP_RECT,), (task.CONTINUE_TAP_RECT,)])
        task.info_set.assert_called_once_with("本次伤害", "71,160,000")


@requires_ok
class HuntSettingsTest(unittest.TestCase):
    def test_custom_field_visibility_and_persisted_value(self):
        from tempfile import TemporaryDirectory
        from ok.ui.qt.tasks.config_form import ConfigForm
        from ok.util.config import Config
        from src.tasks.HuntTask import HuntTask
        from tests.test_instances import _qapp

        app = _qapp()
        task = HuntTask(SimpleNamespace(scene=None), None)
        with TemporaryDirectory() as folder:
            config = Config("HuntTask", task.default_config, folder=folder)
            config["Hunt Target Score"] = 1234
            form = ConfigForm(task, config, task.default_config, task.config_description, task.config_type)
            mode = form.config_widget_by_key["Score Mode"]
            target = form.config_widget_by_key["Hunt Target Score"]
            for value in ("打满一场", "自定义成绩", "摸一下", "自定义成绩"):
                mode.combo_box.setCurrentIndex(mode.options.index(value))
                app.processEvents()
                self.assertEqual(target.isHidden(), value != "自定义成绩")
                self.assertEqual(config["Hunt Target Score"], 1234)
            form.close()
