"""队长离开后本方被提成房主：按身份决定继续还是退。

不启动窗口、不截图、不连接游戏：
- 自动匹配（石距/年兽/御魂/妖气封印共用的匹配骨架）：进房时是队员、等人途中被提成房主的，房里有人
  照常替全场开战；房里只剩自己、空房的「挑战」是灰键（开不了战）、房间又是「不公开（仅邀请）」的，
  连等几秒没人就退房重新匹配，不空等到上限；权限是「所有人」或读不到、或者空房的键是金键时照旧等；
  一进房就是房主视角的封闭空房不算卡死（匹配还进得来人），续场里还要先给上一场的队友留满回房宽限；
  建队身份（队长/公开组队）不走这条。接任过房主的之后不再等重新邀请；没打成的那轮也不等
- 队员身份（御魂/觉醒/真蛇共用的 Member_battle 与经验/金币妖怪的）：被提成房主就退队，不代为开战；
  打过按已完成场次收工，一场没打按失败收尾
真实帧：底栏「权限」三种写法的读取、队员视角与房主视角的判别、公开房独自当房主不算卡死、
战斗准备页认得出。需 ok-script 框架环境（缺失整模块跳过）。
"""
import os
import sys
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from tests._support import OK_AVAILABLE, requires_ok as _requires_ok
from tests._vision_frames import VisionFrameTest, requires_local_frames

if OK_AVAILABLE:
    from unittest.mock import Mock, patch

    from src.tasks.GoldYoukaiTask import GoldYoukaiTask
    from src.tasks.SoulZonesTask import SoulZonesTask
    from src.tasks.YoukiSealTask import YoukiSealTask
    from tests.test_matched_room import GreyFrame, _RoomPrimitives
    from tests.test_team_hub import FakeFrame


class _PromoPrimitives(_RoomPrimitives):
    """在房间骨架桩上补一个回主页计数（队员退队收尾用）。"""

    def __init__(self):
        super().__init__()
        self.back_home_calls = 0

    def Back_Home(self, **kw):
        self.back_home_calls += 1
        return True


def _make(cls, **config):
    stub = type("StubExecutor", (), {"scene": None})()
    # frame 用类属性遮蔽框架只读 property（test_team_hub 同款手法）
    task_cls = type("PromoFake", (_PromoPrimitives, cls), {"frame": None})
    t = task_cls.__new__(task_cls)
    _PromoPrimitives.__init__(t)
    cls.__init__(t, stub, None)
    t.config = dict(t.default_config)
    t.config.update(config)
    return t


ROOM_TITLE = (0.122, 0.057, "协战队伍")          # 193 房间标题实测同位
PERMISSION = (0.40, 0.912)                      # 底栏「权限 …」文字中心（实帧 y 0.89-0.93）
CLOSED, OPEN = "权限不公开（仅邀请）", "权限所有人"


def _gold(t):
    """右下「挑战」变金键（御魂房里有了队友才开得了）。"""
    t.frame = FakeFrame()                       # 读不出像素的帧按金键算


def _grey(t):
    """右下「挑战」是灰键（御魂这类房空着时点不了）。"""
    t.frame = GreyFrame()


def _room(t, *, host=True, mates=0, permission=CLOSED, gold=False):
    """协战房间：本方是不是房主、房里有几个队友、底栏权限写的是什么（None=读不到）、挑战键什么色。
    重新摆一间房，上一间留下的东西（右下的键、队友位）都清掉。"""
    _grey(t)
    t.features = []
    t.texts = []
    t.add_text(*ROOM_TITLE)
    if permission:
        t.add_text(*PERMISSION, permission)
    if host:
        t.features.append((0.95, 0.89, "Challenge_Featrue"))
    for i in range(mates):
        t.add_text(0.50 if i == 0 else 0.83, 0.18, f"队友{i}")
    if gold:
        _gold(t)
    return t


