"""妖气封印任务的桩流程：排队超时重排、二级列翻页选妖灵、房间到点自动开始、接任房主独自开战、
换队失败即停、只接所选妖灵的重新邀请。不启动窗口、不截图、不连接游戏。"""
import unittest
from unittest.mock import Mock, patch

from tests._support import OK_AVAILABLE, requires_ok as _requires_ok

if OK_AVAILABLE:
    from src.tasks.YoukiSealTask import YoukiSealTask
    from tests.test_matched_room import _RoomPrimitives
    from tests.test_team_hub import FakeFrame


def _make_task(**config):
    stub = type("StubExecutor", (), {"scene": None})()
    # frame 用类属性遮蔽框架只读 property（test_team_hub 同款手法）
    task_cls = type("SealFake", (_RoomPrimitives, YoukiSealTask), {"frame": None})
    t = task_cls.__new__(task_cls)
    _RoomPrimitives.__init__(t)
    YoukiSealTask.__init__(t, stub, None)
    t.config = dict(t.default_config)
    t.config.update(config)
    return t


def _courtyard(t):
    """人在庭院（不在房间里）时用得到的几何与判据：没有准备鼓和战斗按钮。"""
    t.frame = FakeFrame()
    t.ready_drum_button = lambda rect=None: None
    t.battle_controls_visible = lambda: False
    return t


def _in_room(t):
    """人在协战房间里的基准态：房间标题。"""
    _courtyard(t)
    t.add_text(0.122, 0.057, '协战队伍')
    return t


@_requires_ok
class YoukiSealConfigTest(unittest.TestCase):
    def test_the_task_offers_only_what_auto_matching_needs(self):
        """只有自动匹配：没有身份、好友、默认邀请和拟人设置；匹配与房间内的等待上限是一个房间寿命。"""
        t = _make_task()
        for key in ("UserStatus", "Friend 1", "Friend 2", "FindMode", "Team Wait", "Default Invite",
                    "Humanize Enable", "Humanize Min", "Humanize Max"):
            self.assertNotIn(key, t.default_config)
        self.assertEqual(t.config_type["Seal Boss"], {"type": "drop_down", "options": list(t.BOSSES)})
        self.assertEqual(t.config_type["Match Wait"], {"min": 30, "max": 600})
        self.assertTrue(t.TEAM_SESSION)
        self.assertTrue(t.PREP_PRESET_SWAP)
        self.assertIsNone(t.LOCK_BOX)
        self.assertEqual((t.MATCH_MEMBER_ROOM_WAIT, t.MATCH_ROOM_READY_WAIT), (336, 336))
        self.assertEqual(t._reinvite_target(), "日和坊")
        # 打完没有默认邀请/默认接受这类弹窗：结算后不陪等
        self.assertEqual(t._settle_prompts(), [])
        t.sweep_prompts = Mock()
        t._after_settle()
        t.sweep_prompts.assert_not_called()


