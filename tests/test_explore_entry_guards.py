# -*- coding: utf-8 -*-
"""入口导航守卫单测：
①into_explore 失败后各任务页面导航立即失败返回，不再按目标页坐标点击（统一守卫）；
②入口点击落空时由 click_entry_confirm 补点并以页面锚复核到达（单源口径延伸覆盖）；
③房间/页签/领取位等下游确认门（建队 invitation、寮页签重进、斗技补点、庭院事务复核、探索宝箱领取）。
需要 ok-script 框架环境运行（缺失时整模块跳过）：

    python -m unittest discover tests
"""
import os
import sys
import unittest
from unittest import mock

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from tests._support import OK_AVAILABLE, requires_ok as _requires_ok

if OK_AVAILABLE:
    from src.tasks.mixins import navigation
    from src.tasks.AreaBossTask import AreaBossTask
    from src.tasks.GoryouRealmTask import GoryouRealmTask
    from src.tasks.SecretTask import SecretTask
    from src.tasks.SoulZonesTask import SoulZonesTask
    from src.tasks.SougenbiTask import SougenbiTask
    from src.tasks.TrueOrochiTask import TrueOrochiTask
    from src.tasks.HeroTask import HeroTask
    from src.tasks.DelegationTask import DelegationTask
    from src.tasks.BaseYoukaiTask import BaseYoukaiTask
    from src.tasks.RealmRaidTask import RealmRaidTask
    from src.tasks.BaseTeamDungeonTask import BaseTeamDungeonTask
    from src.tasks.DuelTask import DuelTask
    from src.tasks.CourtyardAffairTask import CourtyardAffairTask
    from src.tasks.ExplorationTask import ExplorationTask
    from tests.test_team_hub import FakeFrame, FakePrimitives


class _Clock:
    """脚本时钟：每次 time() 返回当前值并 +step，替代真实确认窗等待。"""

    def __init__(self, step=0.2, start=1000.0):
        self.now = start
        self.step = step

    def time(self):
        t = self.now
        self.now += self.step
        return t


def _fake(base, **attrs):
    # frame 属性若为任务类只读 property，需在桩类上遮蔽后才能赋值
    task = type('FakeTask', (FakePrimitives, base), {'frame': None})()
    for k, v in attrs.items():
        setattr(task, k, v)
    return task


@_requires_ok
class ExploreEntryGuardTest(unittest.TestCase):
    """into_explore() 失败后：十个任务页面导航立即 False，不再点底栏入口/展开手柄。"""

    def _assert_guarded(self, base, page, prepare=None):
        task = _fake(base)
        task.into_explore = lambda: False
        if prepare:
            prepare(task)
        self.assertFalse(getattr(task, page)(), f"{base.__name__}.{page} 应返回 False")
        self.assertEqual(task.clicks, [], f"{base.__name__}.{page} 进图失败后不得有任何点击")
        self.assertEqual(task.snapshots, [])

    def test_area_boss(self):
        self._assert_guarded(AreaBossTask, 'AreaBoss_page')

    def test_goryou_realm(self):
        self._assert_guarded(GoryouRealmTask, 'GoryouRealm_page')

    def test_secret(self):
        self._assert_guarded(SecretTask, 'secret_page')

    def test_soul_zones(self):
        self._assert_guarded(SoulZonesTask, 'SoulZones_page',
                             prepare=lambda t: setattr(t, '_open_buff_logged', lambda: None))

    def test_sougenbi(self):
        self._assert_guarded(SougenbiTask, 'Sougenbi_page',
                             prepare=lambda t: setattr(t, '_open_buff_logged', lambda: None))

    def test_true_orochi(self):
        self._assert_guarded(TrueOrochiTask, 'dungeon_page',
                             prepare=lambda t: setattr(t, '_open_buff_logged', lambda: None))

    def test_hero(self):
        self._assert_guarded(HeroTask, 'hero_page')

    def test_delegation(self):
        self._assert_guarded(DelegationTask, 'Delegation_page')

    def test_youkai(self):
        self._assert_guarded(BaseYoukaiTask, 'youkai_page')

    def test_realm_raid(self):
        self._assert_guarded(RealmRaidTask, 'RealmRaid_page',
                             prepare=lambda t: setattr(t, 'invalidate_lineup_lock', lambda: None))