def _promote(t, mates=0):
    """房主走了，游戏把本方提成了房主：右下出现房主才有的「挑战」键；mates=此时房里的队友数。"""
    t.features.append((0.95, 0.89, "Challenge_Featrue"))
    for i in range(mates):
        t.add_text(0.50 if i == 0 else 0.83, 0.18, f"队友{i}")
    if mates:
        _gold(t)


class _Clock:
    """让等人按假时钟走：每拍拨 step 秒，到时限就停。on_tick(第几拍) 可以在两拍之间改房间。"""

    def __init__(self, t, step=1.0):
        self.now = 0.0
        self.step = step
        self.ticks = 0
        self.on_tick = None

        def wait_until(check, time_out=0, **kw):
            began = self.now
            for _ in range(2000):
                if self.on_tick:
                    self.on_tick(self.ticks)
                self.ticks += 1
                if state := check():
                    return state
                if self.now - began >= time_out:
                    return None
                self.now += self.step
            return None

        t.wait_until = wait_until

    def __enter__(self):
        self._patch = patch("src.tasks.mixins.team_room.time")
        fake = self._patch.start()
        fake.monotonic = lambda: self.now
        return self

    def __exit__(self, *exc):
        self._patch.stop()


@_requires_ok
class ClosedRoomTest(unittest.TestCase):
    """匹配骨架：接任房主后房里只剩自己、空房的键是灰的、房间不公开。"""

    def test_an_alone_host_in_a_closed_room_gives_up_after_the_grace_instead_of_the_full_wait(self):
        t = _room(_make(SoulZonesTask, UserStatus="自动匹配"))
        with _Clock(t) as clock:
            self.assertEqual(t.wait_room_start_clickable(t.MATCH_ROOM_READY_WAIT, leave_if_closed=True), "leave")
        self.assertGreaterEqual(clock.now, t.CLOSED_ROOM_GRACE)
        self.assertLess(clock.now, t.MATCH_ROOM_READY_WAIT)

    def test_the_grace_lets_a_teammate_who_turns_up_keep_the_room(self):
        """刚接任时队友位可能还没画出来：宽限期内有人进来就不算卡死，键变金色，等人到齐再开战。"""
        t = _room(_make(SoulZonesTask, UserStatus="自动匹配"))

        def teammate(tick):
            if tick == 3:
                t.add_text(0.50, 0.18, "队友甲")
                _gold(t)

        clock = _Clock(t)
        clock.on_tick = teammate
        with clock:
            self.assertEqual(t.wait_room_start_clickable(t.MATCH_ROOM_READY_WAIT, leave_if_closed=True), "clickable")

    def test_a_teammate_who_leaves_restarts_the_grace(self):
        """等的过程中来过人又走了：宽限期从房里没人那一刻重新算，不把之前等的时间凑数。"""
        t = _room(_make(SoulZonesTask, UserStatus="自动匹配"))

        def comes_and_goes(tick):
            if tick == 2:
                t.add_text(0.50, 0.18, "队友甲")
                _gold(t)
            if tick == 3:
                t.remove_text("队友甲")
                _grey(t)

        clock = _Clock(t)
        clock.on_tick = comes_and_goes
        with clock:
            self.assertEqual(t.wait_room_start_clickable(60, leave_if_closed=True), "leave")
        self.assertGreaterEqual(clock.now, 3 + t.CLOSED_ROOM_GRACE)

    def test_an_alone_host_keeps_waiting_while_someone_can_still_come_or_the_room_can_start(self):
        """权限是「所有人」或读不到：路人能进来，照旧等到上限；空房的键是金键：到点游戏会自己开战，也不退。"""
        for permission, gold in ((OPEN, False), (None, False), (CLOSED, True)):
            with self.subTest(permission=permission, gold=gold):
                t = _room(_make(SoulZonesTask, UserStatus="自动匹配"), permission=permission, gold=gold)
                with _Clock(t) as clock:
                    self.assertIsNone(t.wait_room_start_clickable(t.CLOSED_ROOM_GRACE * 3, leave_if_closed=True))
                self.assertGreaterEqual(clock.now, t.CLOSED_ROOM_GRACE * 3)

    def test_a_member_view_is_never_a_closed_room_to_leave(self):
        """还没被提成房主（队员视角没有「挑战」键）时说的仍是「等房主开战」，不走这条。"""
        t = _room(_make(SoulZonesTask, UserStatus="自动匹配"), host=False)
        with _Clock(t) as clock:
            self.assertIsNone(t.wait_room_start_clickable(20, leave_if_closed=True))
        self.assertGreaterEqual(clock.now, 20)

    def test_leader_and_public_room_waits_never_take_the_leave_exit(self):
        """建队身份（队长、公开组队）调用的等人不带这个出口：房间是仅邀请的空房、键是灰的也照旧等到头。"""
        t = _room(_make(SoulZonesTask, UserStatus="公开组队"))
        with _Clock(t) as clock:
            self.assertIsNone(t.wait_room_start_clickable(20))
        self.assertGreaterEqual(clock.now, 20)

    def _fights(self, t):
        """单场流程的替身：点了「挑战」就进战斗、结算成功；人不在房间时没有准备鼓和战斗按钮。"""
        t._click_room_challenge = lambda: True
        t._matched_ready_up = lambda wait: "battle"
        t._wait_battle_result = lambda: True
        t.ready_drum_button = lambda rect=None: None
        t.battle_controls_visible = lambda: False

    def test_leaving_a_closed_room_rematches_and_the_next_room_is_fought(self):
        """匹配进的房进房时是队员：等人途中房主走了、房里没人，接任后连等几秒就退房重新匹配；
        下一间接任时房里有队友，就替全场开战。两间都是被提拔的，才算「接任后卡在封闭空房」。"""
        t = _make(SoulZonesTask, UserStatus="自动匹配", AttackNumber=1)
        _room(t, host=False)                        # 刚匹配进的第一间：进房时还是队员
        t._mark_room_entered()
        rooms = []
        t._lock_team = Mock()
        self._fights(t)

        def match():
            rooms.append(1)
            _room(t, host=False)                     # 新的一间：进房时还是队员
            return True

        def leave(box):
            t.back_confirm_calls += 1
            t.remove_text("协战队伍")

        def host_leaves(_tick):
            # 每间房等人的第一拍房主就走：第一间没人留下，第二间还有一个队友在
            if any(text == "协战队伍" for _, _, text in t.texts) and not t.features:
                _promote(t, mates=len(rooms))

        t._exit_with_back_confirm = leave
        logs = []
        t.log_info = lambda msg, **kw: logs.append(msg)
        clock = _Clock(t)
        clock.on_tick = host_leaves
        with clock:
            self.assertTrue(t._matched_room_battle(match=match))
        self.assertEqual(len(rooms), 1)                             # 只重配了一次，第二间就打成了
        self.assertEqual(t.back_confirm_calls, 2)                   # 封闭空房退一次 + 打完收尾退一次
        self.assertLess(clock.now, t.MATCH_ROOM_READY_WAIT)         # 头一间房没有空等到 60 秒
        self.assertTrue(any("房间不公开，退房重新匹配" in msg for msg in logs))

    def test_a_streak_of_closed_rooms_ends_the_task_after_leaving_the_last_one(self):
        """连着几间房都是接任后的封闭空房：不再来回重配，结束任务；最后一间人也退出来，不留在家里。"""
        t = _make(SoulZonesTask, UserStatus="自动匹配", AttackNumber=1)
        _room(t, host=False)
        t._mark_room_entered()
        t._lock_team = Mock()
        t.ready_drum_button = lambda rect=None: None             # 退房后人在庭院：没有准备鼓
        t.battle_controls_visible = lambda: False
        exits = []

        def leave(box):
            exits.append(1)
            t.remove_text("协战队伍")

        t._exit_with_back_confirm = leave
        warns = []
        t.log_warning = lambda msg, **kw: warns.append(msg)
        clock = _Clock(t)

        def host_leaves(_tick):
            # 每间房等人的第一拍房主就走（进房时读到的还是队员视角）
            if any(text == "协战队伍" for _, _, text in t.texts) and not t.features:
                _promote(t)

        clock.on_tick = host_leaves
        with clock:
            self.assertFalse(t._matched_room_battle(match=lambda: (_room(t, host=False), True)[1]))
        self.assertEqual(len(exits), t.STUCK_ROOM_ROUNDS)           # 每一间都退了房，包括最后一间
        self.assertEqual(t.in_home_calls, t.STUCK_ROOM_ROUNDS)
        self.assertLess(clock.now, t.MATCH_ROOM_READY_WAIT * t.STUCK_ROOM_ROUNDS)
        self.assertTrue(any(f"连续 {t.STUCK_ROOM_ROUNDS} 间房进了却没能开战" in msg for msg in warns))

    def test_a_room_that_was_already_mine_on_entry_waits_for_people_even_if_closed(self):
        """智能匹配也会把人放进不公开的房，一进房就是房主视角：不公开不代表没人来，房里空着、
        键是灰的也不按卡死退房，照旧等到上限；过了「卡死」宽限才匹配进来人也照样开战。"""
        t = _make(SoulZonesTask, UserStatus="自动匹配")
        _room(t)
        t._mark_room_entered()
        self._fights(t)

        def someone_comes(tick):
            if tick == t.CLOSED_ROOM_GRACE + 2:
                t.add_text(0.50, 0.18, "路人甲")
                _gold(t)

        clock = _Clock(t)
        clock.on_tick = someone_comes
        with clock:
            self.assertTrue(t._matched_round())
        self.assertGreaterEqual(clock.now, t.CLOSED_ROOM_GRACE + 2)

    def test_teammates_returning_from_the_settlement_page_get_the_full_grace_first(self):
        """同一间房的续场：进房时还是队员，等人途中房主走了，另一个队友还在结算页——先给满回房
        宽限再谈卡死，队友在这期间回到房间就照常开战；过了宽限还没人才退房。"""
        t = _make(SoulZonesTask, UserStatus="自动匹配")
        _room(t, host=False)
        t._room_fresh = False                       # 这间房首场结算过：是续场
        self._fights(t)

        def host_leaves_and_mate_returns(tick):
            if tick == 0:
                _promote(t)
            if tick == 20:                          # 队友关了结算页回到房间
                t.add_text(0.50, 0.18, "队友甲")
                _gold(t)

        clock = _Clock(t)
        clock.on_tick = host_leaves_and_mate_returns
        with clock:
            self.assertTrue(t._matched_round())

        t = _room(_make(SoulZonesTask, UserStatus="自动匹配"), host=False)
        t._room_fresh = False
        self._fights(t)
        clock = _Clock(t)
        clock.on_tick = lambda tick: _promote(t) if tick == 0 else None
        with clock:
            self.assertFalse(t._matched_round())
        self.assertGreaterEqual(clock.now, t.TEAM_RETURN_GRACE + t.CLOSED_ROOM_GRACE)

    def test_a_member_promoted_to_host_does_not_wait_for_a_reinvite_after_the_fight(self):
        """队员被人提成房主后打的那一场是房主打的：打完散了房不会有人来重新邀请，直接重新匹配。"""
        t = _make(SoulZonesTask, UserStatus="自动匹配", AttackNumber=2)
        _room(t, host=False)
        t._mark_room_entered()
        t._lock_team = Mock()
        self._fights(t)
        t._after_settle = lambda: t.remove_text("协战队伍")         # 打完散了房，人回庭院
        t._wait_matched_landing = lambda: "rejoin"
        t._member_room_or_reinvite = Mock(side_effect=AssertionError("接任过房主的没有谁来重新邀请"))
        match = Mock(return_value=False)
        clock = _Clock(t)
        clock.on_tick = lambda tick: _promote(t, mates=1) if tick == 0 else None
        with clock:
            self.assertFalse(t._matched_room_battle(match))
        match.assert_called_once()
        self.assertIs(t._round_host, True)

    def test_a_round_that_never_fought_does_not_wait_for_a_reinvite(self):
        """队员等到头房主也没开战：这一轮没打成，退房重新匹配，不陪等 20 秒的重新邀请。"""
        t = _make(SoulZonesTask, UserStatus="自动匹配", AttackNumber=2)
        _room(t, host=False)
        t._mark_room_entered()
        t._lock_team = Mock()
        t._member_room_or_reinvite = Mock(side_effect=AssertionError("没打成的轮次没有人会来重新邀请"))
        exits = []

        def leave(box):
            exits.append(1)
            t.remove_text("协战队伍")

        t._exit_with_back_confirm = leave
        with _Clock(t) as clock:
            self.assertFalse(t._matched_room_battle(match=lambda: False))
        self.assertEqual(len(exits), 1)
        self.assertGreaterEqual(clock.now, t.MATCH_READY_WAIT)