@_requires_ok
class YoukiSealMatchTest(unittest.TestCase):
    def test_a_timed_out_queue_is_cancelled_and_queued_again(self):
        """排队超时：取消匹配再排，连着三次没排到才结束；不是超时的失败（选不中、横幅没出现）直接结束。"""
        t = _make_task()
        outcomes = iter(('timeout', 'timeout', 'room'))
        calls = []

        def auto_match(item, sub_item, wait=None, **kw):
            calls.append((item, sub_item, wait))
            if next(outcomes) == 'timeout':
                t._cancel_match()                  # 真身的超时出口：先记下是超时取消的
                return False
            return True

        t.auto_match = auto_match
        self.assertTrue(t._match_seal_room())
        self.assertEqual(calls, [('妖气封印', '日和坊', 120)] * 3)
        t = _make_task()
        t.auto_match = Mock(side_effect=lambda *a, **kw: (t._cancel_match(), False)[1])
        self.assertFalse(t._match_seal_room())
        self.assertEqual(t.auto_match.call_count, t.MATCH_ATTEMPTS)
        t = _make_task()
        t.auto_match = Mock(return_value=False)
        self.assertFalse(t._match_seal_room())
        t.auto_match.assert_called_once()

    def _hub(self, *, at_top=True, submenu_open=True):
        """组队大厅：左列「妖气封印」、标题和二级列的两页；点主项展开/收起二级列，点妖灵改标题，
        翻页换两页。返回 (任务, 状态)。"""
        t = _make_task()
        pages = {True: ['全部', '跳跳哥哥', '椒图'], False: ['海坊主', '鬼使黑', '日和坊']}
        state = {'top': at_top, 'open': submenu_open, 'title': '妖气封印'}

        def render():
            subs = [(0.39, 0.30 + 0.1 * i, name) for i, name in enumerate(pages[state['top']])] \
                if state['open'] else []
            t.texts = [(0.2, 0.56, '妖气封印'), (0.41, 0.214, state['title']), *subs]

        def on_click(kind, key):
            if key == '妖气封印':
                state['open'] = not state['open']
            else:
                state['title'] = '妖气封印' + key
            render()

        def swipe(x, y, to_x, to_y, duration):
            state['top'] = to_y > y
            render()

        render()
        t.on_click = on_click
        t._swipe = Mock(side_effect=swipe)
        return t, state

    def test_a_boss_on_the_next_page_is_reached_by_scrolling(self):
        t, state = self._hub(at_top=True)
        self.assertTrue(t.select_target('妖气封印', '日和坊'))
        self.assertEqual(state['title'], '妖气封印日和坊')
        t._swipe.assert_called_once_with(*t.SUB_COL_SWIPE, 0.5)

    def test_a_scrolled_list_returns_to_the_top_first(self):
        t, state = self._hub(at_top=False)
        self.assertTrue(t.select_target('妖气封印', '跳跳哥哥'))
        self.assertEqual(state['title'], '妖气封印跳跳哥哥')
        t._swipe.assert_called_once()
        self.assertGreater(t._swipe.call_args.args[3], t._swipe.call_args.args[1])     # 往回拉

    def test_a_collapsed_submenu_is_opened_before_searching(self):
        t, state = self._hub(submenu_open=False)
        self.assertTrue(t.select_target('妖气封印', '椒图'))
        self.assertEqual(state['title'], '妖气封印椒图')
        self.assertTrue(state['open'])
        t._swipe.assert_not_called()                                                 # 顶上就有，不用翻

    def test_an_unknown_boss_fails_after_reaching_the_bottom(self):
        t, _state = self._hub()
        t.snapshot = Mock()
        self.assertFalse(t.select_target('妖气封印', '不存在'))
        self.assertEqual(t._swipe.call_count, 2)                                     # 翻到第二页，再翻不动
        t.snapshot.assert_called_once()


