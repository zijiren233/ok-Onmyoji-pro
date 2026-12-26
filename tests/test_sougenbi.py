"""业原火（御魂页单人副本）：进页、选阵、入场券与收尾口径。

实帧回放（素材 补4：痴之阵选中，顶栏贪/嗔/痴之卷 1/1/0；341：同页点「挑战」后的之卷不足提示；
29/342：探索底栏「御魂」的落点，四张塔卡的总览页）：
- 总览页读不到右侧标题也读不到左列页签，先点「业原火」塔卡；落点已是别的塔页时点页签；
- 右侧标题区分业原火与同页的八岐大蛇/日轮之陨；
- 「挑战」钮位置与八岐大蛇不同，八岐大蛇的框读不出；
- 之阵选中态（行内红底）与顶栏之卷余量按所选之阵读取，压着提示行也照读；
- 之卷不足提示按游戏原文识别，同框在无提示的页面上读不出别的提示。

桩单测：之卷用完按完成收尾（余量预检与提示否决两路，不计入场次）、读不到余量不拦截、
结算后离开页面时重新进入、纯单人的配置面与任务入口。
"""
import re
import unittest
from unittest.mock import Mock

from tests._support import OK_AVAILABLE
from tests._vision_frames import ASSETS, VisionFrameTest, requires_local_frames

if OK_AVAILABLE:
    from src.tasks.SougenbiTask import SougenbiTask
    from src.tasks.mixins.soul_page_solo import SoulPageSoloMixin


