"""结契战斗中区分短暂选盘、卡住选盘和正常结算。"""

import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tests._support import requires_ok
from tests._vision_frames import VisionFrameTest, requires_local_frames
from tests.test_team_hub import FakePrimitives


@requires_ok
class PlateWatchTest(unittest.TestCase):
    def setUp(self):
        from src.tasks.BondlingTask import BondlingTask

        self.task = task = BondlingTask(SimpleNamespace(scene=None), None)
        self.ui = ui = FakePrimitives()
        self.probes = []
        task.config = {**task.default_config, 'Continuous Catch': False, 'BattleTime': 30}
        task.box_of_screen, task.B = ui.box_of_screen, ui.B
        task.ocr, task.wait_ocr = ui.ocr, ui.wait_ocr
        task.click_rect_random = ui.click_rect_random
        task.click_box = ui.click_box
        task.sleep = Mock()
        task.log_info = task.log_warning = Mock()
        task._exit_no_plate = Mock(return_value=True)
        task._bump = Mock()
        task._finish_catch_screens = Mock(return_value=True)
        task._wait_stone_screen = Mock(return_value='catch')
        task.snapshot = Mock()

    def replay(self, frames):
        def find_one(name, **_):
            if name == 'Bondling_ManualPlate':
                self.probes.append(now)
                return plate
            return name == event

        def poll(check, **_):
            nonlocal now, plate, event
            for frame in frames:
                now, plate, event = frame
                self.ui.texts = [(0.39, 0.87, label) if label == '放弃结契' else (0.5, 0.5, label)
                                 for label in event.split('|')]
                if check():
                    return True
            self.fail('回放结束前应有结算或缺盘提示')

        now, plate, event = 0, False, ''
        self.ui.on_click = lambda kind, target: self.ui.texts.clear() if kind == 'box' else None
        self.task.find_one = find_one
        self.task.dismiss_reward_scroll = lambda **_: True if event == '获得奖励' else None
        self.task.wait_until = poll

        with patch('src.tasks.BondlingTask.time.monotonic', side_effect=lambda: now):
            return self.task._catch_battle_wait()

    def test_initial_misses_do_not_disarm_and_four_full_seconds_are_required(self):
        self.assertFalse(self.replay([(0, False, ''), (1, False, ''), (2, True, ''),
                                      (5.999, True, ''), (6, True, '')]))
        self.assertEqual(self.probes, [0, 1, 2, 5.999, 6])
        self.task._exit_no_plate.assert_called_once_with()

    def test_single_miss_restarts_the_four_second_interval(self):
        self.assertFalse(self.replay([(0, True, ''), (3, False, ''), (4, True, ''),
                                      (7.999, True, ''), (8, True, '')]))
        self.assertEqual(self.probes, [0, 3, 4, 7.999, 8])
        self.task._exit_no_plate.assert_called_once_with()

    def test_two_misses_disable_only_this_battles_template_probes(self):
        self.assertTrue(self.replay([(0, True, ''), (1, False, ''), (2, False, ''),
                                     (3, True, ''), (7, True, ''), (8, False, '捕获成功')]))
        self.assertEqual(self.probes, [0, 1, 2])
        self.task._exit_no_plate.assert_not_called()
        self.assertFalse(self.replay([(10, True, ''), (14, True, '')]))
        self.assertEqual(self.probes, [0, 1, 2, 10, 14])
        self.task._exit_no_plate.assert_called_once_with()

    def test_explicit_shortage_still_exits_after_template_probes_stop(self):
        self.assertFalse(self.replay([(0, True, ''), (0.2, False, ''), (0.4, False, ''),
                                      (0.6, False, '百物式盘不足')]))
        self.assertEqual(self.probes, [0, 0.2, 0.4])
        self.task._exit_no_plate.assert_called_once_with()

    def test_result_and_reward_take_priority_over_the_plate(self):
        for result, win in (('捕获成功', True), ('联结成功|升至10级解锁|升至20级解锁', True),
                            ('升至10级解锁|升至20级解锁', True), ('放弃结契', False), ('Battle_Success', True),
                            ('Battle_Failure', False), ('获得奖励', 'settled')):
            with self.subTest(result=result):
                self.probes.clear()
                self.assertEqual(self.replay([(0, True, ''), (4, True, result)]), win)
                self.assertEqual(self.probes, [0])
                self.task._exit_no_plate.assert_not_called()
        self.probes.clear()
        self.assertFalse(self.replay([(0, True, ''), (4, True, '捕获失败'), (5, True, '放弃结契')]))
        self.assertEqual(self.probes, [0])
        self.task._exit_no_plate.assert_not_called()

    def test_retry_breaks_the_plate_timer(self):
        self.task.config['Continuous Catch'] = True
        self.assertTrue(self.replay([(0, True, ''), (4, True, '连续结契中：1/5次|再次结契'), (5, True, ''),
                                     (6, False, '捕获成功')]))
        self.assertEqual(self.probes, [0, 5])
        self.assertIn(('rel', (0.615, 0.87)), self.ui.clicks)
        self.task._exit_no_plate.assert_not_called()

    def test_retry_rearms_after_two_misses_and_waits_for_the_buttons(self):
        self.task.config['Continuous Catch'] = True
        self.assertFalse(self.replay([(0, True, ''), (1, False, ''), (2, False, ''),
                                      (3, True, '结契失败'), (4, True, '连续结契中：1/10次|再次结契'),
                                      (5, True, ''), (9, True, '')]))
        self.assertEqual(self.probes, [0, 1, 2, 5, 9])
        self.task._exit_no_plate.assert_called_once_with()

    def test_high_plate_ignores_saved_retry_for_lower_plates(self):
        self.task.config.update({"Bondling Mode": "高级盘子", "Continuous Catch": True})
        self.assertFalse(self.replay([(0, False, "结契失败|放弃结契|再次结契")]))
        self.assertEqual(self.ui.clicks, [("box", "放弃结契")])

    def test_retry_deduplicates_progress_and_stops_at_the_dialog_limit(self):
        self.task.config['Continuous Catch'] = True
        button = '|放弃结契|再次结契'
        self.assertFalse(self.replay([(0, False, '结契失败' + button),
                                      (1, False, '连续结契中：3/5次' + button),
                                      (2, False, '连续结契中：3/5次' + button),
                                      (3, False, '连续结契中：4/5次' + button),
                                      (4, False, '连续结契中：5/5次' + button)]))
        self.assertEqual(self.ui.clicks, [('rel', (0.615, 0.87)), ('rel', (0.615, 0.87)),
                                          ('box', '放弃结契')])

    def test_result_cannot_be_counted_until_rewards_close(self):
        self.task._finish_catch_screens.return_value = False
        self.assertIsNone(self.replay([(0, False, '捕获成功')]))
        self.task._bump.assert_not_called()
        self.assertIsNone(self.replay([(1, False, '放弃结契')]))
        self.task._bump.assert_not_called()

    def test_failure_overlay_can_remain_above_catch_page(self):
        self.ui.texts = [(0.5, 0.6, '再次结契'), (0.9, 0.85, '挑战')]
        self.task.find_one = self.ui.find_one
        self.task.executor.frame = object()
        self.task._stone_screen = Mock(return_value='catch')
        self.assertIsNone(self.task._catch_settlement_page())

    def test_reward_bowl_waits_for_animation_then_clicks_only_while_visible(self):
        task = self.task
        task.find_one = Mock(return_value=None)
        for visible, readings, expected_steps, closed in (
                (False, [], ['wait'], True),
                (True, [False], ['wait', 0.35, 'read'], True),
                (True, [True, False], ['wait', 0.35, 'read', 'tap', 'read'], True),
                (True, [True, True, False], ['wait', 0.35, 'read', 'tap', 'read', 'tap', 'read'], True),
                (True, [True] * 4, ['wait', 0.35, 'read', 'tap', 'read', 'tap', 'read', 'tap', 'read'], False)):
            with self.subTest(visible=visible, readings=readings):
                steps, frames = [], iter(readings)
                task.wait_ocr = lambda **_: steps.append('wait') or visible
                task.sleep = steps.append
                task.click_rect_random = lambda *_, **__: steps.append('tap')
                task.log_info = Mock()

                def read(match, **_):
                    if match == task.CONTINUE_TIP_RE:
                        steps.append('read')
                        return next(frames)
                    return []

                task.ocr = read
                self.assertEqual(task._dismiss_continue_screens(probe_time_out=2.5, what="奖励碗",
                                                              first_click_delay=0.35), closed)
                self.assertEqual(steps, expected_steps)
                taps = steps.count('tap')
                expected_logs = (['点击关闭奖励碗'] if taps else []) + [
                    f'奖励碗仍在，第 {i} 次补点' for i in range(1, taps)]
                self.assertEqual([args[0][0] for args in task.log_info.call_args_list], expected_logs)

    def test_other_continue_screens_click_on_first_detection_without_delay(self):
        task = self.task
        task.ocr = Mock(side_effect=[True, False])
        task.sleep = Mock()
        task.click_rect_random = Mock()
        self.assertTrue(task._dismiss_continue_screens(max_rounds=1))
        task.sleep.assert_not_called()
        task.click_rect_random.assert_called_once_with(task.CONTINUE_TAP_RECT, after_sleep=0.5)

    def test_spell_link_requires_selection_on_the_target_and_panel_close(self):
        """游戏规则：点未选中的头像=选中并自动关面板回结契页；点已选中的=面板保持打开并显示
        「再次点击/取消选择」。因此点完不能在原地找标记：面板已关要重开复核「已选」，
        面板没关说明点的本就是已选头像，确认标记后收起；复核不到=真失败，终止任务。"""
        task = self.task
        task.config['Spell Link'] = '藤原道长'
        task.wait_click_ocr = Mock(return_value=True)
        task.wait_click_feature = Mock(side_effect=lambda *_, **__: self.ui.texts.clear() or True)
        task._ensure_catch_ui = Mock(return_value=True)
        task.executor.frame = None
        task._stone_screen = Mock(return_value='catch')
        task.snapshot = Mock()
        target = task.SPELL_LINK_POS['藤原道长']
        state = {'panel': False, 'selected': False, 'miss': False}
        clicks = []

        def tap(x, y, **_):
            clicks.append((x, y))
            if (x, y) == (0.928, 0.638):                  # 点入口图标：开面板
                state['panel'] = True
                self.ui.texts = [(0.5, 0.2, '选择一位阴阳师'), (0.93, 0.70, '术印联结')]
                if state['selected']:
                    self.ui.texts.append((0.87, 0.35, '已选'))
            elif (x, y) == target and not state['miss']:
                if not state['selected']:
                    state['selected'] = True
                    state['panel'] = False                # 选中生效，面板自动关闭回结契页
                    self.ui.texts = [(0.93, 0.70, '术印联结')]
                else:
                    self.ui.texts.append((0.87, 0.35, '再次点击'))   # 点已选的：面板保持打开

        task.click_relative = tap
        task.find_one = lambda *_, **__: None             # 关闭叉不可见才允许点入口
        self.ui.texts = [(0.93, 0.70, '术印联结')]         # 初始：结契页，面板未开

        # 未选中：点目标 → 面板自动关 → 重开复核到「已选」 → 收起 → 成功
        self.assertTrue(task._apply_spell_link())
        self.assertEqual(clicks, [(0.928, 0.638), target, (0.928, 0.638)])
        task.log_info.assert_called_with("术印联结已选中「藤原道长」")

        # 已选中（标记可见）：不重复点击，直接收起 → 成功
        clicks.clear()
        task._spell_link_applied = False
        state['panel'] = True
        self.ui.texts = [(0.5, 0.2, '选择一位阴阳师'), (0.87, 0.35, '再次点击'), (0.93, 0.70, '术印联结')]
        self.assertTrue(task._apply_spell_link())
        self.assertEqual(clicks, [])

        # 标记被面板动画吃掉的竞态：点已选头像 → 面板保持打开并出现标记 → 不重开不重点
        clicks.clear()
        task._spell_link_applied = False
        state['panel'] = True
        state['selected'] = True
        self.ui.texts = [(0.5, 0.2, '选择一位阴阳师'), (0.93, 0.70, '术印联结')]
        self.assertTrue(task._apply_spell_link())
        self.assertEqual(clicks, [target])

        # 真失败：点完面板仍开且标记始终不出现（点位落空）→ 留证返回 False（任务终止）
        clicks.clear()
        task._spell_link_applied = False
        state['selected'] = False
        state['panel'] = True
        state['miss'] = True
        self.ui.texts = [(0.5, 0.2, '选择一位阴阳师'), (0.93, 0.70, '术印联结')]
        self.assertFalse(task._apply_spell_link())
        self.assertEqual(clicks, [target])
        task.snapshot.assert_called_with("契灵-术印联结未选中藤原道长")

    def test_shortage_exit_requires_confirmation_to_finish_the_task(self):
        task = self.task
        del task._exit_no_plate  # 使用真实的退出及确认流程
        task.config.update({'Bondling Mode': '低级盘子', 'AttackNumber': 1})
        task._daily_capped = task._time_up = task._cap_hit = Mock(return_value=False)
        task.Bondling_page = task._goto_area = task._ensure_search_ui = Mock(return_value=True)
        task._apply_catch_settings = task._apply_spell_link = task._target_matches = Mock(return_value=True)
        task.in_home_and_back = task.Lock_team = task.change_auto = Mock()
        task._wait_battle_entry = Mock(return_value='battle')
        task._preset_swap_team = Mock(return_value=None)
        task._click_ball_slot = Mock(return_value='catch')
        task._plate_left = Mock(return_value=2)
        task.executor.frame = object()
        task.executor.next_frame = lambda: task.executor.frame
        task.wait_until = self.ui.wait_until
        task.click_box = self.ui.click_box
        task.wait_click_ocr, task.find_one = self.ui.wait_click_ocr, self.ui.find_one
        task.Back_Home, task.snapshot = Mock(), Mock()

        def click_and_dismiss(box=None, **kwargs):
            self.ui.click_box(box, **kwargs)
            # 点中确认钮后弹窗消失（真实行为）：退出确认的消失类信号依赖此建模
            if getattr(box, 'name', '') == '确认':
                self.ui.texts = [t for t in self.ui.texts if t[2] != '确认']

        task.click_box = click_and_dismiss
        self.ui.texts = [(0.9, 0.85, '挑战'), (0.42, 0.32, '百物式盘不足'), (0.58, 0.6, '确认')]
        self.assertFalse(task._run_impl())
        self.assertFalse(task._plate_exhausted)
        self.assertEqual(task.count, 1)
        task.snapshot.assert_called_once_with('契灵-未确认退出结契')
        task._bump.assert_not_called()
        task._finish_catch_screens.assert_not_called()
        task.Back_Home.assert_not_called()

        self.assertNotIn(('box', '确认'), self.ui.clicks)
        self.ui.texts.append((0.48, 0.45, '确定退出战斗吗？'))
        self.assertTrue(task._run_impl())
        self.assertTrue(task._plate_exhausted)
        self.assertEqual(task.count, 2)
        task.Back_Home.assert_called_once_with()

    def test_timeout_does_not_retry_when_exit_cannot_be_confirmed(self):
        self.task.wait_until = Mock(return_value=False)
        self.task._stone_screen = Mock(return_value=None)
        self.task.battle_controls_visible = Mock(return_value=True)
        self.task._exit_no_plate.return_value = False
        self.assertIsNone(self.task._catch_battle_wait())
        self.task._exit_no_plate.assert_called_once_with(exhausted=False)
        self.task._bump.assert_called_once_with('timeout_fight')
        self.task._finish_catch_screens.assert_not_called()

    def test_timeout_on_a_menu_preserves_that_page(self):
        self.task.wait_until = Mock(return_value=False)
        self.task._stone_screen = Mock(return_value='settings')
        self.assertIsNone(self.task._catch_battle_wait())
        self.task._exit_no_plate.assert_not_called()

    def test_plate_exit_uses_abandon_button_before_blank_settlement_taps(self):
        task = self.task
        del task._exit_no_plate
        task._exit_via_topleft_confirm = Mock(return_value=True)
        task._finish_catch_screens = Mock(return_value=True)
        self.ui.texts = [(0.39, 0.87, '放弃结契')]
        for closed in (False, True):
            with self.subTest(closed=closed):
                task._leave_failed_catch = Mock(return_value=closed)
                self.assertEqual(task._exit_no_plate(), closed)
                task._leave_failed_catch.assert_called_once_with()
                self.assertEqual(task._finish_catch_screens.called, closed)
                self.assertEqual(self.ui.clicks, [])