@_requires_ok
class YoukiSealRoomTest(unittest.TestCase):
    def test_a_member_waits_a_whole_room_lifetime_for_the_host_or_the_auto_start(self):
        """队员视角：房里等的上限是一个房间寿命（没人开战到点会自动开始）；房主视角同样。"""
        t = _in_room(_make_task())
        windows = []

        def waiting(check, time_out=0, **kw):
            windows.append(time_out)
            return None

        t.wait_until = waiting
        self.assertFalse(t._matched_round('room'))
        self.assertEqual(windows, [t.MATCH_MEMBER_ROOM_WAIT])
        t.features.append((0.95, 0.89, 'Challenge_Featrue'))
        windows.clear()
        self.assertFalse(t._matched_round('room'))
        self.assertEqual(windows, [t.MATCH_ROOM_READY_WAIT])

    def test_the_room_turning_into_a_prep_page_counts_as_started(self):
        """房间消失不一定是散房：跟着进了准备页就按已开战接着打，什么都不进才按散房。"""
        t = _make_task()
        t._match_fight_page = Mock(side_effect=[None, 'prep', None, None, None])
        self.assertEqual(t._room_departed(), 'prep')
        self.assertEqual(t._room_departed(), 'disbanded')
        t = _in_room(_make_task())
        t.wait_room_start_clickable = Mock(return_value='prep')
        t._matched_ready_up = Mock(return_value='battle')
        with patch('src.tasks.BaseTeamDungeonTask.BaseTeamDungeonTask._wait_battle_result', lambda self: True):
            self.assertTrue(t._matched_round('room'))
        t._matched_ready_up.assert_called_once_with(t.MATCH_READY_WAIT)

    def test_a_promoted_host_starts_alone_after_a_short_delay(self):
        """接任房主后房里只剩自己：挑战键是金键，过几秒就独自开战；有队友时照旧等上一场的都回房。"""
        t = _in_room(_make_task())
        t.features.append((0.95, 0.89, 'Challenge_Featrue'))
        self.assertIsNone(t.room_challenge_ready(waited=0))
        self.assertIsNone(t.room_challenge_ready(waited=t.ALONE_START_DELAY - 1))
        self.assertIsNotNone(t.room_challenge_ready(waited=t.ALONE_START_DELAY))
        t.add_text(0.50, 0.18, '队友甲')
        self.assertIsNone(t.room_challenge_ready(waited=t.ALONE_START_DELAY))     # 头一拍只记在场人数
        self.assertIsNotNone(t.room_challenge_ready(waited=0))

        clock = [0.0]

        def poll(check, time_out=0, **kw):
            clock[0] += t.ALONE_START_DELAY
            return check()

        t = _in_room(_make_task())
        t.features.append((0.95, 0.89, 'Challenge_Featrue'))
        t.wait_until = poll
        with patch('src.tasks.mixins.team_room.time') as fake:
            fake.monotonic = lambda: clock[0]
            self.assertEqual(t.wait_room_start_clickable(60), 'clickable')

    def test_a_failed_preset_swap_ends_the_task_without_rematching(self):
        """准备页换队失败：退队结束任务，不拿当前阵容开打，也不换个房间再试。"""
        t = _in_room(_make_task(AttackNumber=3))
        t._prep_swap_failed = True
        t._matched_round = Mock(return_value=False)
        match = Mock(return_value=True)
        self.assertFalse(t._matched_room_battle(match=match))
        match.assert_not_called()
        self.assertEqual(t.back_confirm_calls, 1)

    def test_the_reinvite_is_accepted_only_for_the_chosen_boss(self):
        t = _make_task()
        t.features.append((0.10, 0.35, 'Invitation_Confirm'))
        t.add_text(0.26, 0.36, '日和坊')
        t.add_text(0.21, 0.33, '喻礼晚言')
        t._room_title_visible = Mock(return_value=True)
        self.assertEqual(_courtyard(t)._member_room_or_reinvite(), 'room')
        self.assertEqual(t.clicks, [('box', 'Invitation_Confirm')])
        t = _make_task(**{'Seal Boss': '海坊主'})
        t.features.append((0.10, 0.35, 'Invitation_Confirm'))
        t.add_text(0.26, 0.36, '日和坊')
        self.assertIsNone(_courtyard(t)._member_room_or_reinvite())
        self.assertEqual(t.clicks, [])

    def test_the_leaders_reinvite_continues_the_run_and_no_invite_rematches(self):
        """打完一场房间散了：房主的重新邀请写的是所选妖灵就接，回同一个队接着打；等不到再重新匹配。"""
        for card, matches, done in (('日和坊', 0, True), ('海坊主', 1, False)):
            with self.subTest(card=card):
                t = _in_room(_make_task(AttackNumber=2))
                t._lock_team = Mock()
                t._round_host = False
                rounds = []

                def fake_round(page):
                    rounds.append(page)
                    t.remove_text('协战队伍')                    # 打完即散，人回庭院
                    t.features = [(0.5, 0.4, 'Home_Town')]
                    if len(rounds) == 1:                         # 房主的重新邀请
                        t.features.append((0.11, 0.505, 'Invitation_Confirm'))
                        t.add_text(0.26, 0.53, card)
                    return True

                t._matched_round = fake_round
                t.on_click = lambda kind, key: (t.features.clear(), t.add_text(0.122, 0.057, '协战队伍'))
                match = Mock(return_value=False)
                self.assertEqual(bool(t._matched_room_battle(match)), done)
                self.assertEqual(match.call_count, matches)
                self.assertEqual(rounds, ['room', 'room'] if done else ['room'])
                self.assertEqual(t.clicks, [('box', 'Invitation_Confirm')] if done else [])