@requires_local_frames('补4', '157', '补5', '49', '29', '29b', '29c', '341', '342')
class SougenbiFrameTest(VisionFrameTest):
    def _task(self, layer='痴之阵'):
        task = self.task(SougenbiTask)
        task.config[SougenbiTask.ZONE_KEY] = layer
        return task

    def _load(self, number):
        from tools.ocr_audit import _load_image
        from tools.tpl_match import find_asset

        return _load_image(find_asset(ASSETS, number))

    def _use_image(self, image):
        from types import SimpleNamespace

        self.executor.frame = image
        self.executor.method = SimpleNamespace(width=image.shape[1], height=image.shape[0])
        self.executor.next_frame = lambda: self.executor.frame

    def _greed_selected(self):
        """把痴之阵行的红底选中态挪到贪之阵行，合成「贪之阵已选中」帧。"""
        orig = self._load('补4')
        frame = orig.copy()
        frame[145:235, 100:400] = orig[455:545, 100:400]   # 贪行 ← 痴行的红底
        frame[455:545, 100:400] = orig[300:390, 100:400]   # 痴行 ← 嗔行的未选中底
        return frame

    def test_ticket_count_follows_the_selected_layer(self):
        for number in ('补4', '341'):       # 341 压着提示行，顶栏读数不受影响
            for layer, left in (('痴之阵', 0), ('贪之阵', 1), ('嗔之阵', 1)):
                with self.subTest(frame=number, layer=layer):
                    self.set_frame(number)
                    self.assertEqual(self._task(layer)._sougenbi_tickets(), left)

    def test_no_ticket_prompt_is_read_as_written(self):
        task = self._task()
        self.set_frame('341')
        height = self.executor.frame.shape[0]
        hit = task.ocr(match=task.NO_TICKET_TOAST_RE, box=task.box_of_screen(*task.NO_TICKET_TOAST_BOX))[0]
        self.assertTrue(hit.name.startswith('需要痴念之卷才能进行挑战'))
        # 槽位：文字行居中 y≈0.33，与「才可以再次进入」同槽位
        self.assertAlmostEqual((hit.y + hit.height / 2) / height, 0.332, delta=0.005)
        reason = task._solo_entry_veto()
        self.assertIn('痴念之卷不足', reason)
        self.assertEqual(task._solo_wait_target(entering=True), ('aborted', reason))
        self.assertIsNone(task._solo_wait_target(entering=False))     # 结算段不查提示
        for number in ('补4', '157', '补5', '29b', '29c'):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertIsNone(task._solo_entry_veto())

    def test_selection_page_is_not_mistaken_for_a_battle(self):
        # 抹掉提示行后只剩选层页（页内也有「自动」钮）：提示漏读时也不该当成已开战
        page = self._load('341')
        page[322:396, :] = 0
        task = self._task()
        for number, image in (('补4', self._load('补4')), ('341', page)):
            with self.subTest(frame=number):
                self._use_image(image)
                self.assertIsNone(task._solo_entry_veto())
                self.assertIsNone(task._solo_wait_target(entering=True))

    def test_only_the_highlighted_layer_reads_as_selected(self):
        self.set_frame('补4')
        for layer, selected in (('痴之阵', True), ('贪之阵', False), ('嗔之阵', False)):
            with self.subTest(layer=layer):
                task = self._task(layer)
                self.assertEqual(task._layer_selected(), selected)
                self.assertEqual(task._sougenbi_ready(), selected)
        self._use_image(self._greed_selected())
        for layer, selected in (('痴之阵', False), ('贪之阵', True), ('嗔之阵', False)):
            with self.subTest(layer=layer, frame='贪之阵选中'):
                task = self._task(layer)
                self.assertEqual(task._layer_selected(), selected)
                self.assertEqual(task._sougenbi_ready(), selected)

    def test_title_and_tab_separate_sougenbi_from_other_soul_pages(self):
        task = self._task()
        # 左列竖排页签只在进行中的塔页里：29/342 是四张塔卡的总览页，49 是探索大地图
        tab_frames = ('29b', '29c', '157', '补4', '补5')
        for number, on_page in (('补4', True), ('29', False), ('342', False), ('29b', False), ('29c', False),
                                ('157', False), ('补5', False), ('49', False)):
            with self.subTest(frame=number):
                self.set_frame(number)
                title = task.ocr(match=re.compile('业原火'), box=task.box_of_screen(*task.TITLE_BOX))
                self.assertEqual(bool(title), on_page)
                tab = task.ocr(match=re.compile('业原火'), box=task.box_of_screen(*task.TAB_BOX))
                self.assertEqual(bool(tab), number in tab_frames)
                self.assertEqual(bool(task._sougenbi_ready()), on_page)

    def test_overview_page_has_the_home_button(self):
        # 进页失败时人停在总览页：收尾回主页靠左上「回庭院」钮
        task = self._task()
        for number in ('29', '342'):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertTrue(task.find_one('Home_Button', threshold=0.8, box=task.B('Home_Button')))

    def test_challenge_button_needs_its_own_box(self):
        task = self._task()
        self.assert_ocr(task, '补4', '^挑战$', SougenbiTask.SOLO_CHALLENGE_BOX)
        # 八岐大蛇的框 x0 0.87 只罩到「战」字右缘：同一帧读不出
        self.assert_ocr(task, '补4', '^挑战$', SoulPageSoloMixin.SOLO_CHALLENGE_BOX, expected=False)

    def test_page_entry_from_exploration(self):
        from tests.test_abyss_shadows import _window_clock

        task = self._task()
        self.replay_wait_ocr(task)
        task.wait_until = lambda condition, **_: condition()
        task.open_buff = task.into_explore = task.info_set = Mock()
        task.sleep = Mock()
        self.set_frame('49')

        def enter(name, box, threshold, **_):
            hit = task.find_one(name, box=box, threshold=threshold)
            if hit:
                self.set_frame('29')        # 点底栏「御魂」落在四张塔卡的总览页
            return hit

        task.wait_click_feature = enter
        task.click_box = Mock()
        task.click_rect_random = Mock(side_effect=lambda rect, **_: self.set_frame('补4'))
        with _window_clock(task):
            self.assertTrue(task.dungeon_page())
        # 总览页点「业原火」塔卡进页；痴之阵本就选中，不再点行位
        task.click_rect_random.assert_called_once_with(SougenbiTask.CARD_RECT, after_sleep=1)
        task.click_box.assert_not_called()

    def test_landing_on_a_sibling_dungeon_page_switches_by_tab(self):
        from tests.test_abyss_shadows import _window_clock

        task = self._task()
        task.wait_until = lambda condition, **_: condition()
        task.sleep = Mock()
        task._enter_soul_page = lambda: True
        task.click_box = Mock(side_effect=lambda *_, **__: self.set_frame('补4'))
        task.click_rect_random = Mock()
        self.set_frame('157')               # 已在八岐大蛇页：点左列「业原火」页签
        with _window_clock(task):
            self.assertTrue(task.Sougenbi_page())
        self.assertEqual(task.click_box.call_args.args[0].name, '业原火')
        task.click_rect_random.assert_not_called()

    def test_layer_click_is_confirmed_by_its_highlight(self):
        from tests.test_abyss_shadows import _window_clock

        task = self._task('贪之阵')
        task._enter_soul_page = lambda: True
        task.sleep = Mock()
        task.click_box = Mock()
        task.click_rect_random = Mock(side_effect=lambda *_, **__: self._use_image(self._greed_selected()))
        self.set_frame('补4')
        with _window_clock(task):
            self.assertTrue(task.Sougenbi_page())
        task.click_rect_random.assert_called_once()
        self.assertEqual(task.click_rect_random.call_args.args[0], SougenbiTask.LAYER_RECTS['贪之阵'])
        task.click_box.assert_not_called()      # 已在业原火页签，不重复点

    def test_layer_that_never_highlights_fails_with_evidence(self):
        from tests.test_abyss_shadows import _window_clock

        task = self._task('贪之阵')
        task._enter_soul_page = lambda: True
        task.sleep = Mock()
        task.click_rect_random = Mock()
        self.set_frame('补4')
        with _window_clock(task):
            self.assertFalse(task.Sougenbi_page())
        self.assertEqual(task.click_rect_random.call_count, 2)   # 首点 + 补点
        self.assertEqual(task.log_warning.call_args.args[0], '选不中贪之阵')
        self.assertTrue(task.log_warning.call_args.kwargs['screenshot'])


