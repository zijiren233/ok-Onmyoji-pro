"""回放阴界之门入口和重启后的登录流程。设备输入在点击边界替换。"""

from types import SimpleNamespace
from pathlib import Path
from unittest.mock import Mock, patch

from tests._vision_frames import VisionFrameTest


class GateAndRestartFrameTest(VisionFrameTest):
    def poll_entry(self, condition, **_):
        for _ in range(4):
            self.executor.frame = self.executor.frame.copy()
            if result := condition():
                return result
        return None

    def replay_clicks(self, task, steps):
        self.replay_wait_ocr(task)
        upcoming = iter(steps)

        def advance(text, **_):
            expected, frame = next(upcoming)
            self.assertIn(expected, text.name)
            if isinstance(frame, str):
                self.set_frame(frame)
            else:
                self.executor.frame = frame
                self.executor.method = SimpleNamespace(width=frame.shape[1], height=frame.shape[0])

        def wait_click(match, box, **_):
            hits = task.wait_ocr(match=match, box=box)
            if hits:
                advance(hits[0])
            return hits

        task.click_box = advance
        task.wait_click_ocr = wait_click
        return upcoming

    def test_gate_route_starts_and_completes_the_requested_round(self):
        from src.tasks.GateTask import GateTask

        battle = self.gate_round_panels()['36']
        for start_from_progress, target, button in ((True, 36, '确定'), (False, 1, '取消')):
            with self.subTest(button=button):
                task = self.task(GateTask)
                task.config.update({'Start From Progress': start_from_progress, 'Target Round': target})
                self.set_frame('196')
                task._enabled = True
                task.in_home_and_back = Mock()
                task.enter_lodge = Mock()
                task.log_summary = Mock()
                task._back_home_after_task = Mock()
                task._home_visible = Mock(return_value=True)     # 打完流程已回主页：基类的收尾兜底只看一眼
                task.change_auto = Mock()
                task._watch_target = Mock(return_value=True)
                task.wait_until = self.poll_entry
                transitions = [('阴界之门', '197'), ('阴界之门', '198')]
                if start_from_progress:
                    task.config.update({'Preset Enable': True, 'Team Name': '阴界之门', 'Group Name': '默认分组'})
                    transitions.extend([('默认分组', '199'), ('阴界之门', '199'), ('出战', '198')])

                    def open_preset(x, y, **_):
                        self.assertEqual((x, y), task.PRESET_ENTRY_POINT)
                        self.set_frame('199')

                    task.click_relative = open_preset
                transitions.extend([('挑战', '200'), (button, '201'), ('准备', battle)])
                steps = self.replay_clicks(task, transitions)

                def start_challenge(rect, **_):
                    self.assertEqual(rect, task.ROOM_CHALLENGE_RECT)
                    self.set_frame('202')

                task.click_rect_random = start_challenge
                self.assertTrue(task.run())
                self.assertEqual(list(steps), [])
                task.change_auto.assert_called_once_with()
                task._watch_target.assert_called_once_with(target)
                task._back_home_after_task.assert_called_once()

    def test_gate_unknown_page_after_a_round_is_incomplete(self):
        from src.tasks.GateTask import GateTask

        task = self.task(GateTask)
        task._enabled = True
        task.change_auto = Mock()
        self.set_frame('202')
        steps = self.replay_clicks(task, [('准备', '92')])
        task.wait_until = self.poll_entry
        self.assertFalse(task._ready_loop())
        self.assertEqual(list(steps), [])
        task.change_auto.assert_not_called()

    def test_gate_new_challenge_does_not_skip_on_guild_progress(self):
        from src.tasks.GateTask import GateTask

        task = self.task(GateTask)
        self.set_frame('198')
        task.config.update({'Start From Progress': True, 'Target Round': 1})
        task._back_home_after_task = Mock()
        task._ready_loop = Mock(return_value=True)
        task.click_rect_random = Mock()
        steps = self.replay_clicks(task, [('挑战', '200'), ('确定', '201')])
        self.assertTrue(task.battle())
        self.assertEqual(list(steps), [])
        task._ready_loop.assert_called_once_with(1)

        # 已尝试开战而结果不明时，公共回庭院不能替任务提前退场。
        self.set_frame('198')
        self.replay_clicks(task, [('挑战', '200'), ('确定', '201')])
        task._back_home_after_task.reset_mock()
        task._ready_loop.return_value = False
        self.assertFalse(task.battle())
        task._back_home_after_task.assert_not_called()

    @staticmethod
    def gate_round_panels():
        import cv2
        import numpy as np

        sheet = cv2.imdecode(np.fromfile(Path(__file__).with_name('fixtures') / 'gate_rounds.png',
                                         dtype=np.uint8), cv2.IMREAD_COLOR)
        # 脱敏裁片依次为三张顶栏轮次、退出正文及按钮、结算轮数及邮件提示。
        panels = {name: np.zeros((1080, 1920, 3), np.uint8) for name in ('36', '52', 'exit', 'result')}
        offset = 0
        for name, x, y, w, h in (('36', 806, 15, 136, 59), ('52', 806, 15, 136, 59),
                                 ('exit', 806, 15, 136, 59), ('exit', 634, 394, 647, 148),
                                 ('exit', 1034, 597, 176, 117), ('result', 1066, 377, 663, 118),
                                 ('result', 707, 628, 502, 82)):
            panels[name][y:y+h, x:x+w] = sheet[offset:offset+h, :w]
            offset += h
        return panels

    def test_gate_battle_rounds_exit_and_settle_on_real_text(self):
        import cv2
        from src.tasks.GateTask import GateTask

        panels = self.gate_round_panels()
        for width in (1280, 1600, 1920, 2560):
            with self.subTest(width=width):
                task = self.task(GateTask)
                self.replay_wait_ocr(task)
                task._enabled = True
                task.change_auto = Mock()
                h = width * 9 // 16
                def screen(name):
                    self.executor.method = SimpleNamespace(width=width, height=h)
                    self.executor.frame = cv2.resize(panels[name], (width, h), interpolation=cv2.INTER_CUBIC)

                screen('36')
                def wait(condition, **_):
                    state = condition()
                    if state:
                        return state
                    screen('52')
                    self.assertIsNone(condition())   # 只出现一次第52轮，暂不退出
                    return condition()
                task.wait_until = wait

                def point(rect, **_):
                    if rect == task.BATTLE_EXIT_RECT:
                        screen('exit')
                    else:
                        self.set_frame('198')
                task.click_rect_random = Mock(side_effect=point)
                def confirm(hit, **_):
                    self.assertEqual(hit.name, '确定')
                    screen('result')
                task.click_box = Mock(side_effect=confirm)
                self.assertTrue(task._ready_loop(target=36), task.log_warning.call_args_list)
                task.click_box.assert_called_once()
                self.assertEqual([call.args[0] for call in task.click_rect_random.call_args_list],
                                 [task.BATTLE_EXIT_RECT, (0.30, 0.80, 0.72, 0.98)])

    def test_login_recognizes_courtyard_skins_without_input(self):
        from ok import og
        from src.tasks.RestartGameTask import RestartGameTask

        task = self.task(RestartGameTask)
        task.click = task.click_box = task.click_relative = Mock(side_effect=AssertionError('庭院中不应点击'))
        with patch.object(og, 'my_app', SimpleNamespace(logged_in=False)):
            for page in ('203', '171', '204', '205'):
                with self.subTest(page=page):
                    self.set_frame(page)
                    task.logged_in = False
                    self.assertTrue(task.log_page())
                    self.assertTrue(task.logged_in)
        for page in ('92', '93', '266', '322'):
            with self.subTest(page=page):
                self.set_frame(page)
                self.assertFalse(task.base_scene())

    def test_restart_waits_for_a_recognized_game_scene(self):
        from ok import og
        from src.tasks.RestartGameTask import RestartGameTask

        task = self.task(RestartGameTask)
        task.adb_shell = Mock()
        task.sleep = Mock()
        with patch.dict(self.executor.config, {'adb': {'packages': ['test.game']}}), \
                patch.object(og, 'my_app', SimpleNamespace(logged_in=False)):
            self.set_frame('92')
            self.assertFalse(task.base_scene())
            steps = self.replay_clicks(task, [('进入游戏', '171')])

            def wait_for_scene(condition, time_out, **_):
                self.assertEqual(time_out, 120)
                self.assertFalse(condition())
                return condition()

            task.wait_until = wait_for_scene
            self.assertTrue(task.run())
            self.assertTrue(task.logged_in)
            self.assertEqual(list(steps), [])
            self.assertEqual([call.args[0] for call in task.adb_shell.call_args_list],
                             ['am force-stop test.game',
                              'monkey -p test.game -c android.intent.category.LAUNCHER 1'])

            self.set_frame('93')
            task.click = Mock()  # 公告关闭后仍停在同一张图，不能算登录成功。
            task.wait_until = lambda condition, **_: condition()
            self.assertFalse(task.run())
            self.assertFalse(task.logged_in)
            task.click.assert_called_once()

    def test_login_recovery_only_accepts_gameplay_exits(self):
        from src.tasks.RestartGameTask import RestartGameTask

        task = self.task(RestartGameTask)
        task.click = task.click_relative = Mock(side_effect=AssertionError('确认弹窗仍在'))
        for page, expected in (('266', '取消'), ('05', '取消'), ('178', '取消'), ('60', '确认'), ('276', '确定')):
            with self.subTest(page=page):
                self.set_frame(page)
                task.click_box = Mock()
                self.assertFalse(task.log_page())
                task.click_box.assert_called_once()
                self.assertEqual(task.click_box.call_args.args[0].name, expected)
