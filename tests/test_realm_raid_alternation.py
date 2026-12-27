# -*- coding: utf-8 -*-
"""突破任务「个人↔寮交替」编排的单测：阶段顺序（寮突破优先）、阶段间页签直切
（不绕主页）、直切失败的整套导航回退、收尾关页与交替守卫上限。
需要 ok-script 框架环境运行（缺失时整模块跳过）：

    python -m unittest discover tests
"""
import os
import sys
import unittest
from itertools import product
from unittest import mock

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from tests._support import OK_AVAILABLE, requires_ok as _requires_ok

if OK_AVAILABLE:
    from src.tasks.RealmRaidTask import RealmRaidTask, _RaidSessionState
    from tests.test_team_hub import FakeFrame, FakePrimitives

    RYOU_TAB = (0.95, 0.6)
    PERSONAL_TAB = (0.955, 0.43)


def _fake(config=None, page_visible=True, tickets=20, ryou_attempts=6,
          ryou_done=True, pause_rounds=0, real_pages=()):
    """突破任务桩：导航/读票/读次数/战斗全换桩并记账。
    pause_rounds=前 N 次个人战斗以「盘面打空且刷新冷却中」收尾（个人保持待打）。"""
    # frame=None 遮蔽任务的只读 frame 属性——FakePrimitives.__init__ 要给它赋值
    task = type('FakeTask', (FakePrimitives, RealmRaidTask), {'frame': None})()
    from types import SimpleNamespace
    task._executor = SimpleNamespace(current_task=None)  # run() 停止接线读 owner，桩体无框架装配
    task.config = {
        "Tickets": 1, "Raid Level": 58, "RealmRaid": True, "RyouToppa": True,
        "Ryou First": False, "Preset Enable": False, "Team Name": "", "Group Name": "",
    }
    task.config.update(config or {})
    task.page_visible = page_visible
    task.tickets_now = tickets
    task.ryou_left = ryou_attempts
    task.ryou_done = ryou_done
    task.pause_rounds = pause_rounds
    task.navigations = []      # RealmRaid_page 调用次数（整套导航）
    task.battles = []          # 战斗阶段顺序 ['personal','ryou',...]
    task.homes = []            # Back_Home 调用
    task.tab_clicks = []       # 页签直切落点

    def realmraid_battle(max_attacks=None):
        task.battles.append('personal')
        if task.pause_rounds > 0:
            task.pause_rounds -= 1
            task.personal_wait_refresh = True   # 交给编排层读走并清零
        return True

    def ryoutoppa_battle():
        task.battles.append('ryou')
        if task.ryou_done:
            task.ryou_certainly_done = True     # 全破：寮阶段不再进入
        return True

    task.RealmRaid_page = lambda: task.navigations.append('raid') or True
    task._raid_page_visible = lambda *a, **k: task.page_visible
    task._personal_tickets = lambda: task.tickets_now
    task._ryou_attempts = lambda: task.ryou_left
    task._daily_capped = lambda name: False
    if 'personal' not in real_pages:
        task.realmraid_battle = realmraid_battle
    if 'ryou' not in real_pages:
        task.ryoutoppa_battle = ryoutoppa_battle
    task.frame = FakeFrame()
    task._raid_page_teams = {}
    task._apply_raid_team = mock.Mock(return_value=True)
    task.Lock_team = mock.Mock(return_value=True)
    task._ryou_lock_state = mock.Mock(return_value=('locked', None))
    task._ryou_failed_today = lambda: set()
    task._failed_marks = lambda *_: set()
    task.handle_coop_invite = mock.Mock()
    task.remember_frame = mock.Mock()
    task.Back_Home = lambda: task.homes.append(1)
    # 页签直切单独记账（其余相对坐标点击走基类桩）
    real_click = task.click_relative

    def click_relative(x, y, **kw):
        if (x, y) in (RYOU_TAB, PERSONAL_TAB):
            task.tab_clicks.append((x, y))
        return real_click(x, y, **kw)

    task.click_relative = click_relative
    # 真 __init__ 里的交替状态标志（跳过真构造后手动种上）
    task.personal_wait_refresh = False
    task.ryou_may_have_work = False
    task.ryou_detoured = False
    task.ryou_certainly_done = False
    return task