@_requires_ok
class AreaBossArrivalGateTest(unittest.TestCase):
    """AreaBoss_page 以筛选按钮可见确认到达：已在页面不点、点击生效直达、被吞补点。"""

    def _task(self):
        task = _fake(AreaBossTask)
        task.into_explore = lambda: True
        task.features = [(0.5, 0.95, 'Exploration_AreaBoss')]
        return task

    def test_already_on_page_skips_click(self):
        task = self._task()
        task.features.append((0.9, 0.08, 'Areaboss_Filter'))
        self.assertTrue(task.AreaBoss_page())
        self.assertEqual(task.clicks, [])

    def test_effective_click_confirms_once(self):
        task = self._task()

        def on_click(kind, key):
            if kind == 'feature':
                task.features.append((0.9, 0.08, 'Areaboss_Filter'))

        task.on_click = on_click
        with mock.patch.object(navigation, 'time', _Clock()):
            self.assertTrue(task.AreaBoss_page())
        self.assertEqual(task.clicks, [('feature', 'Exploration_AreaBoss')])

    def test_entry_never_opens_fails_without_infinite_retry(self):
        task = self._task()
        clock = _Clock(step=0.5)
        with mock.patch.object(navigation, 'time', clock), \
                 mock.patch.object(navigation, 'random',
                                   mock.Mock(uniform=lambda a, b: 0.01)):
            self.assertFalse(task.AreaBoss_page())
        # 补点上限：底栏模板点击 + OCR 兜底点击各至多两次
        self.assertLessEqual(len(task.clicks), 4)


@_requires_ok
class InvitationRoomGateTest(unittest.TestCase):
    """建队 invitation 门禁：未确认「协战队伍」标题不按邀请位盲点。"""

    def test_gate_blocks_without_room_title(self):
        task = _fake(BaseTeamDungeonTask)
        task._invite_targets = lambda: ['好友A']
        self.assertFalse(task.invitation())
        self.assertEqual(task.clicks, [])
        self.assertIn("邀请前未确认协战房间", task.snapshots)

    def test_gate_passes_with_room_title(self):
        task = _fake(BaseTeamDungeonTask)
        task.texts = [(0.05, 0.05, '协战队伍')]
        task._invite_targets = lambda: []
        self.assertTrue(task.invitation())
        self.assertEqual(task.snapshots, [])


@_requires_ok
class RyouReenterTabVerifyTest(unittest.TestCase):
    """寮重进后页签验证：以个人页独有「刷新」按钮的消失为准，落空补点一次。"""

    def test_already_on_ryou_tab_skips_click(self):
        task = _fake(RealmRaidTask)
        task.Back_Home = lambda: None
        task.RealmRaid_page = lambda: True
        self.assertTrue(task._ryou_reenter())
        self.assertEqual(task.clicks, [])

    def test_stuck_on_personal_reclicks_tab_then_reports_failure(self):
        task = _fake(RealmRaidTask)
        task.Back_Home = lambda: None
        task.RealmRaid_page = lambda: True
        task.texts = [(0.8, 0.85, '刷新 4:59')]
        self.assertFalse(task._ryou_reenter())   # 滞留个人页：调用方须结束寮阶段
        tab_clicks = [c for c in task.clicks if c[0] == 'rel' and c[1] == (0.95, 0.6)]
        self.assertEqual(len(tab_clicks), 2)
        self.assertIn("寮页签切换未确认", task.snapshots)

    def test_reenter_navigation_failure_reports_false(self):
        task = _fake(RealmRaidTask)
        task.Back_Home = lambda: None
        task.RealmRaid_page = lambda: False
        self.assertFalse(task._ryou_reenter())
        self.assertEqual(task.clicks, [])
        self.assertIn("寮页重进失败", task.snapshots)


