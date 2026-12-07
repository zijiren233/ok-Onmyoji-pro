"""匹配房间战斗骨架（MatchedRoomBattleMixin）桩单测。

不启动窗口、不截图、不连接游戏：以年兽任务为宿主（最小配置面，唯一战斗路=匹配骨架），
用可编程 Fake 桩复现素材实测状态（193 协战房间标题 / Challenge_Featrue 挑战钮 /
真蛇同框准备页 / 队友名牌框），断言：房间存活判据、挑战钮缺位=成员跟随（准备页置位
链路标记）、战斗链未开启快速失败不空等单场超时、等队友不到照常开局、主循环轮次推进
与散房收工、退房出口两态。需 ok-script 框架环境运行（缺失时整模块跳过，与 test_smoke
同口径）。
"""
import os
import sys
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from tests._support import OK_AVAILABLE, requires_ok as _requires_ok

if OK_AVAILABLE:
    from unittest.mock import Mock, patch

    from src.tasks.BaseTeamDungeonTask import BaseTeamDungeonTask
    from src.tasks.NianBeastTask import NianBeastTask
    from tests.test_team_hub import FakePrimitives


class _RoomPrimitives(FakePrimitives):
    """补齐骨架需要的任务级原语桩（回主页/退房确认/上锁/切自动）。"""

    def __init__(self):
        super().__init__()
        self.back_confirm_calls = 0
        self.in_home_calls = 0
        self.lock_calls = 0
        self.change_auto_calls = 0

    def change_auto(self, **kw):
        self.change_auto_calls += 1
        return True

    def _lock_team(self, lock=True):
        self.lock_calls += 1

    def _exit_with_back_confirm(self, box):
        self.back_confirm_calls += 1

    def in_home_and_back(self):
        self.in_home_calls += 1
        return True

    def _time_up(self):
        return False


def _make_task(**config):
    stub = type("StubExecutor", (), {"scene": None})()
    # frame 用类属性遮蔽框架只读 property（test_team_hub 同款手法）
    task_cls = type("RoomFake", (_RoomPrimitives, NianBeastTask), {"frame": None})
    t = task_cls.__new__(task_cls)
    _RoomPrimitives.__init__(t)
    NianBeastTask.__init__(t, stub, None)
    t.config = dict(t.default_config)
    t.config.update(config)
    return t


@_requires_ok
class MatchedRoomBattleTest(unittest.TestCase):
    """匹配房间骨架契约（房间同族判据）。"""

    def _room_task(self, in_room=True):
        t = _make_task(AttackNumber=2)
        if in_room:
            t.add_text(0.122, 0.057, "协战队伍")  # 193 房间标题实测同位
        return t

    def test_room_survival_criterion(self):
        """房间存活判据=左上「协战队伍」标题。"""
        t = self._room_task(in_room=True)
        self.assertTrue(t._still_in_room())
        t.remove_text("协战队伍")
        self.assertFalse(t._still_in_room())

    def test_wait_teammate_missing_still_starts(self):
        """等首个队友不到到点后照常尝试开局（匹配队列可能只差自己），不异常不阻塞。"""
        t = self._room_task(in_room=True)
        self.assertIsNone(t._wait_matched_teammate())  # 无队友名牌 OCR → 等待落空

    def test_round_member_follow_ready_only(self):
        """挑战钮缺位=成员跟随：准备页「准备」点中即置位链路标记，切自动后交结算。"""
        t = self._room_task(in_room=True)
        t.features.append((0.91, 0.65, "Trueorochi_Auto_Ready"))
        drum = object()
        t.new_ready_drum_check = Mock(return_value=lambda: drum)
        t.click_box = Mock()
        with patch.object(BaseTeamDungeonTask, "_wait_battle_result", lambda self: True):
            self.assertTrue(t._matched_round())
        self.assertTrue(t._round_entered)
        self.assertNotIn(("feature", "Challenge_Featrue"), t.clicks)  # 成员视角无挑战钮
        t.new_ready_drum_check.assert_called_once_with(rect=t.READY_BOX)
        t.click_box.assert_called_once_with(drum, after_sleep=0.5)
        self.assertIn(("feature", "Trueorochi_Auto_Ready"), t.clicks)
        self.assertGreaterEqual(t.change_auto_calls, 1)

    def test_round_leader_clicks_challenge(self):
        """队长点房间「挑战」后直接开战，跳过准备鼓。"""
        t = self._room_task(in_room=True)
        t.features.append((0.93, 0.83, "Challenge_Featrue"))  # ROOM_CHALLENGE_BOX 内
        t.add_text(0.06, 0.92, "妖术")  # 房主已锁定阵容，点挑战后直接开战
        t.new_ready_drum_check = Mock(return_value=lambda: None)
        with patch.object(BaseTeamDungeonTask, "_wait_battle_result", lambda self: True):
            self.assertTrue(t._matched_round())
        self.assertTrue(t._round_entered)
        self.assertIn(("feature", "Challenge_Featrue"), t.clicks)
        self.assertFalse(any(kind == 'box' for kind, _ in t.clicks))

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
        # 真身 _matched_round 不自带递增（轮次推进由主循环负责），桩同样只记录
        t._matched_round = lambda: rounds.append(t.count) or True
        self.assertTrue(t._matched_room_battle(match=lambda: True))
        self.assertEqual(rounds, [1, 2])
        self.assertEqual(t.in_home_calls, 1)
        self.assertEqual(t.lock_calls, 1)

    def test_room_dissolved_rematches(self):
        """打完一场房间即散：回主页重新匹配继续下一场（散房不再收工）。"""
        t = self._room_task(in_room=True)
        t.config["AttackNumber"] = 0  # 不限次数
        rounds = []
        matches = []

        def fake_round():
            rounds.append(t.count)
            t.remove_text("协战队伍")  # 本场打完房间即散
            return True

        def fake_match():
            matches.append(1)
            if len(matches) >= 2:
                return False   # 第二次重配开始失败，收场（避免桩无限循环）
            t.add_text(0.122, 0.057, "协战队伍")  # 重配进房
            return True

        t._matched_round = fake_round
        self.assertFalse(t._matched_room_battle(match=fake_match))
        self.assertEqual(rounds, [1, 2])          # 散房重配后打了第二场
        self.assertEqual(len(matches), 2)         # 重配一次（重配失败才收场）
        self.assertEqual(t.in_home_calls, 2)      # 两次重配尝试前各回主页一次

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

    def test_disband_before_ready_rematches_even_after_challenge_click(self):
        from unittest.mock import Mock

        t = self._room_task()
        t.features.append((0.93, 0.83, "Challenge_Featrue"))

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
        t._matched_ready_up = lambda wait: True
        t._wait_battle_result = lambda: False
        match = Mock()
        self.assertFalse(t._matched_room_battle(match))
        match.assert_not_called()
        self.assertEqual(t.count, 1)

    def test_owner_not_starting_exits_and_rematches(self):
        """房主不开打（单场失败且房间仍在）：退房确认+回主页后重新匹配。"""
        t = self._room_task(in_room=True)
        t.config["AttackNumber"] = 1
        exits = []
        matches = []

        def fake_round():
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


if __name__ == "__main__":
    unittest.main()