@_requires_ok
class RaidAlternationTest(unittest.TestCase):
    """个人↔寮编排：顺序、页签直切、回退、收尾。"""

    def test_default_order_direct_switch_single_home(self):
        """默认先个人后寮：个人打完不回主页、直接页签切到寮；全程只归主页一次。"""
        task = _fake()
        self.assertTrue(task._raid_alternation())
        self.assertEqual(task.battles, ['personal', 'ryou'])
        self.assertEqual(task.navigations, ['raid'])              # 只做一次整套导航
        self.assertEqual(task.homes, [1])                         # 收尾一次归主页
        self.assertEqual(task.tab_clicks, [RYOU_TAB])             # 阶段间一次直切

    def test_ryou_first_runs_ryou_before_personal(self):
        """《寮突破优先》：每轮先寮后个人；从主页进寮页走整套导航，随后直切个人页签。"""
        task = _fake(config={"Ryou First": True})
        self.assertTrue(task._raid_alternation())
        self.assertEqual(task.battles, ['ryou', 'personal'])
        self.assertEqual(task.navigations, ['raid'])
        self.assertEqual(task.tab_clicks, [RYOU_TAB, PERSONAL_TAB])
        self.assertEqual(task.homes, [1])

    def test_direct_switch_falls_back_to_full_nav(self):
        """直切后确认不了页面（页可见性检查失败）：回退整套导航再切页签，不失败。"""
        task = _fake(page_visible=False)
        self.assertTrue(task._raid_alternation())
        self.assertEqual(task.battles, ['personal', 'ryou'])
        self.assertEqual(task.navigations, ['raid', 'raid'])      # 第二次走了整套导航
        self.assertEqual(task.tab_clicks, [RYOU_TAB])
        self.assertEqual(task.homes, [1])

    def test_ryou_tab_verify_reads_attempts(self):
        """直切到寮页签必须读「击败次数」复核：读到了才就地开打。"""
        task = _fake(ryou_attempts=3)
        reads = []
        task._ryou_attempts = lambda: reads.append(1) or 3
        self.assertTrue(task._raid_alternation())
        self.assertGreaterEqual(len(reads), 1)                    # 直切后复核过
        self.assertEqual(task.battles, ['personal', 'ryou'])

    def test_tickets_short_skips_personal_still_visits_ryou(self):
        """票不足：个人阶段不开打，寮阶段照常（页签直切衔接），收尾归主页。"""
        task = _fake(tickets=2, config={"Tickets": 5}, real_pages=('personal',))
        self.assertTrue(task._raid_alternation())
        self.assertEqual(task.battles, ['ryou'])
        self.assertEqual(task.tab_clicks, [RYOU_TAB])
        self.assertEqual(task.homes, [1])

    def test_paused_personal_loops_back_via_tab(self):
        """盘面打空且刷新冷却：个人转寮消耗冷却后，下一轮直切回个人页签续打。"""
        task = _fake(pause_rounds=1)
        self.assertTrue(task._raid_alternation())
        self.assertEqual(task.battles, ['personal', 'ryou', 'personal'])
        self.assertEqual(task.tab_clicks, [RYOU_TAB, PERSONAL_TAB])
        self.assertEqual(task.navigations, ['raid'])
        self.assertEqual(task.homes, [1])

    def test_ryou_zero_attempts_in_limited_window_skips(self):
        """限次时段寮次数为 0：本轮跳过寮（不换预设），个人等冷却时下轮再查寮恢复；
        阶段间依旧页签直切。"""
        task = _fake(ryou_attempts=0, pause_rounds=1, real_pages=('ryou',))
        with mock.patch('src.tasks.RealmRaidTask._in_ryou_limited_window', return_value=True):
            self.assertTrue(task._raid_alternation())
        self.assertEqual(task.battles, ['personal', 'personal'])  # 寮两次都跳过
        self.assertEqual(task.navigations, ['raid'])
        self.assertEqual(task.tab_clicks, [RYOU_TAB, PERSONAL_TAB, RYOU_TAB])
        self.assertEqual(task.homes, [1])

    def test_only_personal_never_visits_ryou_tab(self):
        task = _fake(config={"RyouToppa": False})
        self.assertTrue(task._raid_alternation())
        self.assertEqual(task.battles, ['personal'])
        self.assertEqual(task.tab_clicks, [])
        self.assertEqual(task.homes, [1])

    def test_only_ryou_skips_personal(self):
        task = _fake(config={"RealmRaid": False})
        self.assertTrue(task._raid_alternation())
        self.assertEqual(task.battles, ['ryou'])
        self.assertEqual(task.navigations, ['raid'])              # 从主页整套进寮页
        self.assertEqual(task.tab_clicks, [RYOU_TAB])
        self.assertEqual(task.homes, [1])

    def test_guard_cap_ends_with_home(self):
        """交替守卫 5 轮打满：个人一直冷却、寮一直零次数——照旧收尾归主页，不死循环。"""
        task = _fake(ryou_attempts=0, pause_rounds=99, real_pages=('ryou',))
        with mock.patch('src.tasks.RealmRaidTask._in_ryou_limited_window', return_value=True):
            self.assertTrue(task._raid_alternation())
        self.assertEqual(len(task.battles), 5)                    # 守卫上限
        self.assertEqual(task.battles, ['personal'] * 5)
        self.assertEqual(task.homes, [1])