if OK_AVAILABLE:
    from tests.test_team_entry_q1 import _make_task


@unittest.skipUnless(OK_AVAILABLE, '需要 ok-script 框架')
class SougenbiSoloTest(unittest.TestCase):
    """之卷余量与进战否决：两路都按完成收尾，不计入场次。"""

    def _task(self, **config):
        from src.tasks.SougenbiTask import SougenbiTask

        task = _make_task(SougenbiTask, **config)
        task._stamina_recent = task._time_up = lambda: False
        task.log_info = Mock()
        task._alone_exit = Mock(return_value=True)
        task.ensure_lineup_locked = Mock()
        task._wait_battle_result = Mock(return_value=True)
        task.prepare_battle = lambda **kw: kw['observe']()
        task.fought = task.trigger_count      # 框架的触发计数初值非 0：按增量断言
        task._home_visible = lambda: True     # 收尾时在主页：不触发补回主页
        task._back_home_after_task = Mock()
        return task

    def test_no_tickets_finishes_without_touching_the_page(self):
        task = self._task(AttackNumber=5)
        task._sougenbi_tickets = lambda: 0
        task.ensure_lineup_locked = Mock(side_effect=AssertionError('之卷用完不应再锁阵'))
        task.ocr_and_click = Mock(side_effect=AssertionError('之卷用完不应点挑战'))
        self.assertTrue(task.Alone_battle())
        task._alone_exit.assert_called_once_with()
        self.assertEqual((task.count, task.trigger_count - task.fought), (1, 0))

    def test_unreadable_ticket_count_does_not_block(self):
        task = self._task()
        task._sougenbi_tickets = lambda: None
        task._solo_result = lambda: 'settled'
        task.add_text(0.855, 0.86, '挑战')
        self.assertTrue(task.Alone_battle())
        task.ensure_lineup_locked.assert_called_once_with(SougenbiTask.SOLO_LOCK_BOX, scope='solo')
        self.assertIn(('ocr', '挑战'), task.clicks)
        self.assertEqual((task.count, task.trigger_count - task.fought), (2, 1))

    def test_no_ticket_prompt_aborts_the_round_as_completed(self):
        task = self._task()
        task._sougenbi_tickets = lambda: None          # 余量读不到：靠点挑战后的提示兜底
        task._solo_result = lambda: None
        task.add_text(0.855, 0.86, '挑战')
        task.add_text(0.5, 0.33, '需要痴念之卷才能进行挑战')
        self.assertTrue(task.Alone_battle())
        task._wait_battle_result.assert_not_called()
        self.assertEqual((task.count, task.trigger_count - task.fought), (1, 0))
        self.assertFalse(any('次战斗结束' in str(call) for call in task.log_info.call_args_list))
        self.assertIn(('ocr', '挑战'), task.clicks)

    def test_settlement_wait_does_not_poll_the_no_ticket_prompt(self):
        task = self._task()
        task.add_text(0.5, 0.33, '需要痴念之卷才能进行挑战')
        task._solo_entry_veto = Mock(side_effect=AssertionError('结算段不应逐拍查提示'))
        task._solo_result = lambda: 'settled'
        self.assertEqual(task._solo_wait_target(entering=False), 'settled')

    def test_ticket_count_requires_pure_digits(self):
        task = self._task()
        for names, expected in ((('1',), 1), (('1', '2'), 12), (('0',), 0),
                                (('/1',), None), (('真', '1'), None), ((), None)):
            with self.subTest(names=names):
                task.texts = [(0.75 + 0.01 * i, 0.05, name) for i, name in enumerate(names)]
                self.assertEqual(task._sougenbi_tickets(), expected)

    def test_each_fight_counts_and_locks_lineup(self):
        task = self._task(AttackNumber=2)
        task._solo_result = lambda: 'settled'
        task.add_text(0.855, 0.86, '挑战')
        task._sougenbi_tickets = lambda: 1
        task._sougenbi_ready = lambda: True
        self.assertTrue(task.Alone_battle())
        self.assertEqual((task.count, task.trigger_count - task.fought), (3, 2))
        self.assertEqual(task.ensure_lineup_locked.call_count, 2)

    def test_round_reenters_the_page_when_settlement_left_it(self):
        task = self._task()
        task.count = 2
        task._solo_result = lambda: 'settled'
        task.add_text(0.855, 0.86, '挑战')
        task._sougenbi_tickets = lambda: 1
        task.dungeon_page = Mock(return_value=True)
        task._sougenbi_ready = lambda: False
        self.assertTrue(task._alone_round())
        task.dungeon_page.assert_called_once_with()

        task = self._task()
        task.count = 2
        task._solo_result = lambda: 'settled'
        task.add_text(0.855, 0.86, '挑战')
        task.dungeon_page = Mock()
        task._sougenbi_ready = lambda: True
        task._sougenbi_tickets = lambda: 1
        self.assertTrue(task._alone_round())
        task.dungeon_page.assert_not_called()          # 续圈仍在页上：不重进

    def test_first_round_does_not_recheck_the_page(self):
        task = self._task()
        task.count = 1
        task._solo_result = lambda: 'settled'
        task.add_text(0.855, 0.86, '挑战')
        task.dungeon_page = Mock()
        task._sougenbi_ready = Mock(side_effect=AssertionError('首圈页面由 dungeon_page 刚进入'))
        task._sougenbi_tickets = lambda: 1
        self.assertTrue(task._alone_round())

    def test_config_is_solo_only(self):
        task = self._task()
        self.assertEqual(task.name, '战斗-业原火')
        for key in ('UserStatus', 'Friend 1', 'Friend 1 Tab', 'Friend 2', 'Friend 2 Tab', 'FindMode'):
            self.assertNotIn(key, task.default_config)
            self.assertNotIn(key, task.config_type)
        self.assertEqual(task.config_type[SougenbiTask.ZONE_KEY]['options'], list(SougenbiTask.LAYERS))
        self.assertEqual(task.default_config[SougenbiTask.ZONE_KEY], '痴之阵')
        self.assertEqual(tuple(task.LAYER_RECTS), SougenbiTask.LAYERS)
        self.assertEqual(tuple(task.TICKET_BOXES), SougenbiTask.LAYERS)

    def test_run_takes_the_solo_path(self):
        task = self._task()
        task.in_home_and_back = Mock()
        task.dungeon_page = Mock(return_value=True)
        task.Alone_battle = Mock(return_value=True)
        task._apply_preset_souls = Mock(side_effect=AssertionError('纯单人副本不走式神录套御魂'))
        self.assertTrue(task._run_impl())
        task.dungeon_page.assert_called_once_with()
        task.Alone_battle.assert_called_once_with()
        task._back_home_after_task.assert_not_called()

    def test_failed_page_entry_returns_home(self):
        # 进页失败时人停在御魂页：收尾补回主页（实测漏过：任务结束后停在塔卡总览页）
        task = self._task()
        task.in_home_and_back = Mock()
        task.dungeon_page = Mock(return_value=False)
        task._home_visible = lambda: False
        self.assertFalse(task._run_impl())
        task._back_home_after_task.assert_called_once_with()

    def test_stopping_leaves_the_return_to_the_queued_navigation(self):
        from ok import TaskDisabledException

        task = self._task()
        task.in_home_and_back = Mock()
        task.dungeon_page = Mock(side_effect=TaskDisabledException())
        task._home_visible = Mock(side_effect=AssertionError('手动停止不走收尾补回主页'))
        with self.assertRaises(TaskDisabledException):
            task._run_impl()
        task._back_home_after_task.assert_not_called()

    def test_run_applies_the_page_preset_before_fighting(self):
        task = self._task(**{'Preset Enable': True, 'Team Name': '业原火'})
        task.in_home_and_back = Mock()
        task.dungeon_page = Mock(return_value=True)
        task.Alone_battle = Mock(return_value=True)
        task.switch_team_by_page_panel = Mock(return_value=False)
        self.assertFalse(task._run_impl())             # 换队失败即结束，不按当前阵容开打
        task.switch_team_by_page_panel.assert_called_once()
        self.assertEqual(task.switch_team_by_page_panel.call_args.args[0], '业原火')
        task.Alone_battle.assert_not_called()


if __name__ == '__main__':
    unittest.main()
