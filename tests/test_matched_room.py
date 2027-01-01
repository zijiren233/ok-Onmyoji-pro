"""匹配房间战斗骨架（MatchedRoomBattleMixin）桩单测。

不启动窗口、不截图、不连接游戏：以年兽任务为宿主（最小配置面，唯一战斗路=匹配骨架；
散房后不等重新邀请，_ReinviteHost 借壳开回邀请给御魂/妖气封印口径的机器用例），
用可编程 Fake 桩复现素材实测状态（193 协战房间标题 / Challenge_Featrue 挑战钮 /
真蛇同框准备页 / 队友名牌框），断言：房间存活判据、空房不点「挑战」而队友位有人才点、
挑战钮缺位=成员跟随（准备页置位链路标记）、战斗链未开启快速失败不空等单场超时、
主循环轮次推进与散房收工、退房出口两态；真实帧回放验证金/灰键与队友位判据（素材库
三人房实帧全是空房，用合成帧回放「队友到齐」）。需 ok-script 框架环境运行（缺失时
整模块跳过，与 test_smoke 同口径）。
"""
import os
import sys
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from tests._support import OK_AVAILABLE, requires_ok as _requires_ok
from tests._vision_frames import VisionFrameTest

if OK_AVAILABLE:
    import numpy as np
    from unittest.mock import Mock, patch

    from src.tasks.BaseTeamDungeonTask import BaseTeamDungeonTask
    from src.tasks.NianBeastTask import NianBeastTask
    from src.tasks.TrueOrochiTask import TrueOrochiTask
    from tests.test_team_hub import FakeFrame, FakePrimitives


class _RoomPrimitives(FakePrimitives):
    """补齐骨架需要的任务级原语桩（回主页/退房确认/上锁/切自动）。"""

    def __init__(self):
        super().__init__()
        self.back_confirm_calls = 0
        self.in_home_calls = 0
        self.change_auto_calls = 0

    def change_auto(self, **kw):
        self.change_auto_calls += 1
        return True

    def _exit_with_back_confirm(self, box):
        self.back_confirm_calls += 1

    def in_home_and_back(self):
        self.in_home_calls += 1
        return True

    def _time_up(self):
        return False


class _ReinviteHost(NianBeastTask):
    """借年兽壳把散房后的重新邀请开着（年兽/石距已关，御魂/妖气封印口径）：
    重新邀请机器本身的用例挂在这上面验。"""
    MATCH_MEMBER_REINVITE = True

    def _reinvite_target(self):
        """只接年兽的重新邀请（生产年兽已关邀请路，目标核对随壳还原给机器用例）。"""
        return "年兽"


def _make_task(host=NianBeastTask, **config):
    stub = type("StubExecutor", (), {"scene": None})()
    # frame 用类属性遮蔽框架只读 property（test_team_hub 同款手法）
    task_cls = type("RoomFake", (_RoomPrimitives, host), {"frame": None})
    t = task_cls.__new__(task_cls)
    _RoomPrimitives.__init__(t)
    host.__init__(t, stub, None)
    t.config = dict(t.default_config)
    t.config.update(config)
    return t


class GreyFrame:
    """全灰帧（R=G=B）：「挑战」色块读作灰键。"""
    ndim = 3
    shape = (1080, 1920, 3)

    def __init__(self):
        self.data = np.full((1080, 1920, 3), 105, dtype=np.uint8)

    def __getitem__(self, item):
        return self.data[item]