@_requires_ok
class RaidLineupTest(unittest.TestCase):
    def task(self, **kwargs):
        return _fake(config={'Preset Enable': True, 'Team Name': '突破', 'Raid Level': 0,
                             **kwargs.pop('config', {})}, real_pages=('personal', 'ryou'), **kwargs)

    @staticmethod
    def personal_board(task, broken):
        slots = product((.28, .48, .67), (.30, .56, .82))
        task.features = [(x, y, 'Real_Raid_Finish') for i, (y, x) in enumerate(slots, 1) if i in broken]

    def test_personal_retries_unconfirmed_lock_then_reuses_it(self):
        task = self.task()
        task.trigger_count = 3
        task.features = [(0.8, 0.6, 'RealmRaid_Attack')]
        task._raid_cap_hit = mock.Mock(return_value=False)
        task.click_green = mock.Mock()
        task.change_auto = mock.Mock()
        task.Lock_team.side_effect = [False, True]
        task._wait_raid_entry = mock.Mock(side_effect=['battle', 'settled', None])
        state = _RaidSessionState(attack_num=5, team_ready=True)
        for target in (3, 4, 5):
            self.assertEqual(task._enter_raid_target(state, target, 0.6, 0.7), 'entered')
        self.assertEqual(task.Lock_team.call_args_list, [mock.call((0.50, 0.70, 0.70, 0.90), confirm=2)] * 2)
        task._apply_raid_team.assert_called_once()
        task.click_green.assert_called_once()
        task.change_auto.assert_not_called()

    def test_changing_the_personal_preset_requires_lock_confirmation(self):
        task = self.task(config={'Team Name': ''})
        del task._apply_raid_team
        task._prepare_personal_lineup()
        task.config['Team Name'] = '突破'
        task.texts = [(0.66, 0.42, '突破'), (0.74, 0.73, '出战')]

        def close_panel(kind, name):
            if (kind, name) == ('ocr', '出战'):
                task.texts.clear()

        task.on_click = close_panel
        task._prepare_personal_lineup()
        task._prepare_personal_lineup()
        self.assertEqual(task.clicks, [('box', '突破'), ('ocr', '出战')])
        self.assertEqual(task.Lock_team.call_count, 2)

    def test_guild_reentry_requires_lock_confirmation(self):
        task = self.task()
        del task.RealmRaid_page
        task.into_explore = mock.Mock()
        task.features = [(0.8, 0.6, 'RealmRaid_Attack')]
        task._wait_raid_entry = mock.Mock(return_value='not_started')
        task._raid_cap_hit = mock.Mock(side_effect=[False, True])
        task._ryou_card_name = lambda _: '对手'
        with mock.patch('src.tasks.RealmRaidTask._in_ryou_limited_window', return_value=False):
            self.assertTrue(task.ryoutoppa_battle())
        self.assertEqual(task.homes, [1])
        task.into_explore.assert_called_once()
        self.assertEqual(task._ryou_lock_state.call_count, 2)
        task._apply_raid_team.assert_called_once()

    def test_returning_from_empty_guild_rechecks_personal_lock(self):
        task = _fake(ryou_attempts=0, pause_rounds=1, real_pages=('ryou',))
        personal_phase = task.realmraid_battle

        def personal(max_attacks=None):
            task._prepare_personal_lineup()
            return personal_phase(max_attacks)

        task.realmraid_battle = personal
        with mock.patch('src.tasks.RealmRaidTask._in_ryou_limited_window', return_value=True):
            self.assertTrue(task._raid_alternation())
        self.assertEqual(task.Lock_team.call_count, 2)
        task._ryou_lock_state.assert_not_called()

    def test_personal_attack_panel_remaining_does_not_count_as_a_fight(self):
        for tickets, result in ((0, 'no_tickets'), (2, 'not_started')):
            with self.subTest(tickets=tickets):
                task = self.task(tickets=tickets)
                task.features = [(0.8, 0.6, 'RealmRaid_Attack')]
                task._raid_cap_hit = mock.Mock(return_value=False)
                task._wait_raid_entry = mock.Mock(return_value='not_started')
                state = _RaidSessionState(attack_num=5, empty_streak=2)
                self.assertEqual(task._enter_raid_target(state, 3, 0.6, 0.7), result)
                self.assertEqual((state.touched, state.empty_streak, state.page_losses), (set(), 2, 0))
                self.assertEqual(task.tab_clicks, [PERSONAL_TAB])

    def test_retreat_waits_for_battle_before_clicking_back(self):
        for page in ('battle', 'settled', 'not_started', None):
            with self.subTest(page=page):
                task = self.task()
                task.features = [(0.8, 0.6, 'RealmRaid_Attack'), (0.03, 0.05, 'Battle_Back'),
                                 (0.5, 0.5, 'Battle_Failure')]
                task.texts = [(0.5, 0.40, '确认退出战斗吗？'), (0.58, 0.61, '确定')]

                def on_click(kind, key):
                    if kind == 'box' and key == '确定':
                        task.texts = []   # 点中确认弹窗消失（消失信号口径）

                task.on_click = on_click
                task._raid_cap_hit = mock.Mock(return_value=False)
                task._wait_raid_entry = mock.Mock(return_value=page)
                task.Find_finish = mock.Mock(return_value=1)
                self.assertEqual(task._raid_retreat_once(0.6, 0.7), page == 'battle')
                self.assertEqual(('feature', 'Battle_Back') in task.clicks, page == 'battle')
                self.assertEqual(('box', '确定') in task.clicks, page == 'battle')
                self.assertEqual(task.Find_finish.call_count, int(page == 'settled'))

    def test_unattackable_personal_target_preserves_the_requested_battle(self):
        task = self.task(tickets=1)
        task._enter_raid_target = mock.Mock(side_effect=['not_started', 'entered'])

        def settle(state, _target):
            state.wins += 1  # 结算桩按获胜记账：1 张票打赢即收工
            return 'done'

        task._settle_raid_battle = mock.Mock(side_effect=settle)
        task._grind_rest = mock.Mock()
        self.assertTrue(task.realmraid_battle(max_attacks=1))
        targets = [call.args[1] for call in task._enter_raid_target.call_args_list]
        self.assertEqual(targets, [1, 2])
        state, target = task._settle_raid_battle.call_args.args
        self.assertEqual(state.unattackable, {1})
        self.assertEqual(target, 2)
        task._grind_rest.assert_called_once_with('结界突破')

    def test_guild_waits_for_confirmed_battle_to_check_auto(self):
        task = self.task(config={'Preset Enable': False})
        task.features = [(0.8, 0.6, 'RealmRaid_Attack')]
        task._raid_cap_hit = mock.Mock(return_value=False)
        task._wait_raid_entry = mock.Mock(side_effect=['settled', None, 'battle', 'battle'])
        task._raid_page_visible = mock.Mock(side_effect=[True] * 4 + [False])
        task._ryou_lock_state.side_effect = [(None, None), ('unlocked', '锁'), ('locked', '锁')]
        task.click = mock.Mock()
        task._grind_rest = mock.Mock()
        task._ryou_card_name = lambda _: '对手'
        task.click_green = mock.Mock()
        task.change_auto = mock.Mock()
        task.Find_finish = mock.Mock(return_value=1)
        with mock.patch('src.tasks.RealmRaidTask._in_ryou_limited_window', return_value=False):
            task.ryoutoppa_battle()
        self.assertEqual(task.Find_finish.call_count, 4)
        task.change_auto.assert_called_once()
        task.click_green.assert_called_once()
        task.click.assert_called_once_with('锁', after_sleep=0.8)
        self.assertEqual(task._ryou_lock_state.call_args_list,
                         [mock.call(), mock.call(), mock.call(time_out=3, wait_for_lock=True)])
        task.Lock_team.assert_not_called()

    def test_guild_attack_panel_remaining_skips_without_recording_a_defeat(self):
        for limited, left, should_reenter, result in ((False, None, True, False), (True, 3, True, False),
                                                     (True, 0, False, True), (True, None, False, False)):
            with self.subTest(limited=limited, left=left):
                task = self.task(config={'Preset Enable': False})
                task.features = [(0.8, 0.6, 'RealmRaid_Attack')]
                task._raid_cap_hit = mock.Mock(return_value=False)
                task._wait_raid_entry = mock.Mock(return_value='not_started')
                task._wait_ryou_attempts = mock.Mock(side_effect=[1, left] if limited else [])
                task._raid_page_visible = mock.Mock(side_effect=[True, False])
                task._ryou_card_name = lambda _: '对手'
                task._ryou_reenter = mock.Mock()
                task.Find_finish = task._ryou_failed_add = mock.Mock(side_effect=AssertionError('未开战'))
                with mock.patch('src.tasks.RealmRaidTask._in_ryou_limited_window', return_value=limited):
                    self.assertEqual(task.ryoutoppa_battle(), result)
                self.assertEqual(bool(task._ryou_reenter.call_count), should_reenter)
                self.assertEqual(task.trigger_count, 1)

    def test_personal_needs_current_tickets_and_positive_budget(self):
        for tickets, minimum, cap in [(0, 0, None), (2, 5, None), (None, 1, None), (10, 1, 0)]:
            with self.subTest(tickets=tickets, minimum=minimum, cap=cap):
                task = self.task(tickets=tickets, config={'Tickets': minimum, 'Raid Level': 58})
                task._board_level_majority = mock.Mock()
                self.assertFalse(task.realmraid_battle(max_attacks=cap))
                task._apply_raid_team.assert_not_called()
                task.Lock_team.assert_not_called()
                task._board_level_majority.assert_not_called()

    def test_empty_personal_board_waits_without_switching(self):
        task = self.task()
        self.personal_board(task, range(1, 10))
        task._try_refresh_board = mock.Mock(return_value=False)
        self.assertTrue(task.realmraid_battle())
        task._try_refresh_board.assert_called_once()
        self.assertTrue(task.personal_wait_refresh)
        task._apply_raid_team.assert_not_called()
        task.Lock_team.assert_not_called()

    def test_personal_retires_and_attacks_with_selected_team(self):
        task = self.task(tickets=1)
        self.personal_board(task, range(1, 9))
        task.features.append((0.8, 0.6, 'RealmRaid_Attack'))
        events = []
        task._apply_raid_team.side_effect = lambda spec, page: events.append(page) or True
        task.Lock_team.side_effect = lambda *_, **kw: events.append('lock') or True
        task._raid_cap_hit = lambda _: False
        task._wait_raid_entry = lambda: 'settled'
        task.Find_finish = lambda *_: events.append('retreat') or 2

        def settle(state, _target):
            state.wins += 1  # 结算桩按获胜记账：1 张票打完即收工
            return events.append('attack') or 'done'

        task._settle_raid_battle = settle
        task._grind_rest = lambda *_: None
        self.assertTrue(task.realmraid_battle())
        self.assertEqual(events, ['personal', 'lock', *['retreat'] * 4, 'attack'])
        task.ryou_certainly_done = False
        task.features = []
        task._ryou_card_name = lambda _: '对手'
        task.click_relative = lambda *_a, **_kw: events.append('card')
        task.wait_click_feature = lambda *_a, **_kw: events.append('attack') or True
        task._raid_cap_hit = lambda _: True
        with mock.patch('src.tasks.RealmRaidTask._in_ryou_limited_window', return_value=False):
            task._ryou_attempts = mock.Mock(side_effect=AssertionError('夜间不查次数'))
            self.assertTrue(task.ryoutoppa_battle())
            self.assertTrue(task.ryoutoppa_battle())
        self.assertEqual(events[-5:], ['ryou', 'card', 'attack', 'card', 'attack'])
        self.assertEqual(task._apply_raid_team.call_count, 2)
        task._ryou_lock_state.assert_called_once_with()

    def test_climbing_can_clear_a_board_with_exactly_enough_tickets(self):
        for won, cap in [(8, None), (0, None), (0, 3)]:
            with self.subTest(won=won, cap=cap):
                task = self.task(tickets=9 - won, config={'Raid Level': 58})
                broken = set(range(1, won + 1))
                self.personal_board(task, broken)
                task._last_level_reads = [57] * 9
                task._board_level_majority = lambda: 57
                task._raid_retreat_once = mock.Mock(side_effect=AssertionError('爬级无需退战'))
                task._enter_raid_target = mock.Mock(return_value='entered')
                task._grind_rest = lambda *_: None

                def win(state, target):
                    self.assertNotIn(target, broken)
                    broken.add(target)
                    state.wins += 1  # 预算按耗票（胜场）结算
                    self.personal_board(task, broken)
                    return 'done'

                task._settle_raid_battle = win
                self.assertTrue(task.realmraid_battle(max_attacks=cap))
                self.assertEqual(len(broken), 9 if cap is None else won + cap)

    def test_losing_does_not_consume_the_ticket_budget(self):
        """战败不耗券：败场不占票数预算，票不打完不收工（旧口径按场数结算会提前收工留票）。"""
        task = self.task(tickets=2)
        outcomes = iter([False, True, True])  # 首场战败，随后两场获胜

        def settle(state, _target):
            if next(outcomes):
                state.wins += 1  # 获胜才耗券；战败只跳过不占预算
            return 'done'

        task._enter_raid_target = mock.Mock(return_value='entered')
        task._settle_raid_battle = mock.Mock(side_effect=settle)
        task._grind_rest = mock.Mock()
        self.assertTrue(task.realmraid_battle())
        self.assertEqual(task._enter_raid_target.call_count, 3)   # 败场之后继续打到票用完
        self.assertEqual(task._settle_raid_battle.call_count, 3)
        self.assertEqual(task._grind_rest.call_count, 3)

    def test_downgrade_applies_before_first_retreat(self):
        task = self.task(config={'Raid Level': 58})
        task._board_level_majority = mock.Mock(side_effect=[59, 58])
        task.features = [(0.8, 0.6, 'RealmRaid_Attack')]
        events = []
        task._apply_raid_team.side_effect = lambda *_: events.append('team') or True
        task.Lock_team.side_effect = lambda *_, **kw: events.append('lock') or True
        task._raid_cap_hit = lambda _: False
        task._wait_raid_entry = lambda: 'settled'
        task.Find_finish = lambda *_: events.append('retreat') or 2
        task._try_refresh_board = lambda *_a, **_kw: events.append('refresh') or True
        self.assertIsNotNone(task._init_raid_session(1))
        self.assertEqual(events, ['team', 'lock', *['retreat'] * 9, 'refresh'])

    def test_transient_missing_stamps_do_not_trigger_downgrade(self):
        task = self.task(config={'Raid Level': 58})
        task._scan_personal_broken = mock.Mock(side_effect=[set(), {3}])
        task._run_personal_level_check = mock.Mock()
        state = _RaidSessionState(attack_num=1, saw_broken=True)
        self.assertEqual(task._sync_board_state(state), ({3}, set()))
        task._run_personal_level_check.assert_not_called()

    def test_ryou_skips_before_preset_or_lock(self):
        for remaining, marked, lost in [(0, set(), set()), (None, set(), set()),
                                        (6, set(range(1, 9)), set()), (4, {1}, {'对手'})]:
            with self.subTest(remaining=remaining, marked=marked, lost=lost):
                task = self.task(ryou_attempts=remaining)
                task._failed_marks = lambda *_: marked
                task._ryou_card_name = lambda _: '对手'
                task._ryou_failed_today = lambda: lost
                with mock.patch('src.tasks.RealmRaidTask._in_ryou_limited_window', return_value=True):
                    task.ryoutoppa_battle()
                task._apply_raid_team.assert_not_called()
                task._ryou_lock_state.assert_not_called()
                self.assertEqual(task.clicks, [])

    def test_preset_failure_stops_task_before_attacking_or_switching_tabs(self):
        for first in (False, True):
            with self.subTest(ryou_first=first):
                task = self.task(config={'Ryou First': first})
                task._humanize_reset = task.in_home_and_back = task.log_summary = mock.Mock()
                task._back_home_after_task = mock.Mock()
                task._home_visible = mock.Mock(return_value=True)     # 流程已回主页：基类的收尾兜底只看一眼
                task._ryou_card_name = lambda _: '对手'
                task._apply_raid_team.return_value = False
                self.assertFalse(task.run())
                task._apply_raid_team.assert_called_once_with(('name', '突破'), 'ryou' if first else 'personal')
                self.assertEqual(task.clicks, [('rel', RYOU_TAB)] if first else [])
                task._back_home_after_task.assert_called_once()

    def test_recorded_daily_limit_skips_both_pages(self):
        task = self.task()
        task._daily_capped = lambda _: True
        self.assertTrue(task._raid_alternation())
        self.assertEqual(task.navigations, [])
        task._apply_raid_team.assert_not_called()

    def test_daily_limit_discovered_on_first_attack_skips_other_page(self):
        task = self.task()
        capped = set()
        task._daily_capped = capped.__contains__
        task._raid_cap_hit = lambda _: capped.add('突破') or True
        task.features = [(0.55, 0.56, 'RealmRaid_Attack')]
        self.assertTrue(task._raid_alternation())
        self.assertEqual(capped, {'突破'})
        self.assertEqual(task.tab_clicks, [])
        task._apply_raid_team.assert_called_once_with(('name', '突破'), 'personal')