@_requires_ok
class DuelDrumReclickTest(unittest.TestCase):
    """斗技起战鼓补点：自动上阵缺席且鼓位仍读「战/练」时重按一次。"""

    def _task(self, drum_text=None):
        task = _fake(DuelTask)
        task.texts = [(0.935, 0.845, drum_text)] if drum_text else []
        return task

    def test_missed_click_retried_when_drum_still_reads(self):
        task = self._task('练')
        task._start_match_drum()
        drum_clicks = [c for c in task.clicks if c[0] == 'rel' and c[1] == (0.935, 0.845)]
        self.assertEqual(len(drum_clicks), 2)

    def test_no_retry_when_matching_started(self):
        task = self._task()
        task._start_match_drum()
        drum_clicks = [c for c in task.clicks if c[0] == 'rel' and c[1] == (0.935, 0.845)]
        self.assertEqual(len(drum_clicks), 1)


@_requires_ok
class OneKeyExpectFlagTest(unittest.TestCase):
    """庭院事务一键完成：确认弹窗按「确认」或未弹窗时预期全部完成，按「取消」时不预期。"""

    def _task(self):
        task = _fake(CourtyardAffairTask)
        task.config = {"Confirm Dialog": "取消"}
        task.wait_click_feature = lambda *a, **k: True
        task._back_to_affairs_page = lambda: True
        return task

    def test_no_dialog_expects_all_done(self):
        task = self._task()
        self.assertTrue(task._one_key_complete())
        self.assertTrue(task._one_key_expects_all_done)

    def test_cancel_keeps_partial_completion(self):
        task = self._task()
        task.texts = [(0.5, 0.6, '取消')]
        self.assertTrue(task._one_key_complete())
        self.assertFalse(task._one_key_expects_all_done)


@_requires_ok
class ExploreChestClaimTest(unittest.TestCase):
    """探索宝箱领取：以奖励页按钮或宝箱图标消失确认，落空如实返回 False。"""

    def _task(self, chest=True, reward=False):
        task = _fake(ExplorationTask)
        task.frame = FakeFrame()
        texts = []
        if chest:
            texts.append((0.1, 0.9, '宝箱'))
        if reward:
            texts.append((0.5, 0.6, '开心收下'))
        task.texts = texts
        return task

    def test_reward_page_upfront_skips_chest_click(self):
        task = self._task(chest=True, reward=True)
        self.assertTrue(task._claim_explore_chest())
        # 奖励页已在场：不再点宝箱，直接点领奖按钮关闭
        self.assertEqual(task.clicks, [('box', '开心收下')])

    def test_effective_claim_confirms_by_icon_disappear(self):
        task = self._task()

        def on_click(kind, key):
            task.remove_text('宝箱')

        task.on_click = on_click
        with mock.patch.object(navigation, 'time', _Clock()):
            self.assertTrue(task._claim_explore_chest())
        chest_clicks = [c for c in task.clicks if c[1] != (0.2, 0.2)]
        self.assertEqual(len(chest_clicks), 1)

    def test_unresponsive_chest_reports_failure(self):
        task = self._task()
        clock = _Clock(step=0.5)
        with mock.patch.object(navigation, 'time', clock), \
                 mock.patch.object(navigation, 'random',
                                   mock.Mock(uniform=lambda a, b: 0.01)):
            self.assertFalse(task._claim_explore_chest())