@requires_ok
class PlateTemplateTest(unittest.TestCase):
    def test_historical_template_at_supported_resolutions(self):
        import cv2
        from ok.feature.FeatureSet import FeatureSet
        from src.tasks.BondlingTask import BondlingTask
        from tools.ocr_audit import _load_image

        assets = Path(__file__).resolve().parents[1] / 'assets'
        source = _load_image(assets / 'images/manual_Bondling_ManualPlate.png')
        features = FeatureSet(False, str(assets / 'coco_annotations.json'), 0.002, 0.002,
                              template_folder=str(assets / 'templates'))
        executor = SimpleNamespace(scene=None, debug=False, feature_set=features,
                                   device_manager=SimpleNamespace(supported_ratio=None))
        task = BondlingTask(executor, None)
        task._coop_gate = lambda: None
        for size in ((1280, 720), (1600, 900), (1920, 1080), (2560, 1440)):
            with self.subTest(size=size):
                executor.frame = cv2.resize(source, size, interpolation=cv2.INTER_CUBIC)
                executor.method = SimpleNamespace(width=size[0], height=size[1])
                box = task.box_of_screen(*task.MANUAL_PLATE_BOX)
                self.assertTrue(task.find_one('Bondling_ManualPlate', threshold=0.82, box=box))