@_requires_ok
class RefreshConfirmDialogTest(unittest.TestCase):
    """刷新确认弹窗门（338 实帧校准）：锚定匹配必须 re.compile——框架 ocr/wait_ocr
    对裸 str 是全等语义，裸 '^确定$' 曾永不命中，弹窗在屏仍报「未见」→带模态切寮
    页签卡死；弃刷新/弹窗未关路径先点「取消」收场，模态不留给切页签。"""

    def _task(self, texts):
        task = type('FakeTask', (FakePrimitives, RealmRaidTask), {'frame': None})()
        task.texts = texts
        task.ryou_may_have_work = False
        task.ryou_detoured = False
        return task

    def test_confirmed_dialog_resets_board(self):
        task = self._task([(0.80, 0.85, '刷新'), (0.55, 0.60, '确定')])
        state = _RaidSessionState(attack_num=0)
        state.dead_targets.add(1)

        def on_click(kind, key):
            if key == '确定':
                task.remove_text('确定')

        task.on_click = on_click
        self.assertTrue(task._try_refresh_board(state))
        self.assertIn(('ocr', '确定'), task.clicks)
        self.assertEqual([c for c in task.clicks if c[1] == '取消'], [])
        self.assertEqual(state.dead_targets, set())   # reset_board 已落地

    def test_late_dialog_cancelled_before_giving_up(self):
        task = self._task([(0.80, 0.85, '刷新'), (0.40, 0.60, '取消')])
        state = _RaidSessionState(attack_num=0)
        state.dead_targets.add(1)
        self.assertFalse(task._try_refresh_board(state))
        self.assertIn(('ocr', '取消'), task.clicks)    # 模态不留给切寮页签
        self.assertEqual(state.dead_targets, {1})      # 未重置盘面

    def test_silent_refresh_gives_up_without_extra_clicks(self):
        task = self._task([(0.80, 0.85, '刷新')])
        self.assertFalse(task._try_refresh_board(_RaidSessionState(attack_num=0)))
        self.assertEqual([c for c in task.clicks if c[0] == 'ocr'], [('ocr', '刷新')])