@_requires_ok
class ExploreSweepDirectionTest(unittest.TestCase):
    """找怪滑动每 5 次反转一次方向：单向扫到地图边缘会被 rubber band 卡死，
    目标在另一侧时永无出手机会（曾空扫 255 次直到章节预算耗尽）。"""

    def test_sweep_reverses_every_five_swipes(self):
        task = _fake(ExplorationTask)
        task._swipe = mock.Mock()
        for _ in range(12):
            task._sweep_swipe()
        dirs = [(c.args[0], c.args[2]) for c in task._swipe.call_args_list]
        self.assertEqual(dirs[:5], [(0.82, 0.28)] * 5)    # 起始右→左
        self.assertEqual(dirs[5:10], [(0.28, 0.82)] * 5)  # 反转左→右
        self.assertEqual(dirs[10:], [(0.82, 0.28)] * 2)   # 再反转

    def test_sweep_counter_resets_per_chapter(self):
        task = _fake(ExplorationTask)
        task._sweep_swipes = 7
        task.wait_until = mock.Mock(return_value='done')
        task._fight_chapter()
        self.assertEqual(task._sweep_swipes, 0)

    def test_find_target_dry_spell_ends_chapter_in_two_minutes(self):
        """扫描连续 120 秒无目标即放弃本阶段（返回 failed → 调用方回主页重开），
        不再空扫到整体预算耗尽。"""
        task = _fake(ExplorationTask)
        task._swipe = mock.Mock()
        task._explore_limit_reached = lambda by_laps: False
        task._explore_scan = lambda: None
        task.find_one = lambda *a, **kw: None
        task.ocr = lambda **kw: []
        task._explore_battle_once = lambda *a, **kw: None
        clock = {'now': 0.0}

        def fake_monotonic():
            clock['now'] += 30.0
            return clock['now']

        captured = {}

        def fake_wait_until(fn, **kw):
            captured['advance'] = fn
            return 'done'

        task.wait_until = fake_wait_until
        task._fight_chapter()
        advance = captured['advance']
        with mock.patch('src.tasks.ExplorationTask.time.monotonic',
                        side_effect=fake_monotonic):
            results = [advance() for _ in range(8)]
        self.assertEqual([r for r in results[:7]], [None] * 7)   # 前 3 轮盲点怪 + 4 轮干等
        self.assertEqual(results[7], 'failed')                    # 干等满 120 秒

    def test_find_target_resets_dry_spell(self):
        """干等期间扫到目标即重置计时，不会累积旧账。"""
        task = _fake(ExplorationTask)
        task._swipe = mock.Mock()
        task._explore_limit_reached = lambda by_laps: False
        task.find_one = lambda *a, **kw: None
        task.ocr = lambda **kw: []
        task._explore_battle_once = lambda *a, **kw: None
        clock = {'now': 0.0}

        def fake_monotonic():
            clock['now'] += 60.0
            return clock['now']

        captured = {}

        def fake_wait_until(fn, **kw):
            captured['advance'] = fn
            return 'done'

        task.wait_until = fake_wait_until
        task._fight_chapter()
        advance = captured['advance']
        with mock.patch('src.tasks.ExplorationTask.time.monotonic',
                        side_effect=fake_monotonic):
            for _ in range(4):        # 3 轮盲点怪 + 1 轮干等（起表 60）
                advance()
            task._explore_scan = lambda: 'monster'   # 扫到目标，重置干等计时
            self.assertIsNone(advance())
            task._explore_scan = lambda: None
            self.assertIsNone(advance())              # 重置后重新起表
            self.assertIsNone(advance())              # 干等 60s 未到判据
            self.assertEqual(advance(), 'failed')     # 干等满 120s 触发


@_requires_ok
class LodgeEntryFallbackTest(unittest.TestCase):
    """底栏「阴阳寮」换肤（336 实帧：模板 @0.7 失配、文案不变）：
    enter_lodge 同帧 mask 模板+文案双识别，命中即点并返回 True，双落空返回 False。"""

    def test_falls_back_to_dock_text_then_template_priority(self):
        task = _fake(ExplorationTask)
        task.texts = [(0.428, 0.913, '阴阳寮')]
        self.assertTrue(task.enter_lodge())
        self.assertEqual(task.clicks, [('box', '阴阳寮')])
        task = _fake(ExplorationTask, features=[(0.45, 0.88, 'YinYang_Lodge')])
        self.assertTrue(task.enter_lodge())
        self.assertEqual(task.clicks, [('box', 'YinYang_Lodge')])
        task = _fake(ExplorationTask)
        self.assertFalse(task.enter_lodge())
        self.assertEqual(task.clicks, [])

    def test_reset_shares_lodge_dual_detection(self):
        """reset（视角偏位恢复）此前是裸模板 0.7 单识别，换肤底栏下裸 CCOEFF
        随光照波动持续失配致探索收尾死循环——必须与 enter_lodge 同源双识别。"""
        task = _fake(ExplorationTask)
        task.texts = [(0.428, 0.913, '阴阳寮')]
        task.features = [(0.5, 0.5, 'Home_Button')]
        task._home_visible = lambda: True
        self.assertTrue(task.reset())
        self.assertEqual(task.clicks, [('box', '阴阳寮'), ('feature', 'Home_Button')])
        task = _fake(ExplorationTask)
        self.assertFalse(task.reset())
        self.assertEqual(task.clicks, [])


if __name__ == '__main__':
    unittest.main()