class BondlingPlateFrameTest(VisionFrameTest):
    @requires_local_frames('323', '324')
    def test_skill_showcase_retries_then_closes_the_reward_bowl(self):
        from src.tasks.BondlingTask import BondlingTask

        for landing in ('44', '301', None):
            with self.subTest(landing=landing):
                task = self.task(BondlingTask)
                task.wait_until = lambda check, **_: check()
                task.sleep = Mock()
                task.snapshot = Mock()
                task._bump = Mock()
                taps = []
                self.set_frame('323')

                def click(rect, **_):
                    if rect == task.CONTINUE_TAP_RECT:
                        self.assertEqual(taps, ['showcase'] * 3)
                        taps.append('bowl')
                        self.set_frame(landing)
                    else:
                        self.assertEqual(rect, (0.05, 0.15, 0.15, 0.28))
                        taps.append('showcase')
                        if landing and len(taps) == 3:
                            self.set_frame('324')

                task.click_rect_random = click
                self.assertIs(task._catch_battle_wait(), True if landing else None)
                self.assertEqual(taps, ['showcase'] * 3 + (['bowl'] if landing else []))
                if landing:
                    task._bump.assert_called_once_with('win')
                else:
                    task._bump.assert_not_called()

    @requires_local_frames('320')
    def test_failure_page_retries_a_missed_abandon_and_checks_the_landing(self):
        from src.tasks.BondlingTask import BondlingTask

        for closes in (True, False):
            with self.subTest(closes=closes):
                task = self.task(BondlingTask)
                task.config.update({'Bondling Mode': '低级盘子', 'Continuous Catch': False})
                self.set_frame('320')
                hits = []
                def click(button, **_):
                    hits.append(button.name)
                    self.assertTrue(650 <= button.x <= 680 and 900 <= button.y <= 930)
                    if closes and len(hits) == 2:
                        self.set_frame('44')
                now = 0
                def sleep(seconds):
                    nonlocal now
                    now += seconds
                task.click_box = click
                task.sleep = sleep
                task.wait_until = lambda check, **_: check()
                self.replay_wait_ocr(task)
                task._bump = Mock()
                with patch('src.tasks.BaseBattleTask.time.time', side_effect=lambda: now):
                    self.assertIs(task._catch_battle_wait(), False if closes else None)
                self.assertEqual(hits, ['放弃结契', '放弃结契'])
                self.assertEqual(task._bump.call_count, int(closes))

    def test_settings_cannot_be_counted_as_wins_or_exits(self):
        from src.tasks.BondlingTask import BondlingTask

        task = self.task(BondlingTask)
        task.wait_until = lambda check, **_: check()
        task._bump, task.snapshot, task.click_rect_random = Mock(), Mock(), Mock()
        for frame in ('144a', '144b', '144c', '145'):
            with self.subTest(frame=frame):
                self.set_frame(frame)
                self.assertIsNone(task._catch_battle_wait())
                task.click_rect_random.assert_not_called()
                task._bump.assert_not_called()

    def test_settings_require_target_controls_and_the_foreground_catch_page(self):
        from src.tasks.BondlingTask import BondlingTask

        task = self.task(BondlingTask)
        self.replay_wait_ocr(task)
        task.wait_until = lambda check, **_: check()
        task.snapshot = Mock()
        def click_icon(x, y, **_):
            if (x, y) == (0.075, 0.602):
                self.set_frame('144a')
        task.click_relative = click_icon
        task._ensure_catch_ui = lambda: task._stone_screen() == 'catch'

        def settings_click(match, box, **_):
            if not task.ocr(match=match, box=box):
                return False
            if saves_close:
                self.set_frame('44')
            return True

        task.wait_click_ocr = settings_click
        task.config.update({'Bondling Mode': '低级盘子', 'Minimal Mode': True,
                            'Continuous Catch': False, 'Priority Bond': False})
        for wants_bond, saves_close, expected in ((True, True, False), (False, False, False), (False, True, True)):
            with self.subTest(wants_bond=wants_bond, saves_close=saves_close):
                self.set_frame('44')
                task.config['Priority Bond'] = wants_bond
                task._catch_settings_applied = False
                self.assertEqual(task._apply_catch_settings(), expected)
                self.assertEqual(task._catch_settings_applied, expected)

    def test_spell_link_opens_by_icon_and_only_retries_on_catch_detail(self):
        from src.tasks.BondlingTask import BondlingTask
        from tests.test_abyss_shadows import _window_clock

        task = self.task(BondlingTask)
        task.snapshot = Mock()
        for first_result, expected_taps in (('44', 2), ('144a', 1), ('44b', 1)):
            with self.subTest(first_result=first_result):
                self.set_frame('44')
                clicks = []
                def tap(x, y, **_):
                    clicks.append((x, y))
                    self.set_frame(first_result)
                task.click_relative = tap
                task.sleep = Mock()
                with _window_clock(task):
                    self.assertFalse(task._open_catch_panel('术印联结', task.SPELL_LINK_BTN_BOX,
                                                           (0.928, 0.638), task.SPELL_PANEL_RE, task.SPELL_PANEL_BOX))
                self.assertEqual(clicks, [(0.928, 0.638)] * expected_taps)

    def test_settings_and_summon_screens_are_not_manual_plate_prompts(self):
        from src.tasks.BondlingTask import BondlingTask

        task = self.task(BondlingTask)
        for frame in ('44', '102', '103', '144a', '144b', '144c', '145', *map(str, range(300, 313))):
            self.assert_template(task, frame, 'Bondling_ManualPlate', task.MANUAL_PLATE_BOX,
                                 expected=False, threshold=0.82)
        self.assert_ocr(task, '145', '式盘不足', task.CAP_RESULT_BOX)