@_requires_ok
class PromotedMemberTest(unittest.TestCase):
    """队员身份只跟随：队长走了、本方被提成房主就退队。"""

    def test_a_dungeon_member_promoted_to_host_leaves_without_starting(self):
        """开战前就被提成房主：一场没打，按失败收尾；打过一场再被提成房主：按已完成场次收工。"""
        for fights, done in ((0, False), (1, True)):
            with self.subTest(fights=fights):
                t = _make(SoulZonesTask, UserStatus="队员", AttackNumber=3)
                t._lock_team = Mock()
                t._member_room_or_reinvite = lambda: "room"
                t._wait_battle_result = Mock(return_value=True)
                t._after_settle = Mock()
                starts = []

                def start(observe=None, **kw):
                    starts.append(1)
                    if len(starts) <= fights:
                        return "battle", True                     # 队长照常开战，人已不在房间
                    _room(t)                                        # 队长走了：右下出现了房主的「挑战」
                    return kw["on_unknown"](False), False           # 没开战、没准备鼓

                t.wait_battle_start = start
                logs = []
                t.log_info = lambda msg, **kw: logs.append(msg)
                self.assertEqual(t.Member_battle(), done)
                self.assertEqual(t._wait_battle_result.call_count, fights)
                self.assertEqual(t.clicks, [])                      # 没点「挑战」
                self.assertEqual(t.back_confirm_calls, 1)           # 退了一次队
                self.assertEqual(t.back_home_calls, 1)
                self.assertTrue(any("队长离开了房间" in msg for msg in logs))

    def test_a_dungeon_member_whose_host_stays_keeps_following(self):
        t = _make(SoulZonesTask, UserStatus="队员", AttackNumber=3)
        _room(t, host=False)                                        # 队员视角：没有「挑战」键
        t._lock_team = Mock()
        t.wait_battle_start = lambda observe=None, **kw: (kw["on_unknown"](False), False)
        self.assertFalse(t.Member_battle())                         # 队长一直不开战：照旧等到头按失败
        self.assertEqual(t.back_confirm_calls, 0)

    def test_a_youkai_member_promoted_to_host_leaves_without_starting(self):
        for fights, done in ((0, False), (1, True)):
            with self.subTest(fights=fights):
                t = _make(GoldYoukaiTask, UserStatus="队员", AttackNumber=3)
                t.wait_click_feature = Mock(return_value=True)      # 已接受邀请
                if fights:                                          # 第一场队长照常开战，打完队长走了
                    t.battle_controls_visible = lambda: True
                    t._wait_and_click_settle = lambda rect=None: (_room(t), True)[1]
                else:
                    _room(t)                                        # 还没开战队长就走了
                logs = []
                t.log_info = lambda msg, **kw: logs.append(msg)
                self.assertEqual(t.Member_battle(), done)
                self.assertEqual(t.clicks, [])                      # 没点「挑战」
                self.assertEqual(t.back_home_calls, 1)
                self.assertEqual(t.count, 1 + fights)
                self.assertTrue(any("队长离开了房间" in msg for msg in logs))

    def test_a_youkai_member_whose_host_stays_keeps_following(self):
        t = _make(GoldYoukaiTask, UserStatus="队员", AttackNumber=3)
        _room(t, host=False)                                        # 队员视角：没有「挑战」键
        t.wait_click_feature = Mock(return_value=True)
        warns = []
        t.log_warning = lambda msg, **kw: warns.append(msg)
        self.assertFalse(t.Member_battle())                         # 队长一直不开战：照旧按失败
        self.assertTrue(any("未等到" in msg for msg in warns))
        self.assertEqual(t.back_home_calls, 0)

    def test_a_youkai_matched_host_alone_in_a_room_keeps_waiting_for_the_auto_start(self):
        """经验/金币妖怪的匹配房空着也能开战、到点会自动开始：接任房主后房里没人也不退，照旧等。"""
        t = _room(_make(GoldYoukaiTask, UserStatus="自动匹配"), gold=True)
        with _Clock(t) as clock:
            self.assertIsNone(t._wait_youkai_entry(t.CLOSED_ROOM_GRACE * 3, matched=True))
        self.assertGreaterEqual(clock.now, t.CLOSED_ROOM_GRACE * 3)
        self.assertEqual(t.clicks, [])                              # 空房不点