@_requires_ok
class MatchedRoomBattleTest(unittest.TestCase):
    """匹配房间骨架契约（房间同族判据）。"""

    def _room_task(self, in_room=True, host=NianBeastTask):
        t = _make_task(host=host, AttackNumber=2)
        t.count = 1
        if in_room:
            t.add_text(0.122, 0.057, "协战队伍")  # 193 房间标题实测同位
        return t

    def test_room_survival_criterion(self):
        """房间存活判据=左上「协战队伍」标题。"""
        t = self._room_task(in_room=True)
        self.assertTrue(t._still_in_room())
        t.remove_text("协战队伍")
        self.assertFalse(t._still_in_room())

    def test_empty_room_never_clicks_challenge(self):
        """空房不点「挑战」：年兽/御魂/觉醒/石距房空房键是灰的，点了只弹提示。
        接任房主后一直没人进队 → 本轮不开战，交主循环退房重配。"""
        t = self._room_task(in_room=True)
        t.frame = FakeFrame()
        t.features.append((0.93, 0.83, "Challenge_Featrue"))
        t._matched_ready_up = Mock(return_value=False)
        self.assertFalse(t._matched_round())
        self.assertEqual(t.clicks, [])

    def test_teammate_in_room_makes_challenge_clickable(self):
        """队友位有人+挑战键在场=可以开战；只有键没人不行，有人没键（队员视角）也不行。"""
        t = self._room_task(in_room=True)
        t.frame = FakeFrame()
        t.features.append((0.93, 0.83, "Challenge_Featrue"))
        self.assertIsNone(t.room_challenge_ready())
        t.add_text(0.83, 0.18, "队友乙")                     # 队友位 2 有人也行
        self.assertIsNone(t.room_challenge_ready())         # 头一拍只记在场人数
        self.assertIsNotNone(t.room_challenge_ready())
        t.features.clear()                                   # 队员视角没有挑战键
        self.assertIsNone(t.room_challenge_ready())

    def test_host_waits_for_every_teammate_of_the_last_round(self):
        """上一场两个队友一起打：续场回到房间先只回来一个，不点「挑战」；都回了才点。"""
        t = self._room_task(in_room=True)
        t.frame = FakeFrame()
        t.features.append((0.93, 0.83, "Challenge_Featrue"))
        t.add_text(0.50, 0.18, "队友甲")
        t.add_text(0.83, 0.18, "队友乙")
        t.room_challenge_ready()                            # 头一拍只记在场人数
        self.assertIsNotNone(t.room_challenge_ready())       # 第一场：房里两人都在
        t.remove_text("队友乙")                               # 下一场：乙还在结算页没回房
        self.assertIsNone(t.room_challenge_ready())
        self.assertIsNone(t.room_challenge_ready(waited=t.TEAM_RETURN_GRACE - 1))
        t.add_text(0.83, 0.18, "队友乙")
        self.assertIsNotNone(t.room_challenge_ready())       # 都回来了，不必等宽限

    def test_someone_who_never_comes_back_does_not_stall_the_room(self):
        """有人退队不回了：等满宽限期按到场的人开战，之后的续场也按这场的人数等人。"""
        t = self._room_task(in_room=True)
        t.frame = FakeFrame()
        t.features.append((0.93, 0.83, "Challenge_Featrue"))
        t.add_text(0.50, 0.18, "队友甲")
        t.add_text(0.83, 0.18, "队友乙")
        t.room_challenge_ready()
        self.assertIsNotNone(t.room_challenge_ready())
        t.remove_text("队友乙")
        self.assertIsNotNone(t.room_challenge_ready(waited=t.TEAM_RETURN_GRACE))
        self.assertEqual(t._room_team_size, 1)
        self.assertIsNotNone(t.room_challenge_ready())       # 续场不再为乙干等

    def test_first_start_in_a_room_takes_the_headcount_over_two_polls(self):
        """刚当上房主（建好房、接任房主）还没有「上一场的人数」：头一拍只记在场人数，下一拍
        才开战；头一拍漏读了一位，下一拍读到就按两位开战，之后也按两位等人。"""
        t = self._room_task(in_room=True)
        t.frame = FakeFrame()
        t.features.append((0.93, 0.83, "Challenge_Featrue"))
        t.add_text(0.50, 0.18, "队友甲")
        t.add_text(0.83, 0.18, "队友乙")
        self.assertIsNone(t.room_challenge_ready())
        self.assertEqual(t._room_team_size, 2)
        self.assertIsNotNone(t.room_challenge_ready())
        t.remove_text("队友乙")
        self.assertIsNone(t.room_challenge_ready())          # 续场：乙没回房不开战

        t = self._room_task(in_room=True)
        t.frame = FakeFrame()
        t.features.append((0.93, 0.83, "Challenge_Featrue"))
        t.add_text(0.50, 0.18, "队友甲")
        self.assertIsNone(t.room_challenge_ready())
        t.add_text(0.83, 0.18, "队友乙")
        self.assertIsNotNone(t.room_challenge_ready())
        self.assertEqual(t._room_team_size, 2)
        t.remove_text("队友乙")
        self.assertIsNone(t.room_challenge_ready())

    def test_empty_room_is_never_clicked_even_after_the_grace(self):
        """宽限期只放宽「少几个人」，空房照样不点。"""
        t = self._room_task(in_room=True)
        t.frame = FakeFrame()
        t.features.append((0.93, 0.83, "Challenge_Featrue"))
        self.assertIsNone(t.room_challenge_ready(waited=10 * t.TEAM_RETURN_GRACE))

    def test_wait_room_start_clickable_gives_stragglers_the_grace(self):
        """等人回房的轮询：宽限期内人没到齐不点，到齐立刻点；等满宽限按到场的点。"""
        clock, returns_at = [0.0], [None]

        def poll(check, time_out=0, **kw):
            for _ in range(time_out // 10):
                clock[0] += 10
                if clock[0] == returns_at[0]:
                    t.add_text(0.83, 0.18, "队友乙")         # 乙在这一刻回到房间
                if state := check():
                    return state
            return None

        def room():
            task = self._room_task(in_room=True)
            task.frame = FakeFrame()
            task.features.append((0.93, 0.83, "Challenge_Featrue"))
            task.add_text(0.50, 0.18, "队友甲")
            task.add_text(0.83, 0.18, "队友乙")
            task.wait_until = poll
            return task

        with patch("src.tasks.mixins.team_room.time") as fake:
            fake.monotonic = lambda: clock[0]
            t = room()
            self.assertEqual(t.wait_room_start_clickable(20), "clickable")   # 上一场两人一起打
            # 续场乙先没回来：宽限期内不点，第 20 秒到齐才点
            clock[0], returns_at[0] = 0.0, 20
            t.remove_text("队友乙")
            self.assertEqual(t.wait_room_start_clickable(60), "clickable")
            self.assertEqual(clock[0], 20)
            # 乙退队不回：等满宽限期按到场的甲开战
            clock[0], returns_at[0] = 0.0, None
            t.remove_text("队友乙")
            self.assertEqual(t.wait_room_start_clickable(40), "clickable")
            self.assertEqual(clock[0], t.TEAM_RETURN_GRACE)
            # 时限没等满宽限：不点
            clock[0] = 0.0
            t.add_text(0.83, 0.18, "队友乙")
            self.assertEqual(t.wait_room_start_clickable(20), "clickable")
            clock[0] = 0.0
            t.remove_text("队友乙")
            self.assertIsNone(t.wait_room_start_clickable(20))

    def test_task_time_limit_while_waiting_for_teammate_ends_without_starting(self):
        t = self._room_task(in_room=True)
        t._time_up = Mock(side_effect=(False, True, True))
        t.features.append((0.93, 0.83, "Challenge_Featrue"))
        t._exit_matched_room = Mock(return_value=True)
        self.assertTrue(t._matched_room_battle(match=lambda: self.fail("已经在房间")))
        self.assertEqual(t.count - 1, 0)
        self.assertEqual(t.clicks, [])
        t._exit_matched_room.assert_called_once()

    def test_round_member_follow_ready_only(self):
        """挑战钮缺位=成员跟随：房主开战后房间切到准备页，「准备」点中即置位链路标记，
        切自动后交结算。"""
        t = self._room_task(in_room=False)     # 房主已开战，不在房间里了
        t.frame = FakeFrame()
        t.features.append((0.91, 0.65, "Trueorochi_Auto_Ready"))
        drum = object()
        t.new_ready_drum_check = Mock(return_value=lambda: drum)
        t.click_box = Mock(side_effect=lambda box, **_: t.add_text(0.54, 0.97, '妖术') if box is not drum else None)
        with patch.object(BaseTeamDungeonTask, "_wait_battle_result", lambda self: True):
            self.assertTrue(t._matched_round())
        self.assertTrue(t._round_entered)
        self.assertTrue(all(call.args == (t.READY_BOX,) for call in t.new_ready_drum_check.call_args_list))
        self.assertEqual(t.click_box.call_count, 2)
        self.assertIs(t.click_box.call_args_list[0].args[0], drum)
        self.assertEqual(t.click_box.call_args_list[1].args[0].name, 'Trueorochi_Auto_Ready')
        self.assertEqual(t.change_auto_calls, 1)

    def test_round_leader_clicks_challenge(self):
        """房主等人到齐后点房间「挑战」，按钮消失确认进战，直接开战跳过准备鼓。"""
        t = self._room_task(in_room=True)
        t.frame = FakeFrame()
        t.add_text(0.50, 0.17, "队友甲")                    # 队友位 1 有人
        t.features.append((0.93, 0.83, "Challenge_Featrue"))  # ROOM_CHALLENGE_BOX 内
        t.on_click = lambda *_: (t.features.clear(), t.add_text(0.54, 0.97, '妖术'))
        t.new_ready_drum_check = Mock(return_value=lambda: None)
        with patch.object(BaseTeamDungeonTask, "_wait_battle_result", lambda self: True):
            self.assertTrue(t._matched_round())
        self.assertTrue(t._round_entered)
        self.assertEqual(t.clicks, [('box', 'Challenge_Featrue')])

    def test_fast_result_ends_both_room_waits_without_ready_or_auto(self):
        t = self._room_task(in_room=False)
        t.features.append((0.3, 0.2, 'Battle_Success'))
        t.new_ready_drum_check = Mock(return_value=Mock(side_effect=AssertionError('已结算')))

        def single_frame(check, **kwargs):
            state = check()
            self.assertTrue(state, f"超时 {kwargs['time_out']} 秒的等待应在首帧结束")
            return state

        t.wait_until = single_frame
        def close_settlement():
            t.features.clear()
            return True

        with patch.object(BaseTeamDungeonTask, '_wait_battle_result', side_effect=close_settlement):
            self.assertTrue(t._matched_round())
        self.assertEqual(t.change_auto_calls, 0)
        self.assertEqual(t.clicks, [])

    def test_true_orochi_only_waits_for_result_after_confirmed_start(self):
        from tests.test_team_entry_q1 import _make_task

        for state in (False, 'settled', 'battle'):
            with self.subTest(state=state):
                t = _make_task(TrueOrochiTask, UserStatus='队员')
                t._round_entered = True
                t._battle_ready_up = Mock(return_value=state)
                t._prepare_dungeon_round()
                self.assertEqual(t._round_entered, bool(state))
                self.assertEqual(t.change_auto_calls, int(state == 'battle'))

    def test_round_quick_fail_when_nothing_clicked(self):
        """战斗链未开启（挑战/准备都没点到）：快速失败，不空等单场超时（super 不触达）。"""
        t = self._room_task(in_room=True)
        t._round_entered = False
        self.assertFalse(t._wait_battle_result())  # mixin 真身快速失败分支

    def test_ready_up_timeout_fails(self):
        """等准备页/战斗界面到点未现 → 置位失败，本轮按失败处理。"""
        t = self._room_task(in_room=True)
        t.wait_until = lambda condition, **kw: False  # 永不就绪
        self.assertFalse(t._matched_ready_up(t.MATCH_READY_WAIT))

    def test_main_loop_runs_rounds_then_exit(self):
        """房间存活时按 AttackNumber 打满轮次（进房先上锁），最后统一退房回主页一次。"""
        t = self._room_task(in_room=True)
        rounds = []
        t.features += [(0.033, 0.92, 'Lock'), (0.95, 0.89, 'Challenge_Featrue')]   # 已锁的房间、房主视角
        t.Lock_team = Mock(wraps=t.Lock_team)
        # 真身 _matched_round 不自带递增（轮次推进由主循环负责），桩同样只记录
        t._matched_round = lambda page: rounds.append(t.count) or True
        self.assertTrue(t._matched_room_battle(match=lambda: True))
        self.assertEqual(rounds, [1, 2])
        self.assertEqual(t.in_home_calls, 1)
        t.Lock_team.assert_called_once_with(t.LOCK_BOX, lock=True, confirm=2)

    def test_an_alone_host_in_an_empty_room_waits_for_teammates_like_a_host(self):
        """匹配成的房主独自在空房：「挑战」是灰键，但仍是房主视角——按房主的 60 秒等人窗口等，
        到头报「房里一直没人进队」；不当成队员去等房主开战（120 秒，日志还说反）。"""
        t = self._room_task(in_room=True)
        t.frame = GreyFrame()                                     # 全灰帧：键色读作灰键
        t.features.append((0.95, 0.89, "Challenge_Featrue"))      # 键还在：房主视角
        windows, says = [], []

        def waiting(check, time_out=0, **kw):
            windows.append(time_out)
            return None                                           # 等到头没人进队

        t.wait_until = waiting
        t.log_info = lambda msg, **kw: says.append(msg)
        self.assertFalse(t._matched_round())
        self.assertEqual(windows, [t.MATCH_ROOM_READY_WAIT])
        self.assertIn("房里一直没人进队", says)
        self.assertEqual(t.clicks, [])

    def test_first_match_leaves_an_unreadable_lock_alone_and_reads_it_again_next_round(self):
        """刚进房锁图标还认不出：不碰锁，也不记成已确认——下一场开战前再认一次，认出来才锁。"""
        t = self._room_task(in_room=False)
        t.config['AttackNumber'] = 3
        t.features.append((0.95, 0.89, 'Challenge_Featrue'))      # 房主视角
        t.Lock_team = Mock(wraps=t.Lock_team)

        def match():
            t.Lock_team.assert_not_called()
            t.add_text(0.122, 0.057, "协战队伍")
            return True

        def fight(page):
            if t.count == 1:
                t.Lock_team.assert_not_called()                  # 头一场图标没认出来：没碰锁
                t.features.append((0.033, 0.92, 'Lock'))
            return True

        t._matched_round = fight
        self.assertTrue(t._matched_room_battle(match))
        t.Lock_team.assert_called_once_with(t.LOCK_BOX, lock=True, confirm=2)

    def test_first_match_can_land_directly_in_battle_without_a_room_lock(self):
        t = self._room_task(in_room=False)
        t.config['AttackNumber'] = 1
        t.Lock_team = Mock()
        t.frame = FakeFrame()
        t._wait_battle_result = Mock(return_value=True)

        def match():
            t.add_text(0.54, 0.97, '妖术')
            return True

        self.assertTrue(t._matched_room_battle(match))
        t.Lock_team.assert_not_called()
        t._wait_battle_result.assert_called_once()

    def test_room_dissolved_rematches(self):
        """打完一场房间即散：回主页重新匹配继续下一场（散房不再收工）。"""
        t = self._room_task(in_room=True)
        t.config["AttackNumber"] = 0  # 不限次数
        t.features.append((0.033, 0.92, 'Lock'))
        t.Lock_team = Mock(wraps=t.Lock_team)
        rounds = []
        matches = []

        def fake_round(page):
            rounds.append(t.count)
            t.remove_text("协战队伍")  # 本场打完房间即散
            t.features = [(0.5, 0.4, 'Home_Town')]
            return True

        def fake_match():
            matches.append(1)
            if len(matches) >= 2:
                return False   # 第二次重配开始失败，收场（避免桩无限循环）
            t.add_text(0.122, 0.057, "协战队伍")  # 重配进房
            t.features = [(0.033, 0.92, 'Lock')]
            return True

        t._matched_round = fake_round
        self.assertFalse(t._matched_room_battle(match=fake_match))
        self.assertEqual(rounds, [1, 2])          # 散房重配后打了第二场
        self.assertEqual(len(matches), 2)         # 重配一次（重配失败才收场）
        self.assertEqual(t.in_home_calls, 2)      # 两次重配尝试前各回主页一次
        self.assertEqual(t.Lock_team.call_count, 2)

    def test_badge_veto_consume_returns_pass(self):
        """匹配被入场幂等否决（角标置位标记）：消费复位后按完成收工恒 PASS
        （幂等定版；无标记的匹配失败照旧 False，见阴性对照用例）。"""
        t = self._room_task(in_room=False)
        t.config["AttackNumber"] = 1

        def fake_match():
            t._attempts_exhausted = True
            return False

        self.assertTrue(t._matched_room_battle(match=fake_match))
        self.assertFalse(t._attempts_exhausted)
        self.assertEqual(t.in_home_calls, 1)      # 收尾统一回主页一次

    def test_a_matched_member_rematches_directly_when_the_room_disbands(self):
        """匹配进的房本方是队员：年兽/石距一场打完房间就散，匹配房是陌生人根本不会有重新邀请——
        不等也不接邀请条，直接回大厅重新匹配。"""
        for card in ('年兽', '石距'):
            with self.subTest(card=card):
                t = self._room_task(in_room=True)
                t.config["AttackNumber"] = 2
                t.frame = FakeFrame()
                t.ready_drum_button = lambda rect=None: None     # 人在庭院：没有准备鼓
                t.battle_controls_visible = lambda: False
                t._round_host = False                            # 上一场是队员视角
                t._lock_team = Mock()
                rounds = []

                def fake_round(page):
                    rounds.append(page)
                    t.remove_text('协战队伍')                    # 打完即散，人回庭院
                    t.features = [(0.5, 0.4, 'Home_Town')]
                    t.features.append((0.11, 0.505, 'Invitation_Confirm'))   # 条压在屏上也不接
                    t.add_text(0.33, 0.55, card)
                    return True

                t._matched_round = fake_round
                t.on_click = lambda kind, key: self.fail(f'不该点任何东西：{key}')
                match = Mock(return_value=False)
                self.assertFalse(t._matched_room_battle(match))  # 第二轮匹配没成，按散房收尾
                self.assertEqual(match.call_count, 1)
                self.assertEqual(rounds, ['room'])
                self.assertEqual(t.clicks, [])

    def test_a_reinvite_is_still_taken_where_hosts_do_reinvite(self):
        """御魂/妖气封印这类跨区房主打完散队会重新邀请的（MATCH_MEMBER_REINVITE 开着）：邀请条一出
        就点「接受」回同一个队接着打，不退回大厅重新匹配。"""
        t = self._room_task(in_room=True, host=_ReinviteHost)
        t.config["AttackNumber"] = 2
        t.frame = FakeFrame()
        t.ready_drum_button = lambda rect=None: None     # 人在庭院：没有准备鼓
        t.battle_controls_visible = lambda: False
        t._round_host = False                            # 上一场是队员视角
        t._lock_team = Mock()
        rounds = []

        def fake_round(page):
            rounds.append(page)
            t.remove_text('协战队伍')                    # 打完即散，人回庭院
            t.features = [(0.5, 0.4, 'Home_Town')]
            t.features.append((0.11, 0.505, 'Invitation_Confirm'))
            t.add_text(0.33, 0.55, '年兽')
            return True

        t._matched_round = fake_round
        t.on_click = lambda kind, key: (t.features.clear(), t.add_text(0.122, 0.057, '协战队伍'))
        match = Mock(return_value=False)
        self.assertTrue(t._matched_room_battle(match))
        match.assert_not_called()                        # 接到了邀请，没有重新匹配
        self.assertEqual(rounds, ['room', 'room'])
        self.assertEqual(t.clicks, [('box', 'Invitation_Confirm')])

    def test_a_matched_host_who_lost_the_room_rematches_without_waiting_for_an_invite(self):
        """上一场本方是房主：没人会给房主发邀请，散了直接重新匹配，邀请条在也不点。"""
        t = self._room_task(in_room=True)
        t.config["AttackNumber"] = 2
        t.frame = FakeFrame()
        t.ready_drum_button = lambda rect=None: None
        t.battle_controls_visible = lambda: False
        t._round_host = True
        t._lock_team = Mock()
        t.remove_text('协战队伍')
        t.features = [(0.5, 0.4, 'Home_Town'), (0.11, 0.505, 'Invitation_Confirm')]
        t.add_text(0.33, 0.55, '年兽')
        t._matched_round = lambda page: True
        match = Mock(return_value=False)
        self.assertFalse(t._matched_room_battle(match))
        match.assert_called_once()
        self.assertEqual(t.clicks, [])

    # ---------- 等满才来的重新邀请：重新匹配的路上接 ----------

    def _followed_task(self):
        """跟着房主打过一场的任务（挂 _ReinviteHost：散房等重新邀请的口径）：打完即散，人在庭院，
        正要回主页重新匹配。返回 (task, 单场记录)；接邀请时的点击会让房间画出来。"""
        t = self._room_task(in_room=True, host=_ReinviteHost)
        t.config["AttackNumber"] = 2
        t.frame = FakeFrame()
        t.ready_drum_button = lambda rect=None: None
        t.battle_controls_visible = lambda: False
        t._round_host = False                            # 上一场是队员视角
        t._lock_team = Mock()
        t.log_info = Mock()
        t.log_warning = Mock()
        rounds = []

        def fake_round(page):
            rounds.append(page)
            t.remove_text('协战队伍')                    # 打完即散，人回庭院
            t.features = [(0.5, 0.4, 'Home_Town')]
            return True

        t._matched_round = fake_round
        t.on_click = lambda kind, key: (t.features.clear(), t.add_text(0.122, 0.057, '协战队伍'))
        return t, rounds

    @staticmethod
    def show_invite(t, card='年兽'):
        t.features.append((0.11, 0.505, 'Invitation_Confirm'))
        t.add_text(0.33, 0.55, card)

    def test_an_invite_that_comes_after_the_wait_is_taken_on_the_way_back_home(self):
        """等满 20 秒没等到房主的重新邀请，回主页的路上条才弹出来：直接接它回房续打，不去匹配；
        条上写的是别的副本的照旧去匹配。"""
        for card, matches, rounds in (('年兽', 0, ['room', 'room']), ('石距', 1, ['room'])):
            with self.subTest(card=card):
                t, fought = self._followed_task()
                t._member_room_or_reinvite = Mock(return_value=None)        # 等满没等到
                t.in_home_and_back = lambda: self.show_invite(t, card) or True
                match = Mock(return_value=False)
                self.assertEqual(t._matched_room_battle(match), card == '年兽')
                self.assertEqual(match.call_count, matches)
                self.assertEqual(fought, rounds)
                self.assertEqual(t.clicks, [('box', 'Invitation_Confirm')] if card == '年兽' else [])
                self.assertIs(t._round_host, False)                         # 还是跟着房主打

    def test_an_invite_waiting_in_the_lobby_is_taken_before_matching(self):
        """回主页时还没有、进大厅后条已经压在那里（匹配途中每一拍都会问）：接它回房，不再点匹配；
        接到时房主已经开战的，人直接落在准备页，不碰阵容锁，按已开战接手。"""
        for landing in ('room', 'prep'):
            with self.subTest(landing=landing):
                t, fought = self._followed_task()
                t._member_room_or_reinvite = Mock(return_value=None)
                asked = []

                def fake_match():
                    asked.append(t._match_interrupt())      # auto_match 进大厅后问的那一拍
                    self.show_invite(t)
                    asked.append(t._match_interrupt())      # 选好目标后又问的一拍
                    return bool(asked[-1])

                if landing != 'room':
                    # 接到时房主手快、人一进房战就开了：没有房间标题，准备鼓亮着
                    def on_accept(kind, key):
                        t.features.clear()
                        t._match_fight_page = lambda: 'prep'

                    t.on_click = on_accept
                self.assertTrue(t._matched_room_battle(fake_match))
                self.assertEqual(asked, [None, landing])
                self.assertEqual(fought, ['room', landing])
                self.assertEqual(t._lock_team.call_count, 2 if landing == 'room' else 1)
                self.assertIs(t._round_host, False)

    def test_an_invite_that_comes_while_queued_cancels_the_match_first(self):
        """排着队等匹配时房主才邀请：先取消匹配，横幅确认消失了再接。取消不了的、取消后条已经不见了的，
        都不接，照常去匹配。"""
        cases = ((True, '年兽', 'room'), (False, '年兽', None), (True, None, None))
        for confirmed, card_after, expected in cases:
            with self.subTest(confirmed=confirmed, card_after=card_after):
                t, _ = self._followed_task()
                t._late_reinvite = True
                self.show_invite(t)

                def cancel():
                    t._match_cancel_confirmed = confirmed
                    if card_after is None:
                        t.features.clear()                 # 取消匹配的动作把邀请条带走了

                t._cancel_match = Mock(side_effect=cancel)
                self.assertEqual(t._match_interrupt(queued=True), expected)
                t._cancel_match.assert_called_once()
                self.assertEqual(t.clicks, [('box', 'Invitation_Confirm')] if expected else [])
                self.assertFalse(t._late_reinvite)         # 见了条就只接这一次

    def test_an_invite_seen_while_queued_is_moot_if_the_cancel_races_into_a_room(self):
        """排队中见到房主的邀请、取消匹配时却刚好匹配成功：人已经在队里，邀请不接，匹配循环自己认出进了房。"""
        t, _ = self._followed_task()
        t._late_reinvite = True
        self.show_invite(t)
        t._cancel_match = Mock(return_value=True)
        self.assertIsNone(t._match_interrupt(queued=True))
        self.assertEqual(t.clicks, [])

    def test_a_late_invite_that_does_not_land_is_tried_once_and_the_match_goes_on(self):
        """接了邀请却没回到房间（条消失了、房间没画出来）：告警留证，不再留这一眼，照常去匹配。"""
        t, fought = self._followed_task()
        t._member_room_or_reinvite = Mock(return_value=None)
        t.in_home_and_back = lambda: self.show_invite(t) or True
        t.on_click = lambda kind, key: t.features.clear()               # 点了「接受」，房间却没来
        asked = []

        def fake_match():
            asked.append(t._match_interrupt())
            return False

        self.assertFalse(t._matched_room_battle(fake_match))
        self.assertEqual(asked, [None])
        self.assertEqual(t.clicks, [('box', 'Invitation_Confirm')])
        self.assertEqual(t.snapshots, ['重新邀请-没回到房间'])
        t.log_warning.assert_called_once()
        self.assertEqual(fought, ['room'])

    def test_the_watch_is_armed_by_an_empty_wait_and_taken_down_by_a_new_room(self):
        """留这一眼的开关：等满没等到才打开；之后匹配进了新房就收起，下一场散了若还是跟着房主打的才再打开。"""
        t, fought = self._followed_task()
        armed = []
        t._member_room_or_reinvite = Mock(side_effect=lambda: (armed.append(t._late_reinvite), None)[1])

        def fake_match():
            armed.append(t._late_reinvite)              # 去匹配的时候开着
            t.add_text(0.122, 0.057, '协战队伍')        # 匹配进了一间新房
            return True

        self.assertTrue(t._matched_room_battle(fake_match))
        self.assertEqual(armed, [False, True])
        self.assertEqual(fought, ['room', 'rejoin'])
        self.assertEqual(t.clicks, [])

    def test_no_invite_is_taken_once_the_time_limit_is_up(self):
        """挑战时限到了：路上见到房主的邀请也不接（接了就得再打一场），照常收尾。"""
        t, _ = self._followed_task()
        t._late_reinvite = True
        t._time_up = lambda: True
        self.show_invite(t)
        self.assertIsNone(t._match_interrupt())
        self.assertEqual(t.clicks, [])
        self.assertTrue(t._late_reinvite)

    def test_a_fresh_run_matches_at_once_whatever_the_last_run_left_behind(self):
        """任务实例复用时，上一次运行跟着房主打的那场身份还留着：新一轮开头还没打过，第一场靠匹配
        进房，不等重新邀请。"""
        t = self._room_task(in_room=False, host=_ReinviteHost)
        t.config["AttackNumber"] = 1
        t._round_host = False                           # 上一次运行留下的
        t._member_room_or_reinvite = Mock(side_effect=AssertionError("新一轮还没打过，没有人会来重新邀请"))
        t._lock_team = Mock()
        t._matched_round = lambda page: True
        match = Mock(return_value=True)
        self.assertTrue(t._matched_room_battle(match))
        match.assert_called_once()

    def test_disband_before_ready_rematches_even_after_challenge_click(self):
        from unittest.mock import Mock

        t = self._room_task()
        t.features.append((0.93, 0.83, "Challenge_Featrue"))
        t.add_text(0.50, 0.18, "队友甲")                    # 有人进队才会点挑战
        t._click_room_challenge = lambda: True

        def disband(wait):
            t.remove_text('协战队伍')
            t.features.append((0.5, 0.4, 'Home_Town'))
            return False

        t._matched_ready_up = disband
        match = Mock(return_value=False)
        self.assertFalse(t._matched_room_battle(match))
        match.assert_called_once()
        self.assertEqual(t.count, 1)
        self.assertFalse(t._round_entered)
        self.assertEqual(t.change_auto_calls, 0)

    def test_battle_result_timeout_does_not_rematch(self):
        from unittest.mock import Mock

        t = self._room_task()
        t.room_challenge_button = lambda: object()          # 本方是房主，已有人进队
        t.wait_room_start_clickable = lambda wait, **kw: 'clickable'
        t._click_room_challenge = lambda: True
        t._matched_ready_up = lambda wait: 'battle'
        t._wait_battle_result = lambda: False
        match = Mock()
        self.assertFalse(t._matched_room_battle(match))
        match.assert_not_called()
        self.assertEqual(t.count, 1)

    def test_room_that_cannot_be_left_ends_the_task_instead_of_looping(self):
        """没能开战又退不出房间：退房重试，连着几间还在房间里就结束任务，不空转；最后一间人也退出来。"""
        t = self._room_task()
        t.wait_room_start_clickable = lambda wait, **kw: None      # 一直没人进队
        self.assertFalse(t._matched_room_battle(Mock()))
        self.assertEqual(t.back_confirm_calls, t.STUCK_ROOM_ROUNDS)     # 每一间都退了房，包括最后一间
        self.assertEqual(t.in_home_calls, t.STUCK_ROOM_ROUNDS)

    def _on_prep_page(self, t):
        """人停在战斗准备页：右下的「准备」鼓亮着；点了左上返回键鼓就没了——有房间的玩法里
        从准备页退出直接回主页、不会退回房间，所以之后哪一页都没有房间。"""
        t.frame = GreyFrame()
        drum = object()
        t.battle_entry_state = lambda: None
        t._battle_clear_time_visible = lambda: False
        t.ready_drum_button = lambda rect=None: None if t.clicks else drum
        return lambda: [key for kind, key in t.clicks if kind == 'rel']

    @staticmethod
    def _prep_back_taps(taps):
        rect = NianBeastTask.PREP_BACK_RECT
        return [p for p in taps() if rect[0] <= p[0] <= rect[2] and rect[1] <= p[1] <= rect[3]]

    def test_leaving_the_room_from_the_prep_page_goes_straight_home(self):
        """收尾时人停在战斗准备页（等准备页到点、时限或体力在这里收尾）：点左上返回键直接回主页
        （从准备页退出人就出了队），没有房可退，不用再走退队确认。"""
        t = self._room_task(in_room=False)
        taps = self._on_prep_page(t)
        self.assertTrue(t._exit_matched_room())
        self.assertEqual(len(self._prep_back_taps(taps)), 1)
        self.assertEqual(t.back_confirm_calls, 0)
        self.assertEqual(t.in_home_calls, 1)

    def test_a_round_that_fails_on_the_prep_page_leaves_it_before_giving_up(self):
        """开战前停在准备页、等准备页到头也没开成战：先点左上返回键回主页，再按失败收尾。"""
        t = self._room_task(in_room=False)
        taps = self._on_prep_page(t)
        t._lock_team = Mock()
        t._matched_round = lambda page: False
        self.assertFalse(t._matched_room_battle(match=lambda: True))
        self.assertEqual(len(self._prep_back_taps(taps)), 1)
        self.assertEqual(t.back_confirm_calls, 0)

    def test_going_home_from_the_prep_page_presses_its_back_button_first(self):
        """组队玩法回主页（队员体力不支、时限到了都从这里收尾）：人停在战斗准备页时先点左上返回键
        回主页，再走通用的回主页；不在准备页时什么都不点、照旧回主页。"""
        from src.tasks.mixins.team_room import TeamRoomMixin

        class Home:
            def __init__(self):
                self.home_calls = 0

            def Back_Home(self):
                self.home_calls += 1
                return True

        task_cls = type("PrepFake", (_RoomPrimitives, TeamRoomMixin, Home),
                        {"frame": None, "PREP_BACK_RECT": NianBeastTask.PREP_BACK_RECT})
        for on_prep_page in (True, False):
            with self.subTest(on_prep_page=on_prep_page):
                t = task_cls.__new__(task_cls)
                _RoomPrimitives.__init__(t)
                Home.__init__(t)
                if on_prep_page:
                    t.frame = GreyFrame()
                    drum = object()
                    t.battle_entry_state = lambda: None
                    t._battle_clear_time_visible = lambda: False
                    t.ready_drum_button = lambda rect=None: None if t.clicks else drum
                self.assertTrue(t.Back_Home())
                self.assertEqual(t.home_calls, 1)
                self.assertEqual(len(self._prep_back_taps(lambda: [k for kind, k in t.clicks if kind == 'rel'])),
                                 int(on_prep_page))

    def test_a_match_that_lands_on_a_fight_page_fights_on_without_waiting_in_the_room(self):
        """匹配直接落在准备页、战斗或结算里（房主手快，人一进房战就开了）：按已开战接着打——
        不走房间里等人那条路，也不去碰阵容锁；这一场是跟着房主打的那场。"""
        for shown in ('prep', 'battle', 'settled'):
            with self.subTest(shown=shown):
                t = self._room_task(in_room=False)
                t.config['AttackNumber'] = 1
                t.frame = GreyFrame()
                t._lock_team = Mock()
                t.wait_room_start_clickable = Mock(side_effect=AssertionError('已经开战了，不再在房间里等人'))
                rounds = []

                def match():
                    t._match_fight_page = lambda: shown
                    return True

                t._matched_round = lambda page: rounds.append(page) or True
                t._exit_matched_room = lambda: True
                self.assertTrue(t._matched_room_battle(match))
                self.assertEqual(rounds, [shown])
                t._lock_team.assert_not_called()
                t.wait_room_start_clickable.assert_not_called()

    def test_a_fight_page_landing_counts_as_following_the_host(self):
        """没点过「挑战」就被带进战斗或落在准备页：这一场算跟着房主打的那场，之后散了房等他的重新邀请。"""
        t = self._room_task(in_room=False)
        t._matched_ready_up = lambda wait: 'battle'
        t.apply_battle_controls = Mock()
        t._wait_battle_result = lambda: True
        self.assertTrue(t._matched_round('prep'))
        self.assertTrue(t._round_entered)
        self.assertIs(t._round_host, False)

    def test_owner_not_starting_exits_and_rematches(self):
        """房主不开打（单场失败且房间仍在）：退房确认+回主页后重新匹配。"""
        t = self._room_task(in_room=True)
        t.config["AttackNumber"] = 1
        exits = []
        matches = []

        def fake_round(page):
            return False   # 挑战/准备页都没等到=房主未开打

        def fake_exit(box):
            exits.append(1)
            t.remove_text("协战队伍")   # 退房后房间不在

        def fake_match():
            matches.append(1)
            if len(matches) >= 2:
                return False   # 第二次匹配失败收场
            t.add_text(0.122, 0.057, "协战队伍")   # 重配进房
            return True

        t._exit_with_back_confirm = fake_exit
        t._matched_round = fake_round
        self.assertFalse(t._matched_room_battle(match=fake_match))
        self.assertEqual(len(exits), 2)           # 两轮房主不开打各退房一次
        self.assertEqual(len(matches), 2)         # 重配一次
        self.assertEqual(t.in_home_calls, 2)      # 两次退房回主页

    def test_exit_room_when_still_in(self):
        """仍在房间收尾：Back→确认弹窗→回主页。"""
        t = self._room_task(in_room=True)
        self.assertTrue(t._exit_matched_room())
        self.assertEqual(t.back_confirm_calls, 1)
        self.assertEqual(t.in_home_calls, 1)

    def test_exit_room_when_already_home(self):
        """已不在房间（打完即散）：直接回主页，不点退房确认。"""
        t = self._room_task(in_room=False)
        self.assertTrue(t._exit_matched_room())
        self.assertEqual(t.back_confirm_calls, 0)
        self.assertEqual(t.in_home_calls, 1)


@_requires_ok
class RoomChallengeReclickTest(unittest.TestCase):
    """房间「挑战」点击确认与补点：按钮消失（连续 2 轮）=进战；落空补点一次；
    找不到按钮=False 交调用方归因（不再单发后交给 8 秒战斗等待超时）。"""

    def _task(self, with_button=True):
        t = _make_task()
        t.add_text(0.122, 0.057, "协战队伍")
        if with_button:
            t.features.append((0.95, 0.89, "Challenge_Featrue"))
        return t

    @staticmethod
    def _fast_clock():
        class _Clock:
            def __init__(self):
                self.now = 1000.0

            def time(self):
                t = self.now
                self.now += 0.5
                return t

        return _Clock()

    def test_click_confirmed_by_button_disappear(self):
        t = self._task()

        def on_click(kind, key):
            t.features.clear()

        t.on_click = on_click
        with patch("src.tasks.mixins.navigation.time", self._fast_clock()):
            self.assertTrue(t._click_room_challenge())
        self.assertEqual(t.clicks, [("box", "Challenge_Featrue")])

    def test_swallowed_click_is_retried_once(self):
        t = self._task()

        def on_click(kind, key):
            if len(t.clicks) >= 2:
                t.features.clear()

        t.on_click = on_click
        with patch("src.tasks.mixins.navigation.time", self._fast_clock()):
            self.assertTrue(t._click_room_challenge())
        self.assertEqual(t.clicks.count(("box", "Challenge_Featrue")), 2)

    def test_missing_button_reports_false(self):
        t = self._task(with_button=False)
        warns = []
        t.log_warning = lambda *a, **k: warns.append(a[0] if a else "")
        with patch("src.tasks.mixins.navigation.time", self._fast_clock()):
            self.assertFalse(t._click_room_challenge())
        self.assertEqual(t.clicks, [])
        self.assertTrue(any("挑战" in w for w in warns))

    def test_grey_challenge_is_left_alone(self):
        """空房灰键视同没有按钮：不点、报找不到可点的「挑战」。"""
        t = self._task()
        t.frame = GreyFrame()
        with patch("src.tasks.mixins.navigation.time", self._fast_clock()):
            self.assertFalse(t._click_room_challenge())
        self.assertEqual(t.clicks, [])


class MatchedRoomFramesTest(VisionFrameTest):
    def test_room_frames_see_teammates_and_a_clickable_challenge_only_when_present(self):
        """真实帧：三人房空房（御魂 55/161、觉醒 162、石距 193、年兽 160）队友位零文字、
        「挑战」是灰键；合成「队友位 1 有人+金键」后才算可开战。妖气空房 114/191 与
        真蛇空房 331 的键本来就是金的（空着也能开战），但没队友仍不算「等人到齐」。"""
        from src.tasks.AwakeTask import AwakeTask
        from src.tasks.GoldYoukaiTask import GoldYoukaiTask
        from src.tasks.SekijiTask import SekijiTask
        from src.tasks.SoulZonesTask import SoulZonesTask

        for cls, number in ((SoulZonesTask, '55'), (SoulZonesTask, '161'), (AwakeTask, '162'),
                            (SekijiTask, '193'), (NianBeastTask, '160'), (TrueOrochiTask, '331')):
            with self.subTest(task=cls.__name__, frame=number):
                task = self.task(cls)
                self.set_frame(number)
                self.assertEqual(task.room_teammate_count(), 0)
                # 御魂/觉醒/石距/年兽房空房键是灰的（键色先判，不必匹配模板）；真蛇房空着也是
                # 金键（单人由此开战），但没队友仍不算到齐
                self.assertEqual(task.challenge_button_gold(), number == '331')
                self.assertEqual(bool(task.room_challenge_button()), number == '331')
                self.assertIsNone(task.room_challenge_ready())
                self.set_ready_room(number)
                self.assertEqual(task.room_teammate_count(), 1)
                self.assertIsNone(task.room_challenge_ready())     # 头一拍只记在场人数
                self.assertIsNotNone(task.room_challenge_ready())
        for number in ('114', '191'):
            with self.subTest(frame=number):
                task = self.task(GoldYoukaiTask)
                self.set_frame(number)
                self.assertEqual(task.room_teammate_count(), 0)
                self.assertTrue(task.challenge_button_gold())
                self.assertIsNotNone(task.room_challenge_button())  # 金键：妖气空房可点
                self.assertIsNone(task.room_challenge_ready())     # 但没队友不算到齐

    def test_five_person_room_reads_teammates_on_a_full_room(self):
        """五人房满员实帧（仓库内 manual_HubRoom_HostChallengeGold）：四个队友位的等级/昵称
        都读得到，挑战金键可点；点过灰键后的提示帧（manual_HubRoom_ChallengeGrey）仍是灰键。"""
        from pathlib import Path

        from tools.ocr_audit import _load_image

        from src.tasks.GoldYoukaiTask import GoldYoukaiTask

        images = Path(__file__).resolve().parents[1] / 'assets' / 'images'
        task = self.task(GoldYoukaiTask)
        self.set_image(_load_image(str(images / 'manual_HubRoom_HostChallengeGold.png')))
        self.assertEqual(task.room_teammate_count(), 4)
        self.assertTrue(task.challenge_button_gold())
        self.assertIsNone(task.room_challenge_ready())             # 头一拍只记在场人数
        self.assertIsNotNone(task.room_challenge_ready())
        self.set_image(_load_image(str(images / 'manual_HubRoom_ChallengeGrey.png')))
        self.assertFalse(task.challenge_button_gold())
        self.assertIsNone(task.room_challenge_button())
    def test_same_room_reuses_the_lock_and_rematching_confirms_a_new_room(self):
        from src.tasks.SoulZonesTask import SoulZonesTask

        task = self.task(SoulZonesTask)
        task.count = 1
        task.auto_match = Mock(return_value=True)
        task._still_in_room = Mock(wraps=task._still_in_room)
        task.click = Mock(side_effect=lambda box: self.set_frame('161'))
        task.wait_until = lambda check, **_: check()
        self.set_frame('55')
        self.assertTrue(task._lock_team())
        self.assertTrue(task._lock_team())
        task.click.assert_called_once()
        task._still_in_room.assert_called_once()
        self.assertTrue(task._rejoin_matched_room(task.auto_match))
        task.auto_match.assert_called_once_with()
        self.set_frame('55')
        self.assertTrue(task._lock_team())
        self.assertEqual(task.click.call_count, 2)
        self.assertEqual(task._still_in_room.call_count, 2)

    def test_alone_and_room_controls_are_checked_in_their_own_boxes(self):
        from src.tasks.AwakeTask import AwakeTask
        from src.tasks.SekijiTask import SekijiTask

        task = self.task(AwakeTask)
        task.wait_click_ocr = Mock(return_value=True)
        task.click = Mock()
        task.Lock_team = Mock(wraps=task.Lock_team)
        self.set_frame('25c')
        self.assertTrue(task._enter_solo_battle())
        self.assertTrue(task._enter_solo_battle())
        task.Lock_team.assert_called_once_with(task.SOLO_LOCK_BOX, confirm=2)
        self.set_frame('162')
        task.wait_until = lambda check, **_: check() or None      # 回放不轮询：图标在就是现在
        self.assertTrue(task._lock_team())
        self.assertTrue(task._lock_team())
        self.assertEqual(task.Lock_team.call_count, 2)
        task.click.assert_not_called()
        self.assertTrue(task.room_host_view())                    # 空房灰键也是房主视角
        self.set_frame('193')
        stone = self.task(SekijiTask)
        stone.Lock_team = Mock()
        stone._lock_team()
        stone.Lock_team.assert_not_called()

    def test_followup_from_room_through_loading_to_next_fight(self):
        from src.tasks.SekijiTask import SekijiTask
        from src.tasks.SoulZonesTask import SoulZonesTask

        # 御魂自动匹配同样走匹配骨架：55 本就是御魂协战房间（房主视角），
        # 合成为「队友位 1 有人+金键」——匹配进的房本方是房主时要等人到齐才点挑战
        for cls, next_page in ((NianBeastTask, '234'), (SekijiTask, '76'), (NianBeastTask, '66'),
                               (SekijiTask, '65'), (SekijiTask, '67'), (NianBeastTask, '313'),
                               (SoulZonesTask, '234'), (SoulZonesTask, '76'), (SoulZonesTask, '66'),
                               (SoulZonesTask, '67')):
            with self.subTest(task=cls.__name__, next_page=next_page):
                task = self.task(cls)
                task.config['AttackNumber'] = 2
                self.set_ready_room('55')
                task._time_up = task._stamina_recent = lambda: False
                task._lock_team = task._after_settle = Mock()
                task.in_home_and_back = Mock()
                task.change_auto, task.click_green = Mock(), Mock()
                match = Mock(side_effect=AssertionError('转场中不能回庭院重配'))
                taps = []
                tick = 0

                def tap(box, **_):
                    taps.append((task.count, tick, box.name))
                    self.set_frame('76')

                def finish(_):
                    if task.count == 1:
                        self.assertEqual(task.battle_entry_state(), 'battle')
                        self.set_frame('313')
                        return 1
                    if next_page == '65':
                        self.assertTrue(task.find_one('Battle_Failure', threshold=0.9, box=task.B('Battle_Failure')))
                        return 2
                    self.assertEqual(task._match_battle_state(), 'settled' if next_page in ('66', '67') else 'battle')
                    self.set_frame('313')
                    return 1

                def replay(check, **kw):
                    nonlocal tick
                    for tick in range(1, 5):
                        if kw['time_out'] == task.BANNER_GONE_GRACE and tick == 2:
                            self.set_frame(next_page)
                        self.executor.frame = self.executor.frame.copy()
                        if state := check():
                            return state
                    return None

                task.click_box = tap
                task.Find_finish = Mock(side_effect=finish)
                task.wait_until = replay
                won = next_page not in ('65', '313')
                self.assertEqual(task._matched_room_battle(match), won)
                self.assertEqual(task.count - 1, 2 if won else 1)
                self.assertEqual(task.Find_finish.call_count, 1 if next_page == '313' else 2)
                self.assertEqual(task.change_auto.call_count, 1)
                self.assertEqual(task.click_green.call_count, int(next_page in ('234', '76')))
                self.assertEqual(taps[0][2], 'Challenge_Featrue')
                self.assertEqual([when for round_no, when, _ in taps if round_no == 2], [2] if next_page == '234' else [])
                match.assert_not_called()

    def test_residual_victory_cannot_count_as_two_rounds(self):
        from src.tasks.SoulZonesTask import SoulZonesTask

        for cls in (NianBeastTask, SoulZonesTask):
            for page in ('66', '67', '194'):
                with self.subTest(task=cls.__name__, page=page):
                    self.set_frame(page)
                    task = self.task(cls)
                    task._round_entered = True
                    task._stamina_recent = lambda: False
                    task.snapshot = Mock()
                    task.click_rect_random = Mock()
                    task._bump = Mock()
                    task.wait_until = lambda check, **_: check()
                    self.assertFalse(task._wait_battle_result())
                    self.assertTrue(task.click_rect_random.called)
                    task._bump.assert_called_once_with('timeout_fight')

    def test_disband_intercepts_the_ready_wait_on_the_first_home_or_lobby_frame(self):
        for number in ('175', '166'):
            with self.subTest(number=number):
                task = self.task(NianBeastTask)
                self.set_frame(number)

                def check_current(check, **kw):
                    state = check()
                    self.assertTrue(state, f"散房后不应继续等待 {kw['time_out']} 秒")
                    return state

                task.wait_until = check_current
                self.assertEqual(task._matched_ready_up(task.MATCH_READY_WAIT), 'disbanded')


if __name__ == "__main__":
    unittest.main()