@_requires_ok
class RaidPageSingleFrameProbeTest(unittest.TestCase):
    """_raid_page_visible(0) 是单帧探测：框架 wait_condition 把 time_out=0 回退成
    10 秒缺省，模板检查必须改走 find_one——探索地图首进不再空烧 10 秒才点突破。"""

    def test_zero_timeout_probes_without_wait_feature(self):
        task = type('FakeTask', (FakePrimitives, RealmRaidTask), {'frame': None})()
        calls = []
        real_find = task.find_one

        def find_one(*a, **k):
            calls.append('find_one')
            return real_find(*a, **k)

        task.find_one = find_one
        task.wait_feature = lambda *a, **k: calls.append('wait_feature') or None
        self.assertFalse(task._raid_page_visible(0))
        self.assertEqual(calls, ['find_one'])
        task.features = [(0.5, 0.1, 'RealmRaid_Feature')]
        calls.clear()
        self.assertTrue(task._raid_page_visible(0))
        self.assertEqual(calls, ['find_one'])

    def test_positive_timeout_still_waits_for_template(self):
        task = type('FakeTask', (FakePrimitives, RealmRaidTask), {'frame': None})()
        calls = []
        task.wait_feature = lambda *a, **k: calls.append('wait_feature') or None
        self.assertFalse(task._raid_page_visible(6))
        self.assertEqual(calls, ['wait_feature'])