@requires_local_frames("55", "161", "162", "193", "201", "191", "331", "358", "361", "354")
class RoomPermissionFrameTest(VisionFrameTest):
    """真实帧：底栏「权限」的读法，以及队员房不会被当成「要退的封闭空房」。"""

    CLOSED_FRAMES = ("55", "161", "162", "193", "191", "331", "361")   # 不公开（仅邀请）
    OPEN_FRAMES = ("358",)                                              # 所有人

    def test_the_room_permission_is_read_from_the_footer(self):
        task = self.task(SoulZonesTask)
        for number in self.CLOSED_FRAMES:
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertFalse(task.room_open_to_all())
        self.set_frame("201")                                           # 仅好友和阴阳寮：路人同样进不来
        self.assertFalse(task.room_open_to_all())
        for number in self.OPEN_FRAMES:
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertTrue(task.room_open_to_all())
        self.set_frame("354")                                           # 不在房间里：读不到权限按公开算
        self.assertTrue(task.room_open_to_all())

    def test_only_the_alone_host_of_a_closed_grey_room_is_stuck(self):
        task = self.task(SoulZonesTask)
        clock = [1000.0]
        with patch("src.tasks.mixins.team_room.time") as fake:
            fake.monotonic = lambda: clock[0]
            for number in self.CLOSED_FRAMES:
                self.set_frame(number)
                self.assertEqual(task.room_host_view(), number != "361", number)
                self.assertEqual(task.room_teammate_count(), int(number == "361"), number)
                if number != "361":                                   # 队员视角右下没有这个键，颜色无从谈起
                    self.assertEqual(task.challenge_button_gold(), number in ("191", "331"), number)
            # 361：智能匹配进的御魂房，本方是队员——就算队长不动也不是「自己卡在封闭空房里」
            self.set_frame("361")
            clock[0] += task.CLOSED_ROOM_GRACE * 2
            self.assertFalse(task._alone_in_closed_room())
            # 191 / 331：金币妖怪、真蛇的房空着也是金键，到点会自动开战——不算卡死
            for number in ("191", "331"):
                self.set_frame(number)
                clock[0] += task.CLOSED_ROOM_GRACE * 2
                self.assertFalse(task._alone_in_closed_room(), number)
            # 55：队长走后本方接任的御魂房，房里没人、键是灰的——连等满宽限才算数
            self.set_frame("55")
            clock[0] += task.CLOSED_ROOM_GRACE
            self.assertFalse(task._alone_in_closed_room())
            clock[0] += task.CLOSED_ROOM_GRACE - 1
            self.assertFalse(task._alone_in_closed_room())
            clock[0] += task.CLOSED_ROOM_GRACE
            self.assertTrue(task._alone_in_closed_room())
            # 队友回来一位、键变金色就不再算
            self.set_ready_room("55")
            self.assertFalse(task._alone_in_closed_room())
            # 公开房里独自当房主（合成：妖气封印的房贴上灰键、抹掉队友）：房主、没人、灰键三条都占，
            # 只因权限是「所有人」（匹配还进得来人）才不算卡死——去掉权限这一条，等满宽限就会算
            self.set_alone_host_on_an_open_room(task)
            self.assertTrue(task.room_host_view())
            self.assertEqual(task.room_teammate_count(), 0)
            self.assertFalse(task.challenge_button_gold())
            self.assertTrue(task.room_open_to_all())
            for _ in range(2):                                  # 第一拍起计时，等满宽限再看
                clock[0] += task.CLOSED_ROOM_GRACE
                self.assertFalse(task._alone_in_closed_room())

    def test_promotion_is_the_host_challenge_button_appearing(self):
        task = self.task(SoulZonesTask)
        for number in ("358", "361"):                                   # 队员视角：没有「挑战」键
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertFalse(task.promoted_to_host())
        self.set_frame("55")                                            # 房主视角
        self.assertTrue(task.promoted_to_host())

    def test_one_host_like_frame_is_not_a_promotion(self):
        """连着两拍都看到「挑战」键才算提拔：第一帧像房主、第二帧不像（单帧误认）不算。"""
        task = self.task(SoulZonesTask)
        self.set_frame("55")
        with patch.object(SoulZonesTask, "room_host_view", side_effect=(True, False)):
            self.assertFalse(task.promoted_to_host())
        with patch.object(SoulZonesTask, "room_host_view", return_value=True):
            self.assertTrue(task.promoted_to_host())

    def set_alone_host_on_an_open_room(self, task):
        """公开房里独自当房主：妖气封印的队员房（权限「所有人」），右下换成御魂房的灰「挑战」键，
        队友位 1 的昵称牌抹掉。"""
        from tools.ocr_audit import _load_image
        from tools.tpl_match import find_asset

        from tests._vision_frames import ASSETS, GOLD_CHALLENGE

        self.set_frame("358")
        image = self.executor.frame.copy()
        grey = _load_image(find_asset(ASSETS, "55"))
        x1, y1, x2, y2 = GOLD_CHALLENGE
        image[y1:y2, x1:x2] = grey[y1:y2, x1:x2]
        box = task.box_of_screen(*task.TEAM_SLOT_BOXES[0])
        slot = image[box.y:box.y + box.height, box.x:box.x + box.width]
        slot[:] = slot.reshape(-1, 3).mean(axis=0).astype(slot.dtype)
        self.set_image(image)


@requires_local_frames("359", "375", "55", "358", "360")
class PrepPageFrameTest(VisionFrameTest):
    """战斗准备页认得出：收尾停在准备页时才知道要先点左上返回键回主页。"""

    def test_the_prep_page_is_told_by_its_ready_drum_and_its_back_button_has_no_template(self):
        task = self.task(YoukiSealTask)
        for number, expected in (("359", True), ("375", True), ("55", False), ("358", False), ("360", False)):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertEqual(task._on_prep_page(), expected)
        self.set_frame("359")
        # 左上的返回键点了就回主页，只是没有模板可认（Back 是灯笼罩样式，在这一页只有 0.5 上下），
        # 也没有主页按钮：通用的回主页流程认不出它，才要按固定位置点
        self.assertIsNone(task.find_one('Back', box=task.B('Back'), threshold=0.7))
        self.assertIsNone(task.find_one('Home_Button', box=task.B('Home_Button'), threshold=0.8))


if __name__ == "__main__":
    unittest.main()
