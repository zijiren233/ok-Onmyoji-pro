"""地域鬼王的挑鬼王与挑战循环：每只打一场逐只往后换、被拒与没开战的收尾口径、排除规则、难度调节。"""
import os
import unittest
from itertools import chain, repeat
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import ANY, Mock, PropertyMock, call, patch

import numpy as np

from tests._support import requires_ok


@requires_ok
class AreaBossFlowTest(unittest.TestCase):
    def setUp(self):
        from src.tasks.AreaBossTask import AreaBossTask

        self.cls = AreaBossTask
        self.addCleanup(setattr, AreaBossTask, '_capped_day', None)
        AreaBossTask._capped_day = None
        self.addCleanup(setattr, AreaBossTask, '_fought', None)
        AreaBossTask._fought = None
        task = AreaBossTask(SimpleNamespace(scene=None), None)
        task.config = task.default_config.copy()
        # 当天已打名单写到临时目录，不碰真实的配置目录
        self.state_dir = self.enterContext(TemporaryDirectory())
        task.day_state_path = lambda name: os.path.join(self.state_dir, name)
        task.sleep = Mock()
        task.log_info = Mock()
        task.log_warning = Mock()
        task.info_set = Mock()
        task.snapshot = Mock()
        task.box_of_screen = lambda *bounds: bounds
        task.B = lambda name: name
        # 挑战循环依赖的外部步骤全部替身：列表、详情页、加锁、开战、结算
        task._stamina_recent = Mock(return_value=False)
        task._time_up = Mock(return_value=False)
        task._close_detail = Mock(return_value=True)
        task._detail_open = Mock(return_value=False)
        # 详情页默认停在「普通」难度
        task._ultra_mode = Mock(return_value=False)
        task._open_list = Mock(return_value=True)
        task._today_left = Mock(return_value=None)
        task._set_difficulty = Mock(return_value=True)
        task._preset_swap_team = Mock(return_value="")
        task.dismiss_reward_scroll = Mock(return_value=None)
        task.lock_lineup_while_auto_pending = Mock(return_value=True)
        task.ocr_and_click = Mock(return_value=True)
        task._boss_daily_cap_toast = Mock(return_value=False)
        task.prepare_battle = Mock(return_value='battle')
        task.Find_finish = Mock(return_value=1)
        task._leave_share_page = Mock(return_value=False)
        task.wait_click_feature = Mock(return_value=False)
        # 「✕」被红叉模板误点后的重开路径：列表默认开着、这一屏的卡片默认没有
        task._list_open = Mock(return_value=True)
        task._list_cards = Mock(return_value=[])
        task._open_card = Mock(return_value='甲')
        # 详情页底部亮着的奖励位（桩里没有画面）与点它、等卷轴的动作；详情页上自己的评分读不到
        task._glowing_chests = Mock(return_value=[])
        task._detail_score = Mock(return_value=None)
        task.click_relative = Mock()
        task.wait_until = Mock(return_value=None)
        self.task = task

    # ---------- 挑战奖励 ----------

    SLOTS = [(0.467, 0.917), (0.586, 0.917), (0.744, 0.917)]

    def test_chests_left_glowing_after_a_win_are_claimed(self):
        """打赢回到详情页，底部亮着的挑战奖励领掉再换下一只：等它亮出来，点最左边一格，
        等「获得奖励」卷轴弹出并点掉，领完不亮了才罢手。关卷轴点右侧插画上的空白，不碰左上的难度加减号。"""
        task = self.task
        task._pick_boss = Mock(side_effect=['甲', None])
        task._detail_open = Mock(return_value=True)
        task.wait_until = Mock(side_effect=lambda cond, **kw: cond())
        task._glowing_chests = Mock(side_effect=[self.SLOTS, self.SLOTS, []])
        task.dismiss_reward_scroll = Mock(return_value=True)
        self.assertTrue(task.Battle())
        task.click_relative.assert_called_once_with(0.467, 0.917, after_sleep=0.5)
        # 另一次是开打前顺手清掉压在详情页上的卷轴（原有动作）
        task.dismiss_reward_scroll.assert_any_call(time_out=3, tap_rect=(0.76, 0.45, 0.86, 0.55),
                                                   what="鬼王挑战奖励卷轴")
        self.assertEqual(task.dismiss_reward_scroll.call_count, 2)
        task.log_info.assert_any_call("「甲」的挑战奖励已领取")
        self.assertEqual(task._fought_today(), {'甲'})

    def test_a_glowing_chest_that_pops_no_scroll_is_clicked_once(self):
        """亮着的奖励位点了一下没弹「获得奖励」：告警留证、不再点；这一场照常算打过。"""
        task = self.task
        task._pick_boss = Mock(side_effect=['甲', None])
        task._detail_open = Mock(return_value=True)
        task.wait_until = Mock(side_effect=lambda cond, **kw: cond())
        task._glowing_chests = Mock(return_value=self.SLOTS[:1])
        task.dismiss_reward_scroll = Mock(return_value=None)
        self.assertTrue(task.Battle())
        task.click_relative.assert_called_once_with(0.467, 0.917, after_sleep=0.5)
        self.assertTrue(any('没弹出' in str(call) for call in task.log_warning.call_args_list))
        self.assertEqual(task._fought_today(), {'甲'})

    def test_claiming_stops_once_the_detail_page_is_gone_or_the_scroll_will_not_close(self):
        """领奖途中详情页没了（弹了别的）就不再往奖励位上点；「获得奖励」卷轴点了没关掉，不算领到。"""
        task = self.task
        task._detail_open = Mock(side_effect=[True, False])
        task._glowing_chests = Mock(return_value=self.SLOTS)
        task.dismiss_reward_scroll = Mock(return_value=True)
        self.assertTrue(task._claim_chests('甲'))             # 领到一格，第二格之前详情页没了就停手
        task.click_relative.assert_called_once_with(0.467, 0.917, after_sleep=0.5)

        task = self.task
        task._detail_open = Mock(return_value=True)
        task._glowing_chests = Mock(return_value=self.SLOTS)
        task.dismiss_reward_scroll = Mock(return_value=False)
        task.click_relative.reset_mock()
        task.log_info.reset_mock()
        self.assertFalse(task._claim_chests('甲'))
        task.click_relative.assert_called_once_with(0.467, 0.917, after_sleep=0.5)
        task.log_info.assert_called_once_with("「甲」的详情页有 3 档挑战奖励没领，领取")

    def test_nothing_glowing_after_a_win_clicks_nothing(self):
        task = self.task
        task._pick_boss = Mock(side_effect=['甲', None])
        self.assertTrue(task.Battle())
        task.click_relative.assert_not_called()
        self.assertFalse(any(call.kwargs.get('time_out') == 3 for call in task.dismiss_reward_scroll.call_args_list))

    def test_a_mis_clicked_cross_reopens_the_boss_and_claims(self):
        """红叉模板会把详情页自己的「✕」当弹窗点掉（实机两场都中）：点完确认面板还开着，
        被误关就回列表重开这只鬼王，接着等达摩亮起来领掉，这一场照常记打过。"""
        task = self.task
        task._pick_boss = Mock(side_effect=['甲', None])
        task._detail_open = Mock(return_value=False)

        def open_card(title, cy):
            task._detail_open = Mock(return_value=True)     # 点开卡片详情页就回来了
            return title
        task._open_card = Mock(side_effect=open_card)
        task._list_cards = Mock(return_value=[('甲', '限定67回合', 0.4)])
        task.wait_until = Mock(side_effect=lambda cond, **kw: cond())
        task._glowing_chests = Mock(side_effect=[self.SLOTS, self.SLOTS, []])
        task.dismiss_reward_scroll = Mock(return_value=True)
        self.assertTrue(task.Battle())
        task._open_card.assert_called_once_with('甲', 0.4)
        task.click_relative.assert_called_once_with(0.467, 0.917, after_sleep=0.5)
        task.log_info.assert_any_call("详情页被误关了，重新打开「甲」接着领挑战奖励")
        # 领奖的等待窗口是打赢后那档（达摩过一会儿才亮），不是「今天打过」的重开短等
        task.wait_until.assert_any_call(ANY, time_out=task._CHEST_LIT_WAIT,
                                        settle_time=0, raise_if_not_found=False)
        self.assertEqual(task._fought_today(), {'甲'})

    def test_a_real_popup_click_keeps_the_detail_open(self):
        """真有日常弹窗时红叉关掉的是弹窗：详情页一直开着，不回列表重开，照常领奖。"""
        task = self.task
        task._pick_boss = Mock(side_effect=['甲', None])
        task._detail_open = Mock(return_value=True)
        task.wait_until = Mock(side_effect=lambda cond, **kw: cond())
        task._glowing_chests = Mock(side_effect=[self.SLOTS, self.SLOTS, []])
        task.dismiss_reward_scroll = Mock(return_value=True)
        self.assertTrue(task.Battle())
        task._open_card.assert_not_called()
        task.click_relative.assert_called_once_with(0.467, 0.917, after_sleep=0.5)
        task.log_info.assert_any_call("「甲」的挑战奖励已领取")

    def test_a_boss_that_cannot_be_reopened_is_still_recorded(self):
        """误关后列表上找不到这只鬼王：放弃领奖（下次任务按「今天打过」领掉），这一场
        照常记打过、收尾不拖。"""
        task = self.task
        task._pick_boss = Mock(side_effect=['甲', None])
        task._detail_open = Mock(return_value=False)
        task._list_cards = Mock(return_value=[('乙', None, 0.5)])
        self.assertTrue(task.Battle())
        task._open_card.assert_not_called()
        task.click_relative.assert_not_called()
        task.log_info.assert_any_call("列表上没找到「甲」，这只的挑战奖励下次再领")
        self.assertEqual(task._fought_today(), {'甲'})

    def test_when_the_list_cannot_be_reopened_the_run_still_finishes(self):
        """误关后连列表都打不开：这一场照常记打过、按完成收尾（打过的算完成），奖励下次
        任务进这只的详情页再领。"""
        task = self.task
        task._pick_boss = Mock(side_effect=['甲', None])
        task._detail_open = Mock(return_value=False)
        task._list_open = Mock(return_value=False)
        task._open_list = Mock(side_effect=[True, False, True])   # 只有重开那一下打不开
        self.assertTrue(task.Battle())
        task.log_warning.assert_any_call("回列表重开鬼王失败：列表面板打不开", screenshot=True)
        self.assertEqual(task._fought_today(), {'甲'})

    def test_a_boss_with_unclaimed_chests_is_claimed_instead_of_fought(self):
        """挑鬼王时进到详情页，评分读不到、却看到亮着的挑战奖励：亮着的只属于今天打过的鬼王——领掉就算打过，
        记进当天名单、关掉详情页换下一只，不再打；领不到（没弹卷轴）的照常打。"""
        for claimed in (True, False):
            with self.subTest(claimed=claimed):
                task = self.picker([[('甲', '治疗效果下降80%', 0.41)],
                                    [('甲', '治疗效果下降80%', 0.41), ('乙', '治疗效果下降80%', 0.62)]])
                task._open_card = Mock(side_effect=['甲', '乙'])
                task._claim_chests = Mock(side_effect=[claimed, False])
                task._remember_fought = Mock()
                self.assertEqual(task._pick_boss(), '乙' if claimed else '甲')
                self.assertEqual([call.args for call in task._open_card.call_args_list],
                                 [('甲', 0.41), ('乙', 0.62)] if claimed else [('甲', 0.41)])
                self.assertEqual(task._close_detail.call_count, int(claimed))
                if claimed:
                    # 领过的这只这一轮不再碰：记进当天名单、关掉详情页，重扫时直接跳过
                    task._remember_fought.assert_called_once_with('甲')
                    self.assertIn('甲', task._boss_tried)
                    task.log_info.assert_any_call("「甲」今天打过、奖励没领，领掉不再打")
                else:
                    task._remember_fought.assert_not_called()
                    self.assertNotIn('甲', task._boss_tried)

    def test_a_boss_fought_today_is_told_by_its_score_and_left_alone(self):
        """详情页上自己的评分大于 0 就是今天打过（上次运行没记下名字、或是手动打的也一样）：
            等一下看有没有亮着的挑战奖励，有就领掉；记进当天名单、关掉详情页换下一只，不再打。
            评分是 0 才打，不去碰奖励位。"""
        for glowing, note in ((False, '，不再打'), (True, '，没领的挑战奖励已领掉，不再打')):
            with self.subTest(glowing=glowing):
                task = self.picker([[('甲', '治疗效果下降80%', 0.41)],
                                    [('甲', '治疗效果下降80%', 0.41), ('乙', '治疗效果下降80%', 0.62)]])
                task._open_card = Mock(side_effect=['甲', '乙'])
                task._detail_score = Mock(side_effect=[35700, 0])
                task._claim_chests = Mock(return_value=glowing)
                self.assertEqual(task._pick_boss(), '乙')
                task._claim_chests.assert_called_once_with('甲', wait=self.cls._CHEST_WAIT)
                self.assertEqual(task._fought_today(), {'甲'})
                task._close_detail.assert_called_once()
                task.log_info.assert_any_call(f"「甲」今天打过（评分 35700）{note}")
        task = self.picker([('甲', '治疗效果下降80%', 0.41)])
        task._open_card = Mock(return_value='甲')
        task._detail_score = Mock(return_value=0)
        task._detail_rule = Mock(return_value='治疗效果下降80%')
        task._claim_chests.reset_mock()
        self.assertEqual(task._pick_boss(), '甲')
        task._claim_chests.assert_not_called()
        task._close_detail.assert_not_called()
        self.assertEqual(task._boss_tried, set())

    def test_a_boss_whose_name_cannot_be_read_is_not_remembered_under_its_card_statistics(self):
        """热门、征服页签读不出详情页上的鬼王名时拿卡片标题（击杀N次）顶替：那不是名字，不进当天名单，
        这只打没打过靠评分认。"""
        task = self.task
        for name in ('击杀263472次', '历史排名:3388'):
            task._remember_fought(name)
        self.assertEqual(task._fought_today(), set())
        self.assertIsNone(self.saved_names())
        task._remember_fought('鸟巢')
        self.assertEqual(self.saved_names(), ['鸟巢'])

    # ---------- 挑战循环 ----------

    def test_each_boss_is_fought_once_before_moving_on(self):
        task = self.task
        task._pick_boss = Mock(side_effect=['独山湖', '蝴蝶谷', '神农架'])
        self.assertTrue(task.Battle())
        self.assertEqual([call.kwargs['first_battle'] for call in task.prepare_battle.call_args_list],
                         [True, False, False])
        self.assertEqual(task.Find_finish.call_count, 3)
        self.assertEqual(task._set_difficulty.call_count, 3)
        # 每只打完回到循环头先关掉它的详情页，再开列表找下一只
        self.assertEqual(task._close_detail.call_count, 3)
        self.assertEqual(task._open_list.call_count, 3)
        self.assertEqual(task._boss_tried, {'独山湖', '蝴蝶谷', '神农架'})
        self.assertIsNone(task._boss)
        self.assertEqual(task.count, 4)

    def test_daily_cap_toast_finishes_the_day_and_is_remembered(self):
        task = self.task
        task._pick_boss = Mock(return_value='独山湖')
        task._boss_daily_cap_toast = Mock(return_value=True)
        self.assertTrue(task.Battle())
        task.prepare_battle.assert_not_called()
        task.Find_finish.assert_not_called()
        self.assertEqual(task._boss_daily_cap_toast.call_count, 1)
        self.assertEqual(self.cls._capped_day, task._game_day())
        # 同一天再跑：不再打开列表、不再挑鬼王
        task._open_list.reset_mock()
        task._pick_boss.reset_mock()
        self.assertTrue(task.Battle())
        task._open_list.assert_not_called()
        task._pick_boss.assert_not_called()

    def test_a_new_day_runs_again(self):
        task = self.task
        self.cls._capped_day = '2000-01-01'
        task._pick_boss = Mock(return_value=None)
        self.assertTrue(task.Battle())
        task._open_list.assert_called_once()

    def test_bosses_that_never_start_are_replaced_until_the_run_gives_up(self):
        task = self.task
        task._pick_boss = Mock(side_effect=['甲', '乙', '丙', '丁'])
        task.prepare_battle = Mock(return_value=None)
        task._detail_open = Mock(return_value=True)
        self.assertFalse(task.Battle())
        self.assertEqual(task._pick_boss.call_count, self.cls.MAX_STALLS)
        self.assertEqual(task._boss_tried, {'甲', '乙', '丙'})
        self.assertEqual(task._close_detail.call_count, self.cls.MAX_STALLS * 2)
        task.Find_finish.assert_not_called()

    def test_a_stall_after_a_win_or_a_cap_toast_still_finishes_cleanly(self):
        task = self.task
        task._pick_boss = Mock(side_effect=['甲', '乙', None])
        task.prepare_battle = Mock(side_effect=['battle', None])
        task._detail_open = Mock(return_value=True)
        self.assertTrue(task.Battle())
        self.assertEqual(task.Find_finish.call_count, 1)

        task = self.task
        task._pick_boss = Mock(side_effect=['甲', '乙'])
        task.prepare_battle = Mock(return_value=None)
        task._detail_open = Mock(return_value=True)
        task._boss_daily_cap_toast = Mock(side_effect=[False, True])
        self.assertTrue(task.Battle())

    def test_battle_lost_or_timed_out_fails_the_run(self):
        for result in (2, 3):
            with self.subTest(result=result):
                task = self.task
                task._pick_boss = Mock(return_value='甲')
                task.Find_finish = Mock(return_value=result)
                self.assertFalse(task.Battle())

    def test_no_acceptable_boss_finishes_while_an_unopenable_list_fails(self):
        task = self.task
        task._pick_boss = Mock(return_value=None)
        self.assertTrue(task.Battle())
        task.prepare_battle.assert_not_called()

        task = self.task
        task._pick_boss = Mock(return_value=None)
        task._open_list = Mock(return_value=False)
        self.assertFalse(task.Battle())
        task._pick_boss.assert_not_called()
        task.prepare_battle.assert_not_called()

    def test_preset_swap_failure_ends_the_run_before_any_battle(self):
        task = self.task
        task._pick_boss = Mock(return_value='甲')
        task._preset_swap_team = Mock(return_value='地鬼队')
        task.switch_team_by_page_preset = Mock(return_value=False)
        self.assertFalse(task.Battle())
        task.prepare_battle.assert_not_called()
        task.switch_team_by_page_preset.assert_called_once()

    # ---------- 挑鬼王 ----------

    def picker(self, pages, **config):
        """pages 是一屏卡片（元组列表）时每次扫描都返回它；给了多屏（列表的列表）就按顺序返回，最后一屏之后不再变。"""
        task = self.task
        task.config = task.default_config.copy()
        task.config.update(config)
        task._boss_tried = set()
        task._close_detail.reset_mock()
        if pages and isinstance(pages[0], tuple):
            task._list_cards = Mock(return_value=pages)
        else:
            task._list_cards = Mock(side_effect=chain(pages, repeat(pages[-1])))
        task._card_ready = Mock(return_value=True)
        task._open_card = Mock(return_value=None)
        task._detail_rule = Mock(return_value='')
        task._list_open = Mock(return_value=True)
        task._swipe = Mock()
        task._scan_rounds = Mock(return_value=15)
        return task

    BOUNTY = [('白尼罗河', None, 0.47), ('莱茵河', None, 0.64)]

    def test_dark_and_excluded_cards_are_skipped_without_being_opened(self):
        task = self.picker([('少林寺藏经阁', '治疗效果下降80%', 0.41), ('蝴蝶谷', '治疗效果下降80%', 0.62),
                            ('神农架', '至少2个R卡上阵', 0.84)], **{'Exclude Rules': ['阵容限制']})
        task._card_ready = Mock(side_effect=lambda cy: cy != 0.41)
        task._open_card = Mock(return_value='蝴蝶谷')
        self.assertEqual(task._pick_boss(), '蝴蝶谷')
        task._open_card.assert_called_once_with('蝴蝶谷', 0.62)
        # 选定之后就返回，排在后面的卡片不再看
        self.assertEqual(task._boss_tried, {'少林寺藏经阁'})

    def saved_names(self):
        """落盘的当天已打名单（没写过就是 None）。"""
        from src.tasks.mixins.daily_state import DailyStateMixin

        data = DailyStateMixin.load_day_state(
            self.task.day_state_path(self.cls.FOUGHT_STATE_FILE), self.task._game_day())
        return data.get('names') if data else None

    def test_a_boss_fought_today_is_not_fought_again_by_a_later_run(self):
        """今天打过的鬼王在列表上和没打过的一个样：记下来，同一天再跑（重启过应用也一样）不重复打，
        换一天清空。"""
        task = self.task
        task._pick_boss = Mock(side_effect=['甲', None])
        self.assertTrue(task.Battle())
        self.assertEqual(task._fought_today(), {'甲'})
        self.assertEqual(self.saved_names(), ['甲'])
        # 重启应用：进程里的记录没了，从当天的名单文件里读回来
        self.cls._fought = None
        self.assertEqual(task._fought_today(), {'甲'})
        # 同一天再跑：列表上「甲」还是金红的，但不再点，直接打下一只
        task.config['AttackNumber'] = 1
        task._pick_boss = self.cls._pick_boss.__get__(task)
        task._list_cards = Mock(return_value=[('甲', '治疗效果下降80%', 0.41), ('乙', '治疗效果下降80%', 0.62)])
        task._card_ready = Mock(return_value=True)
        task._open_card = Mock(return_value='乙')
        task._detail_rule = Mock(return_value='治疗效果下降80%')
        task._detail_open = Mock(return_value=True)      # 打赢后面板开着（没被红叉误关）
        self.assertTrue(task.Battle())
        task._open_card.assert_called_once_with('乙', 0.62)
        self.assertEqual(self.saved_names(), ['乙', '甲'])
        # 换一天清空：名单文件还是别的日子的，读回来是空集
        from src.tasks.mixins.daily_state import DailyStateMixin
        self.cls._fought = None
        DailyStateMixin.save_day_state(task.day_state_path(task.FOUGHT_STATE_FILE), {'names': ['甲']}, '2000-01-01')
        self.assertEqual(task._fought_today(), set())

    def test_a_fought_list_that_cannot_be_read_or_written_still_works_for_this_run(self):
        """名单文件坏了、读不了：当空集照打；写不进去：这一次运行里照样记得，只是重启后会忘。"""
        task = self.task
        with open(task.day_state_path(task.FOUGHT_STATE_FILE), 'w', encoding='utf-8') as f:
            f.write('{坏了')
        self.assertEqual(task._fought_today(), set())
        task._remember_fought('甲')
        task._remember_fought('')
        self.assertEqual(task._fought_today(), {'甲'})
        self.assertEqual(self.saved_names(), ['甲'])
        with patch('src.tasks.mixins.daily_state.write_json_atomic', side_effect=OSError('文件被占用')):
            task._remember_fought('乙')
        self.assertEqual(task._fought_today(), {'甲', '乙'})         # 这一次运行里照样记得
        self.assertEqual(self.saved_names(), ['甲'])                 # 盘上还是上一次写进去的
        task.log_warning.assert_called_once()

    def test_bounty_rules_are_read_on_the_detail_page_and_excluded_bosses_are_closed(self):
        task = self.picker(self.BOUNTY, **{'Area Boss': '悬赏', 'Exclude Rules': ['阵容限制', '回合限制']})
        task._open_card = Mock(side_effect=['白尼罗河', '莱茵河'])
        task._detail_rule = Mock(side_effect=['至少2个N卡上阵', '限定68回合'])
        self.assertIsNone(task._pick_boss())
        self.assertEqual(task._close_detail.call_count, 2)
        self.assertEqual(task._boss_tried, {'白尼罗河', '莱茵河'})

        task = self.picker(self.BOUNTY, **{'Area Boss': '悬赏'})
        task._open_card = Mock(return_value='白尼罗河')
        task._detail_rule = Mock(return_value='至少2个N卡上阵')
        self.assertEqual(task._pick_boss(), '白尼罗河')
        task._close_detail.assert_not_called()

    def test_a_card_without_a_list_rule_is_judged_on_its_detail_page(self):
        task = self.picker([('秦始皇兵马俑', None, 0.62)], **{'Exclude Rules': ['成员数限制']})
        task._open_card = Mock(return_value='秦始皇兵马俑')
        task._detail_rule = Mock(return_value='我方成员数保持≥5')
        self.assertIsNone(task._pick_boss())
        task._close_detail.assert_called_once()

    def test_reputation_locked_and_unresponsive_cards_are_skipped(self):
        task = self.picker(self.BOUNTY, **{'Area Boss': '悬赏'})
        task._open_card = Mock(side_effect=[self.cls.LOCKED, '莱茵河'])
        self.assertEqual(task._pick_boss(), '莱茵河')
        self.assertEqual(task._boss_tried, {'白尼罗河'})

        task = self.picker(self.BOUNTY, **{'Area Boss': '悬赏'})
        task._open_card = Mock(side_effect=[None, '莱茵河'])
        self.assertEqual(task._pick_boss(), '莱茵河')
        self.assertEqual(task._boss_tried, {'白尼罗河'})

    def test_a_list_closed_by_a_click_is_reopened_before_rescanning(self):
        task = self.picker(self.BOUNTY, **{'Area Boss': '悬赏'})
        task._open_card = Mock(side_effect=[None, '莱茵河'])
        task._list_open = Mock(side_effect=[False, True])
        task._open_list = Mock(return_value=True)
        self.assertEqual(task._pick_boss(), '莱茵河')
        task._open_list.assert_called_once()

        task = self.picker([[], self.BOUNTY], **{'Area Boss': '悬赏'})
        task._open_card = Mock(return_value='莱茵河')
        task._list_open = Mock(return_value=False)
        task._open_list = Mock(return_value=True)
        self.assertEqual(task._pick_boss(), '莱茵河')
        task._open_list.assert_called_once()

    def test_a_list_that_cannot_be_reopened_fails_the_run(self):
        """点卡片把列表点没了、重新打不开：不是「没有可打的鬼王」，按失败收尾。"""
        task = self.picker([('甲', '治疗效果下降80%', 0.41)])
        task._open_card = Mock(return_value=None)
        task._list_open = Mock(return_value=False)
        task._open_list = Mock(return_value=False)
        task._pick_boss = self.cls._pick_boss.__get__(task)
        self.assertIsNone(task._pick_boss())
        task.log_warning.assert_called_with("关掉详情页后列表面板打不开了", screenshot=True)

        task = self.picker([('甲', '治疗效果下降80%', 0.41)])
        task._open_card = Mock(return_value=None)
        task._list_open = Mock(return_value=False)
        task._open_list = Mock(side_effect=[True, False])
        self.assertFalse(task.Battle())
        task.log_warning.assert_any_call("关掉详情页后列表面板打不开了", screenshot=True)
        task.prepare_battle.assert_not_called()

    def test_a_card_whose_challenge_is_under_the_tab_bar_is_uncovered_before_it_is_judged(self):
        """卡片滚到页签栏底下、「挑战」被压住一截：不判颜色（金红只剩字脚，会被当成黑灰字），
        这一屏其它卡片都看过之后把列表往下挪一点，再从头看；挪过一次还压着才按看得见的部分判。
        同一屏有别的卡片可打时不用挪。"""
        task = self.picker([[('甲', '治疗效果下降80%', 0.34)], [('甲', '治疗效果下降80%', 0.41)]])
        task._open_card = Mock(return_value='甲')
        task._detail_rule = Mock(return_value='治疗效果下降80%')
        self.assertEqual(task._pick_boss(), '甲')
        # 往下挪：从第三张卡片的位置往下拖，拖过的距离刚好让「挑战」露出扫描区再加一点余量
        task._swipe.assert_called_once()
        drag = task._swipe.call_args.args
        self.assertEqual((drag[0], drag[1], drag[2], drag[4]), (0.76, 0.56, 0.76, 0.8))
        self.assertAlmostEqual(drag[3], 0.658, delta=1e-6)
        self.assertEqual([call.args for call in task._card_ready.call_args_list], [(0.41,)])

        task = self.picker([('甲', '治疗效果下降80%', 0.34), ('乙', '治疗效果下降80%', 0.41)])
        task._open_card = Mock(return_value='乙')
        task._detail_rule = Mock(return_value='治疗效果下降80%')
        self.assertEqual(task._pick_boss(), '乙')
        task._swipe.assert_not_called()
        self.assertEqual([call.args for call in task._card_ready.call_args_list], [(0.41,)])

        task = self.picker([('甲', '治疗效果下降80%', 0.34)])
        task._card_ready = Mock(return_value=False)
        self.assertIsNone(task._pick_boss())
        self.assertEqual(task._swipe.call_count, 3)          # 挪一次，上滑到底两次
        self.assertIn('甲', task._boss_tried)

    def test_a_fought_boss_under_another_list_title_is_logged_as_fought_today(self):
        """列表标题和详情页上的名字对不上（热门的统计文字）：按详情页的名字查当天名单，日志写今天打过。"""
        task = self.picker([('击杀512003次', '治疗效果下降80%', 0.41), ('少林寺藏经阁', '治疗效果下降80%', 0.62)])
        task._boss_tried = {'独山湖'}
        task._open_card = Mock(side_effect=['独山湖', '少林寺藏经阁'])
        task._detail_rule = Mock(return_value='治疗效果下降80%')
        self.assertEqual(task._pick_boss(), '少林寺藏经阁')
        self.assertEqual(task._boss_tried, {'独山湖', '击杀512003次'})
        task.log_info.assert_any_call("「独山湖」这一轮打过了，跳过")
        task._remember_fought('独山湖')
        task = self.picker([('击杀512003次', '治疗效果下降80%', 0.41)])
        task._boss_tried = {'独山湖'}
        task._open_card = Mock(return_value='独山湖')
        task._detail_rule = Mock(return_value='治疗效果下降80%')
        self.assertIsNone(task._pick_boss())
        task.log_info.assert_any_call("「独山湖」今天打过了，跳过")

    def test_a_boss_fought_under_another_list_title_is_not_opened_twice(self):
        task = self.picker([('击杀512003次', '治疗效果下降80%', 0.41), ('少林寺藏经阁', '治疗效果下降80%', 0.62)])
        task._boss_tried = {'独山湖'}
        task._open_card = Mock(side_effect=['独山湖', '少林寺藏经阁'])
        task._detail_rule = Mock(return_value='治疗效果下降80%')
        self.assertEqual(task._pick_boss(), '少林寺藏经阁')
        self.assertEqual(task._boss_tried, {'独山湖', '击杀512003次'})

    def test_the_list_is_scrolled_past_tried_cards_and_stops_at_the_bottom(self):
        task = self.picker([('击杀512003次', '治疗效果下降80%', 0.41)])
        task._boss_tried = {'击杀512003次'}
        self.assertIsNone(task._pick_boss())
        self.assertEqual(task._swipe.call_count, 2)

        task = self.picker([[('击杀512003次', '治疗效果下降80%', 0.41)], [('击杀449417次', '治疗效果下降80%', 0.41)]])
        task._boss_tried = {'击杀512003次'}
        task._open_card = Mock(return_value='少林寺藏经阁')
        task._detail_rule = Mock(return_value='治疗效果下降80%')
        self.assertEqual(task._pick_boss(), '少林寺藏经阁')
        self.assertEqual(task._swipe.call_count, 1)

    # ---------- 排除规则 ----------

    def test_each_rule_category_matches_the_rules_it_names(self):
        task = self.task
        cases = {
            '阵容限制': ['限定晴明出战', '限定博雅出战', '至少2个R卡上阵', '至少2个N卡上阵', '至少4个R卡上阵'],
            '回合限制': ['限定68回合', '限定71回合'],
            '治疗下降': ['治疗效果下降80%', '治疗效果下降60%'],
            '成员数限制': ['我方成员数保持≥5'],
            '鬼火削减': ['自动回复鬼火减3'],
        }
        for option, rules in cases.items():
            task.config['Exclude Rules'] = [option]
            for rule in rules:
                with self.subTest(option=option, rule=rule):
                    self.assertEqual(task._rule_excluded(rule), option)
        task.config['Exclude Rules'] = list(self.cls.RULE_PATTERNS)
        for rule in sum(cases.values(), []):
            with self.subTest(rule=rule):
                self.assertIsNotNone(task._rule_excluded(rule))
        task.config['Exclude Rules'] = ['属性削弱']
        for rule in sum(cases.values(), []):
            self.assertEqual(task._rule_excluded(rule), None, rule)

    def test_rules_are_only_excluded_by_selected_categories_and_keywords(self):
        task = self.task
        self.assertIsNone(task._rule_excluded('至少2个N卡上阵'))
        task.config['Exclude Rules'] = ['回合限制']
        self.assertIsNone(task._rule_excluded('至少2个N卡上阵'))
        task.config['Exclude Keywords'] = '博雅， N卡、至少4个R;鬼火'
        self.assertEqual(task._rule_excluded('限定博雅出战'), '关键词「博雅」')
        self.assertEqual(task._rule_excluded('至少2个N卡上阵'), '关键词「N卡」')
        self.assertEqual(task._rule_excluded('限定晴明出战'), None)
        self.assertEqual(task._exclude_keywords(), ['博雅', 'N卡', '至少4个R', '鬼火'])

    # ---------- 难度 ----------

    # ---------- 难度 ----------

    def stepper(self, levels, difficulty=60, ultra=False, **config):
        task = self.task
        task.config.update(config)
        task._set_difficulty = self.cls._set_difficulty.__get__(task)
        task.config['Difficulty'] = difficulty
        task._read_level = Mock(side_effect=levels)
        task._ultra_mode = Mock(return_value=ultra)
        task.click_box = Mock()
        task._drag_level = Mock()
        return task

    # ---------- 「今日挑战」预检 ----------

    def test_no_slot_left_finishes_before_the_list_is_opened(self):
        task = self.task
        task._today_left = Mock(return_value=0)
        self.assertTrue(task.Battle())
        task._open_list.assert_not_called()
        task.prepare_battle.assert_not_called()

    def test_slots_left_cap_the_number_of_bosses_fought(self):
        task = self.task
        task._today_left = Mock(return_value=1)
        task._pick_boss = Mock(side_effect=['甲', '乙', '丙'])
        self.assertTrue(task.Battle())
        self.assertEqual(task.Find_finish.call_count, 1)
        task._pick_boss.assert_called_once()

        # 挑战次数不限时同样只打剩下的槽位数
        task = self.task
        task.Find_finish.reset_mock()
        task.config['AttackNumber'] = 0
        task._today_left = Mock(return_value=2)
        task._pick_boss = Mock(side_effect=['甲', '乙', '丙'])
        self.assertTrue(task.Battle())
        self.assertEqual(task.Find_finish.call_count, 2)

    def test_a_capped_day_skips_the_today_panel_too(self):
        task = self.task
        self.cls._capped_day = task._game_day()
        task._today_left = Mock(return_value=2)
        self.assertTrue(task.Battle())
        task._today_left.assert_not_called()

    # ---------- 难度：普通 / 极、悬赏打极 ----------

    def test_an_unclaimed_bounty_reward_switches_the_detail_page_to_ultra(self):
        """悬赏页签、难度选「普通」、奖励没领：进了详情页先切到「极」；难度直接选了「极」时不挑页签，每只都切。"""
        cases = (({'Area Boss': '悬赏'}, True, 1), ({'Area Boss': '悬赏'}, False, 0),
                 ({'Area Boss': '悬赏'}, None, 0), ({'Area Boss': '悬赏', 'Bounty Ultra': False}, True, 0),
                 ({'Area Boss': '热门'}, True, 0),
                 ({'Area Boss': '悬赏', 'Difficulty Mode': '极', 'Bounty Ultra': False}, None, 1),
                 ({'Area Boss': '热门', 'Difficulty Mode': '极'}, None, 1))
        for config, unclaimed, expected in cases:
            with self.subTest(config=config, unclaimed=unclaimed):
                task = self.picker(self.BOUNTY, **config)
                task._bounty_unclaimed = unclaimed
                task._open_card = Mock(return_value='白尼罗河')
                task._ensure_ultra = Mock(return_value=True)
                self.assertEqual(task._pick_boss(), '白尼罗河')
                self.assertEqual(task._ensure_ultra.call_count, expected)

    def test_a_bounty_boss_that_cannot_go_ultra_is_skipped(self):
        task = self.picker(self.BOUNTY)
        task._bounty_unclaimed = True
        task._open_card = Mock(side_effect=['白尼罗河', '莱茵河'])
        task._ensure_ultra = Mock(return_value=False)
        self.assertIsNone(task._pick_boss())
        self.assertEqual(task._close_detail.call_count, 2)
        self.assertTrue(task._ultra_skipped)
        self.assertEqual(task._boss_tried, {'白尼罗河', '莱茵河'})

    def test_switching_to_ultra_clicks_the_entry_until_the_toggle_flips(self):
        def prepared(entry, modes):
            task = self.task
            task._judge_text = Mock(return_value=entry)
            task._ultra_mode = Mock(side_effect=modes)
            task.click_rect_random = Mock()
            return task

        task = prepared('难度选择普', [True])
        self.assertTrue(task._ensure_ultra('甲'))
        task.click_rect_random.assert_not_called()

        task = prepared('难度选择极', [False, True])
        self.assertTrue(task._ensure_ultra('甲'))
        task.click_rect_random.assert_called_once_with(task._ULTRA_ENTRY_BOX, after_sleep=1)

        task = prepared('难度选择', [False, False, False])
        self.assertFalse(task._ensure_ultra('甲'))
        task.click_rect_random.assert_not_called()

        task = prepared('难度选择极', [False, False, False])
        self.assertFalse(task._ensure_ultra('甲'))
        task.click_rect_random.assert_called_once()

        # 切回普通：「极」页上的入口写着「普」，点了之后入口变回「极」才算切过去
        task = prepared('难度选择普', [True, False])
        self.assertTrue(task._ensure_mode('甲', ultra=False))
        task.click_rect_random.assert_called_once_with(task._ULTRA_ENTRY_BOX, after_sleep=1)

        task = prepared('难度选择普', [True, True, True])
        self.assertFalse(task._ensure_mode('甲', ultra=False))
        task.click_rect_random.assert_called_once()

        task = prepared('难度选择极', [False])
        self.assertTrue(task._ensure_mode('甲', ultra=False))
        task.click_rect_random.assert_not_called()

    def test_a_page_left_on_ultra_is_switched_back_to_normal_before_the_rule_is_read(self):
        """难度选「普通」（默认）、详情页却记着上次的「极」：先点「普」切回普通，再读这只鬼王自己的规则
        （「极」页上的规则行写的是进阶说明）；切不回去就不打这只，不按「极」硬打，关掉详情页换下一只。"""
        pages = [[('甲', None, 0.41)], [('甲', None, 0.41), ('乙', None, 0.62)]]
        task = self.picker(pages, **{'Exclude Rules': ['阵容限制']})
        opened = []
        task._open_card = Mock(side_effect=lambda title, cy: opened.append(title) or title)
        task._ultra_mode = Mock(side_effect=[True, False])
        task._ensure_mode = Mock(return_value=True)
        # 切回普通之后才读到甲自己的规则（命中排除）；「极」页上读到的是进阶说明，不会命中
        task._detail_rule = Mock(side_effect=lambda: {'甲': '至少2个R卡上阵', '乙': '治疗效果下降80%'}[opened[-1]])
        order = Mock()
        order.attach_mock(task._ensure_mode, 'switch')
        order.attach_mock(task._detail_rule, 'rule')
        self.assertEqual(task._pick_boss(), '乙')
        self.assertEqual(order.mock_calls, [call.switch('甲', ultra=False), call.rule(), call.rule()])
        self.assertEqual(task._boss_tried, {'甲'})

        task = self.picker(pages)
        task._open_card = Mock(side_effect=['甲', '乙'])
        task._ultra_mode = Mock(side_effect=[True, False])
        task._ensure_mode = Mock(return_value=False)
        self.assertEqual(task._pick_boss(), '乙')
        task._close_detail.assert_called_once()
        self.assertIn('甲', task._boss_tried)
        self.assertNotIn('乙', task._boss_tried)
        # 不是「要打极却打不了极」：不计进极难度一只没打成的失败口径
        self.assertFalse(task._ultra_skipped)

    def test_a_page_that_will_not_go_back_to_normal_is_never_fought_on_ultra(self):
        """挑鬼王时已切回普通，开打前页面又停在「极」：不按「极」硬打，换下一只；连续都这样按失败收尾。"""
        task = self.task
        task._pick_boss = Mock(side_effect=['甲', '乙', '丙', '丁'])
        task._set_difficulty = Mock(return_value=False)
        self.assertFalse(task.Battle())
        self.assertEqual(task._pick_boss.call_count, self.cls.MAX_STALLS)
        self.assertEqual(task._boss_tried, {'甲', '乙', '丙'})
        task.prepare_battle.assert_not_called()

        task = self.task
        task._pick_boss = Mock(side_effect=['甲', '乙', None])
        task._set_difficulty = Mock(side_effect=[False, True])
        self.assertTrue(task.Battle())
        task.Find_finish.assert_called_once()

    def test_unclaimed_bounty_with_no_ultra_boss_fails_the_run(self):
        task = self.task
        task._open_list = Mock(side_effect=lambda: setattr(task, '_bounty_unclaimed', True) or True)
        task._pick_boss = Mock(side_effect=lambda: (setattr(task, '_ultra_skipped', True), None)[1])
        self.assertFalse(task.Battle())
        task.prepare_battle.assert_not_called()

        task = self.task
        task._open_list = Mock(side_effect=lambda: setattr(task, '_bounty_unclaimed', True) or True)
        task._pick_boss = Mock(return_value='鸟巢')
        self.assertTrue(task.Battle())

    def test_ultra_mode_with_no_ultra_boss_fails_the_run(self):
        """难度选了「极」、列表里的鬼王都没解锁「极」：一只都没打成按失败收尾；切不过去的（普通切不回去）
        不算在这个口径里。"""
        task = self.task
        task.config['Difficulty Mode'] = '极'
        task._pick_boss = Mock(side_effect=lambda: (setattr(task, '_ultra_skipped', True), None)[1])
        self.assertFalse(task.Battle())
        task.log_warning.assert_any_call("难度选了「极」，但没有能打「极」难度的鬼王")

        task = self.task
        task.config['Difficulty Mode'] = '极'
        task._pick_boss = Mock(return_value='鸟巢')
        self.assertTrue(task.Battle())

    def test_difficulty_is_stepped_down_or_up_to_the_configured_level(self):
        """等级和配置值差得多：先按滑块位置捏住它拖到目标附近，剩下的几级再用减号/加号细调；
        只差一两级直接点，不拖。"""
        task = self.stepper([60, 3, 2, 1], difficulty=1)
        self.assertTrue(task._set_difficulty())
        task._drag_level.assert_called_once_with(60, 1)
        self.assertEqual([call.args[0] for call in task.click_box.call_args_list], [task._LEVEL_DOWN_BOX] * 2)

        task = self.stepper([1, 58, 59, 60], difficulty=60)
        self.assertTrue(task._set_difficulty())
        task._drag_level.assert_called_once_with(1, 60)
        self.assertEqual([call.args[0] for call in task.click_box.call_args_list], [task._LEVEL_UP_BOX] * 2)

        task = self.stepper([60, 59, 58], difficulty=58)
        self.assertTrue(task._set_difficulty())
        task._drag_level.assert_not_called()
        self.assertEqual([call.args[0] for call in task.click_box.call_args_list], [task._LEVEL_DOWN_BOX] * 2)

        task = self.stepper([60], difficulty=60)
        task.click_box.assert_not_called()
        task._drag_level.assert_not_called()
        self.assertTrue(task._set_difficulty())

    def test_unreadable_or_frozen_level_keeps_the_page_difficulty(self):
        """等级读不到、点了不动、滑条拖不动：告警之后仍按页面上的等级开打（返回 True）。"""
        def warned(task, level):
            return any(f"难度没调到 {level}，按页面上的难度挑战" in str(c) for c in task.log_warning.call_args_list)

        task = self.stepper([None, None, None], difficulty=1)
        self.assertTrue(task._set_difficulty())
        task.click_box.assert_not_called()
        self.assertTrue(warned(task, 1))

        task = self.stepper([40] * 10, difficulty=50)
        self.assertTrue(task._set_difficulty())
        self.assertEqual(task.click_box.call_count, 6)
        self.assertTrue(warned(task, 50))

        task = self.stepper([40, None, None, None], difficulty=50)
        self.assertTrue(task._set_difficulty())
        task._drag_level.assert_called_once()
        task.click_box.assert_not_called()
        self.assertTrue(warned(task, 50))

        # 滑条拖不动（拖完等级没变）：拖两次就罢手，剩下的交给加号
        task = self.stepper([40] * 12, difficulty=55)
        self.assertTrue(task._set_difficulty())
        self.assertEqual(task._drag_level.call_count, 2)
        self.assertEqual(task.click_box.call_count, 6)

    def test_the_slider_is_dragged_from_the_knob_to_the_target_level(self):
        """拖滑条直接发像素坐标：从滑块现在等级的位置捏住，拖到目标等级的位置；两端各多拖一格，
        滑条自己停在尽头。"""
        task = self.task
        task.swipe = Mock()
        frame = np.zeros((810, 1440, 3), dtype=np.uint8)
        with patch.object(self.cls, 'frame', new_callable=PropertyMock) as prop:
            prop.return_value = frame
            task._drag_level(60, 1)
            task.swipe.assert_called_once_with(598, 318, 199, 318, duration=0.6)
            task._drag_level(20, 30)
            task.swipe.assert_called_with(332, 318, 398, 318, duration=0.6)
            task._drag_level(1, 60)
            task.swipe.assert_called_with(205, 318, 605, 318, duration=0.6)

    def test_ultra_page_and_out_of_range_settings(self):
        """难度选「极」：页面停在「极」就原样开打，不读等级；难度选「普通」而页面还停在「极」：不打。"""
        task = self.stepper([], ultra=True, **{'Difficulty Mode': '极'})
        self.assertTrue(task._set_difficulty())
        task._read_level.assert_not_called()

        task = self.stepper([], ultra=True, **{'Difficulty Mode': '普通'})
        self.assertFalse(task._set_difficulty())
        task._read_level.assert_not_called()

        for value, expected in (('abc', 1), (99, 60), (0, 1), ('40', 40)):
            with self.subTest(value=value):
                task = self.stepper([], difficulty=value)
                self.assertEqual(task._difficulty(), expected)

    # ---------- 「极」打完的分享页 ----------

    def share_page(self, share, back, detail=True):
        """结算点穿后的落点：share 时停在「分享」页，否则看 detail（是否落在详情页）；
        back 是点返回珠之后的落点：结算页元组、'detail' 或 None（哪儿都不是）。"""
        task = self.task
        task._leave_share_page = self.cls._leave_share_page.__get__(task)
        task._share_page_open = Mock(return_value=share)
        task._detail_open = Mock(return_value=(back == 'detail') if share else detail)
        task._settlement_page = Mock(return_value=back if isinstance(back, tuple) else None)
        task.wait_until = Mock(side_effect=lambda cond, **kw: cond())
        task.click_rect_random = Mock()
        task._close_battle_settlement = Mock(return_value=True)
        return task

    def test_the_share_page_after_an_ultra_fight_is_left_through_the_back_orb(self):
        """打完停在「分享」页：点左上角的返回珠；回到胜利页就照常点穿领奖励，回到详情页就不再点；
        点了返回哪儿都没回到，告警留证。"""
        page = ('Battle_Success', 'hit')
        task = self.share_page(True, back=page)
        self.assertTrue(task._leave_share_page())
        task.click_rect_random.assert_called_once_with(task._SHARE_BACK_RECT, after_sleep=1.5)
        task._close_battle_settlement.assert_called_once_with(page)

        task = self.share_page(True, back='detail')
        self.assertTrue(task._leave_share_page())
        task.click_rect_random.assert_called_once()
        task._close_battle_settlement.assert_not_called()

        task = self.share_page(True, back=None)
        self.assertTrue(task._leave_share_page())
        self.assertTrue(any(c.kwargs.get('screenshot') for c in task.log_warning.call_args_list))

    def test_no_share_page_after_a_normal_fight_clicks_nothing(self):
        task = self.share_page(False, back=None, detail=True)
        self.assertFalse(task._leave_share_page())
        task.click_rect_random.assert_not_called()

        task = self.share_page(False, back=None, detail=False)
        self.assertFalse(task._leave_share_page())
        task.click_rect_random.assert_not_called()

    def test_the_share_page_is_checked_after_every_settlement(self):
        task = self.task
        task._pick_boss = Mock(side_effect=['甲', '乙', None])
        self.assertTrue(task.Battle())
        self.assertEqual(task._leave_share_page.call_count, 2)

    # ---------- 「今日挑战」面板 ----------

    def today_panel(self, opens_after, already_open=False):
        """「今日挑战」面板：opens_after 是第几下点击之后展开（None=点不开）；already_open 时一上来就开着。
        槽位都读作「未选择」。返回 (task, 点击记录)。"""
        task = self.task
        clicks = []
        task._today_left = self.cls._today_left.__get__(task)      # setUp 里换成桩了，这里走真的
        task.click_rect_random = lambda *args, **kwargs: clicks.append(1)

        def opened():
            return already_open or (opens_after is not None and len(clicks) >= opens_after)

        task._today_panel_open = Mock(side_effect=opened)
        task._today_slot = Mock(return_value='left')
        return task, clicks

    def test_the_today_panel_is_clicked_again_when_the_first_click_does_nothing(self):
        """刚进鬼王页的第一下没展开：再点一下展开，照常数槽位。"""
        task, clicks = self.today_panel(opens_after=2)
        self.assertEqual(task._today_left(), 3)
        self.assertEqual(clicks, [1, 1])

    def test_an_open_today_panel_is_not_clicked_shut(self):
        """面板是点一下展开、再点一下收起的：已经开着就不点。"""
        task, clicks = self.today_panel(opens_after=1, already_open=True)
        self.assertEqual(task._today_left(), 3)
        self.assertEqual(clicks, [])

    def test_a_today_panel_that_will_not_open_is_reported_with_a_frame(self):
        """两下都没展开：留一张截图写明原因，按不知道处理（返回 None）。"""
        task, clicks = self.today_panel(opens_after=None)
        self.assertIsNone(task._today_left())
        self.assertEqual(clicks, [1, 1])
        task.log_info.assert_called_once_with("「今日挑战」面板没有展开，今天还能打几只按不知道处理", screenshot=True)

    # ---------- 收尾回主页 ----------

    def exits(self):
        """run() 用到的外部步骤替身：进鬼王页、挑战循环、回主页、小结。收尾时人不在主页。"""
        task = self.task
        task.in_home_and_back = Mock(return_value=True)
        task.AreaBoss_page = Mock(return_value=True)
        task.Back_Home = Mock(return_value=True)
        task.log_summary = Mock()
        task._humanize_reset = Mock()
        task._home_visible = Mock(return_value=False)
        return task

    def test_the_run_returns_home_however_it_ends(self):
        """打完、找不到鬼王页面、挑战循环失败，结束时都回主页：换队失败时人还停在详情页的
        「队伍预设」面板上，不回主页的话下一个任务就从那一页开始。"""
        task = self.exits()
        task.Battle = Mock(return_value=True)
        self.assertTrue(task.run())
        task.Back_Home.assert_called_once()
        for page, battle in ((False, True), (True, False)):
            with self.subTest(page=page, battle=battle):
                task = self.exits()
                task.AreaBoss_page = Mock(return_value=page)
                task.Battle = Mock(return_value=battle)
                self.assertFalse(task.run())
                task.Back_Home.assert_called_once()
                task.log_summary.assert_called_once()

    def test_nothing_is_clicked_when_the_run_already_ended_at_home(self):
        task = self.exits()
        task._home_visible = Mock(return_value=True)
        task.Battle = Mock(return_value=False)
        self.assertFalse(task.run())
        task.Back_Home.assert_not_called()


if __name__ == '__main__':
    unittest.main()