@_requires_ok
class RaidTimeoutSettlementTest(unittest.TestCase):
    """Find_finish==3（超时或结算未关闭）先清「点击屏幕继续」残留再重扫破标：
    339 实证残留浮层盖住目标卡「破」角标（胜利误判为败）并吞掉后续点卡（连续未能开战）；
    helper 探测到 tip 才点击，战斗未结束不会误点。"""

    def _task(self):
        task = type('FakeTask', (FakePrimitives, RealmRaidTask), {'frame': None})()
        task.config = {"BattleTime": 15}
        task.count = 1
        return task

    def test_timeout_settlement_dismissed_before_broken_rescan(self):
        task = self._task()
        state = _RaidSessionState(attack_num=1)
        events = []
        task.Find_finish = lambda *a: events.append('find') or 3
        task._dismiss_continue_screens = lambda **k: events.append('dismiss') or True
        task._scan_personal_broken = lambda: events.append('rescan') or {1}
        self.assertEqual(task._settle_raid_battle(state, 1), 'done')
        self.assertEqual(events, ['find', 'dismiss', 'rescan', 'dismiss'])   # 胜利路径补一次廉价探测
        self.assertEqual(state.wins, 1)                                      # 残留清掉后破标可见，按胜利计

    def test_timeout_without_broken_counts_loss_after_dismiss(self):
        task = self._task()
        state = _RaidSessionState(attack_num=1)
        events = []
        task.Find_finish = lambda *a: 3
        task._dismiss_continue_screens = lambda **k: events.append('dismiss') or True
        task._scan_personal_broken = lambda: events.append('rescan') or set()
        self.assertEqual(task._settle_raid_battle(state, 1), 'done')
        self.assertEqual(events, ['dismiss', 'rescan'])
        self.assertEqual((state.wins, state.page_losses), (0, 1))
        self.assertEqual(state.dead_targets, {1})


if __name__ == "__main__":
    unittest.main()
