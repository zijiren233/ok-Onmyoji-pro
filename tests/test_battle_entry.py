"""战斗入口单测：change_auto 胜利探针 + 探索进战确认（基类 click_entry_confirm 单源）。

- change_auto 每轮先探 Battle_Success：检测窗内战斗已打完（横幅顶掉底栏）时
  跳过 OCR 立即收工，不再白烧 5s 超时窗（速通队反馈）。
- _explore_battle_once / _explore_final_battle 的进战确认收编基类
  click_entry_confirm 反向口径：按钮连续 gone_rounds（默认 2）轮不再出现才算
  进入，0.3-0.4s 随机间隔轮询，被吞补点一次。
需 ok-script 框架环境运行（缺失时整模块跳过）：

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
    import src.tasks.BaseBattleTask as base_battle_module
    import src.tasks.ExplorationTask as exploration_module
    from src.tasks.mixins import navigation
    from src.tasks.BaseBattleTask import BaseBattleTask
    from src.tasks.ExplorationTask import ExplorationTask
    from tests.test_team_hub import FakeFrame, FakePrimitives


class _Box:
    def __init__(self, name='Exploration_Battle', x=800, y=500, width=60, height=60):
        self.name = name
        self.x, self.y = x, y
        self.width, self.height = width, height


class _Clock:
    """脚本时钟：每次 time() 返回当前值并 +step，替代真实确认窗等待。
    helper 每轮轮询消耗 1 步（2s 窗=10 轮），窗界行为确定可断言。"""

    def __init__(self, step=0.2, start=1000.0):
        self.now = start
        self.step = step

    def time(self):
        t = self.now
        self.now += self.step
        return t


@_requires_ok
class ChangeAutoVictoryTest(unittest.TestCase):
    """胜利探针：横幅在场即跳过 OCR 立即收工；正常路径不受影响。"""

    def _task(self, features, texts):
        # 框架 Task.frame 只读 property：子类用普通类属性遮蔽；
        # green_rects 同理补类属性供 GreenNum 钳制逻辑取长度
        class FakeBattle(FakePrimitives, BaseBattleTask):
            frame = None
            green_rects = []

        task = FakeBattle()
        task.frame = object()
        task.config = {"Green Enable": 0}   # GreenNum=0，跳过绿标分支
        task.features = list(features)
        task.texts = list(texts)
        # FakePrimitives 无 click；框架真 click 处理不了 FakeBox，换记录器并转发 on_click
        def _click(*a, **k):
            task.clicks.append(('click', getattr(a[0], 'name', '')))
            if task.on_click:
                task.on_click('click', a[0])

        task.click = _click
        task._coop_gate = mock.Mock()
        return task

    def test_victory_during_window_skips_detection(self):
        """检测窗内战斗已打完（横幅在场）：立即 True，零点击零 OCR 依赖。"""
        for banner in ('Battle_Success', 'Battle_Failure'):
            with self.subTest(banner=banner):
                task = self._task(features=[(0.3, 0.3, banner)], texts=[])
                task.ocr = mock.Mock(side_effect=AssertionError('已结算'))
                self.assertTrue(task.change_auto())
                self.assertEqual(task.clicks, [])

    def test_auto_on_confirmed_without_click(self):
        """底栏读到「自动」：确认已自动，True，无点击。"""
        task = self._task(features=[], texts=[(0.049, 0.919, '自动')])
        task.sleep = mock.Mock(side_effect=AssertionError('已自动'))
        task.ocr = mock.Mock(wraps=task.ocr)
        self.assertTrue(task.change_auto())
        self.assertEqual(task.clicks, [])
        self.assertEqual(task.ocr.call_count, 1)

    def test_one_manual_read_does_not_toggle(self):
        task = self._task(features=[], texts=[(0.05, 0.92, '手动')])
        self.assertFalse(task.change_auto())
        self.assertEqual(task.clicks, [])

    def test_conflicting_mode_labels_do_not_confirm_or_toggle(self):
        task = self._task([], [(0.05, 0.92, '手动'), (0.051, 0.92, '自动')])
        self.assertIsNone(task.battle_entry_state())
        self.assertFalse(task.change_auto())
        self.assertEqual(task.clicks, [])

    def test_manual_then_auto_multi_round_confirms(self):
        """连续三帧手动后切换，自动出现后只点一次绿标。"""
        task = self._task(features=[], texts=[(0.05, 0.92, '手动')])

        def fake_wait_until(condition, **kw):
            for _ in range(4):
                task.frame = object()
                if state := condition():
                    return state

        task.wait_until = fake_wait_until

        def _on_click(kind, key):
            task.texts = [(0.049, 0.919, '自动')]

        task.green_rects = {1: (0.08, 0.71, 0.12, 0.79)}
        task.config['Green Enable'] = 1
        task.on_click = _on_click
        self.assertTrue(task.change_auto())
        self.assertEqual(task.clicks, [('click', '手动'), ('rel', (0.1, 0.75))])

    def test_entry_frame_manual_read_does_not_vote_for_switch(self):
        """开战入场帧读到的「手动」可能是瞬时镜像（一闪后转自动）：只留证不投票，
        需后续三张新帧持续读到手动才切换。"""
        import numpy as np

        task = self._task(features=[], texts=[(0.05, 0.92, '手动')])
        task.frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        self.assertTrue(task.battle_controls_visible())   # 入场帧读到手动并缓存

        def poll_once(condition, **kw):
            task.frame = object()
            return condition()

        task.wait_until = poll_once
        task.ocr = mock.Mock(wraps=task.ocr)
        self.assertFalse(task.change_auto())   # 入场帧+单张新帧手动：不足以切换
        self.assertEqual(task.clicks, [])
        # OCR 预算：入场帧缓存的手动不重读模式，只补读技能栏 1 次；随后单张新帧
        # 模式+技能栏各 1 次。同帧不重复识别同一区域
        self.assertEqual(task.ocr.call_count, 3)

        def three_votes_then_auto(condition, **kw):
            for _ in range(3):
                task.frame = object()
                if state := condition():
                    return state
            task.frame = object()
            task.texts = [(0.049, 0.919, '自动')]
            return condition()

        task.wait_until = three_votes_then_auto
        self.assertTrue(task.change_auto())
        self.assertEqual(task.clicks, [('click', '手动')])
        # 三张手动新帧每张 2 次（模式+技能栏），自动确认帧只读模式 1 次
        self.assertEqual(task.ocr.call_count, 3 + 3 * 2 + 1)

    def test_manual_retry_needs_fresh_reads_after_response_window(self):
        manual = '手动'
        for states, expect_times in (
                # 连续三帧手动才点击；补点响应窗内的手动不计数
                ([(0, manual), (0.25, manual), (0.50, manual), (0.949, manual),
                  (0.95, manual)], [0.50]),
                ([(0, manual), (0.25, manual), (0.47, '自动')], []),
                ([(0, manual), (0.2, manual), (1.015, manual), (1.8, '自动')], [1.015]),
                ([(0, manual), (0.2, manual), (1.8, manual), (2.0, '原帧'), (2.1, '漏读'),
                  (2.3, manual), (2.5, manual), (4.2, manual), (4.4, manual)], [1.8, 4.4]),
                ([(0, manual), (0.2, '原帧'), (0.4, '自动')], []),
                # 模式读「手动」的帧上出现任意一枚妖术/普攻队列标签即确认自动（实帧 321/322：
                # 手动战斗不渲染队列标签），不再等待、也不点击切换
                ([(0, manual), (0.2, '技能栏'), (0.4, '自动')], [])):
            with self.subTest(states=states):
                task = self._task([], [])
                clicks = []
                task.on_click = lambda *_: clicks.append(now)
                task.log_warning = mock.Mock()
                def poll(check, **_):
                    nonlocal now
                    for timestamp, label in states:
                        now = timestamp
                        if label != '原帧':
                            task.frame = object()
                            task.texts = [(0.05, 0.92, manual if label == '技能栏' else label)]
                            if label == '技能栏':
                                task.texts += [(0.60, 0.97, '妖术'), (0.80, 0.97, '普攻')]
                        if state := check():
                            return state
                now = 0
                task.wait_until = poll
                with mock.patch.object(base_battle_module.time, 'monotonic', side_effect=lambda: now):
                    self.assertEqual(task.change_auto(), states[-1][1] == '自动')
                self.assertEqual(clicks, expect_times)

    def test_entry_control_is_consumed_once_only_on_its_recent_frame(self):
        import numpy as np

        for change in ('same', 'new_frame', 'expired'):
            with self.subTest(change=change):
                task = self._task(features=[], texts=[(0.049, 0.919, '自动')])
                task.frame = np.zeros((2, 2, 3), dtype=np.uint8)
                with mock.patch.object(base_battle_module.time, 'monotonic', return_value=1):
                    self.assertEqual(task.battle_entry_state(), 'battle')
                if change == 'new_frame':
                    task.frame = task.frame.copy()
                task.ocr = mock.Mock(wraps=task.ocr)
                now = 1.3 if change == 'expired' else 1.01
                with mock.patch.object(base_battle_module.time, 'monotonic', return_value=now):
                    self.assertTrue(task.change_auto())
                    self.assertEqual(task.ocr.call_count, int(change != 'same'))
                    self.assertTrue(task.change_auto())
                    self.assertEqual(task.ocr.call_count, 1 + int(change != 'same'))

    def test_mode_outside_its_button_does_not_confirm_battle(self):
        task = self._task(features=[], texts=[(0.63, 0.92, '自动'), (0.049, 0.919, '自动准备')])
        self.assertIsNone(task.battle_entry_state())
        task.texts.append((0.56, 0.975, '妖术'))
        self.assertEqual(task.battle_entry_state(), 'battle')
        # 单枚妖术队列标签即确认自动（实帧 321/322：手动战斗无队列标签）
        self.assertTrue(task.change_auto())
        self.assertEqual(task.clicks, [])

    def test_settlement_after_toggle_ends_wait_without_retry_or_green(self):
        task = self._task([], [(0.05, 0.92, '手动')])
        task.green_rects = {1: (0.08, 0.71, 0.12, 0.79)}
        task.config['Green Enable'] = 1
        def poll(check, **_):
            for settled in (False, False, False, True):
                task.frame = object()
                if settled:
                    task.features = [(0.3, 0.3, 'Battle_Success')]
                if state := check():
                    return state
        task.wait_until = poll
        self.assertTrue(task.change_auto())
        self.assertEqual(task.clicks, [('click', '手动')])

    def test_lock_lineup_while_auto_pending_gate(self):
        """共享门控：自动未确认时逐场复检并透传 confirm；确认成功后沿用已锁阵容
        不再调用 Lock_team（任意一场确认生效即停，不限首场）。"""
        task = self._task([], [])
        task.Lock_team = mock.Mock(return_value=True)
        task._auto_check_pending = True
        self.assertTrue(task.lock_lineup_while_auto_pending((0.8, 0.9, 0.9, 1.0), confirm=3))
        task.Lock_team.assert_called_once_with((0.8, 0.9, 0.9, 1.0), lock=True, confirm=3)
        task._auto_check_pending = False
        self.assertTrue(task.lock_lineup_while_auto_pending((0.8, 0.9, 0.9, 1.0)))
        task.Lock_team.assert_called_once()          # 已确认：不再调用

    def test_prepare_battle_only_applies_controls_after_confirming_battle(self):
        for state in ('battle', 'settled', None):
            for first in (True, False):
                with self.subTest(state=state, first=first):
                    task = self._task([], [])
                    task.wait_battle_start = mock.Mock(return_value=(state, False))
                    task.change_auto = mock.Mock()
                    task.click_green = mock.Mock()
                    self.assertEqual(task.prepare_battle(first_battle=first), state)
                    self.assertEqual(task.change_auto.called, first and state == 'battle')
                    self.assertEqual(task.click_green.called, not first and state == 'battle')

    def test_next_battle_retries_auto_until_a_mode_is_confirmed(self):
        for entry, reads in (('settled', []), ('battle', ['settled']), ('battle', [None])):
            with self.subTest(entry=entry, reads=reads):
                task = self._task([], [])
                task._humanize_reset()
                task.wait_battle_start = mock.Mock(return_value=(entry, False))
                task._wait_auto_control = mock.Mock(side_effect=[*reads, 'auto', 'auto'])
                task.prepare_battle(first_battle=True)
                self.assertTrue(task.apply_battle_controls(first_battle=False))
                self.assertFalse(task.apply_battle_controls(first_battle=False))  # 已确认且未配置绿标
                task._humanize_reset()
                self.assertTrue(task.apply_battle_controls(first_battle=False))
                self.assertEqual(task._wait_auto_control.call_count, 2 + len(reads))

    def test_popup_handling_before_cached_green_discards_the_click(self):
        import numpy as np

        task = self._task([], [(0.049, 0.919, '自动')])
        task.frame = np.zeros((10, 10, 3), dtype=np.uint8)
        task.config['Green Enable'] = 1
        task.green_rects = {1: (0.08, 0.71, 0.12, 0.79)}
        self.assertTrue(task.battle_controls_visible())
        def close_popup():
            task.frame = task.frame.copy()
            task.features = [(0.3, 0.3, 'Battle_Success')]
        task._coop_gate = close_popup
        # 真实点击入口在派发之前会处理弹窗。底层点击仍由 FakePrimitives 记录。
        def dispatch(*args, **kwargs):
            if not getattr(task, '_coop_gate_suspend', False):
                task._coop_gate()
            FakePrimitives.click_relative(task, *args, **kwargs)
        task.click_relative = dispatch
        self.assertTrue(task.change_auto())
        self.assertEqual(task.clicks, [])

    def test_popup_before_manual_switch_does_not_consume_an_attempt(self):
        task = self._task([], [(0.05, 0.92, '手动')])
        def poll(check, **_):
            for index in range(6):
                task.frame = object()
                self.assertIsNone(check())
                # 首次三帧达成时弹窗换帧吞掉点击（index 2）：不产生点击也不消耗
                # 补点次数，连帧计数清零重走，此后窗口正常点击一次（index 5）
                self.assertEqual(len(task.clicks), int(index == 5))
            task.frame = object()
            task.texts = [(0.05, 0.92, '自动')]
            return check()
        def interrupt_once():
            task.frame = object()
            task._coop_gate.side_effect = None
        task._coop_gate.side_effect = interrupt_once
        task.wait_until = poll
        self.assertTrue(task.change_auto())
        self.assertEqual(task.clicks, [('click', '手动')])


@_requires_ok
class ExploreEntryConfirmTest(unittest.TestCase):
    """进战确认（click_entry_confirm 单源反向口径）：按钮连续 2 轮不再出现才算
    进入；首点被吞补点；双窗超时快速失败；单帧复现重置连续计数。"""

    def _run(self, presence, result=1):
        """presence: {find 调用序号: 按钮是否在场}，缺省不在场（点击生效）。
        时钟打点驱动确认窗（每轮 1 步），不做真实等待。"""
        class FakeExplore(FakePrimitives, ExplorationTask):
            frame = None
            _attack_total_text = 'x1'

        task = FakeExplore()
        task.count = 1                       # Alone_battle 圈进战前置位；首场才检测自动
        task.config = {"BattleTime": 300}    # Find_finish(self.BattleTime) 参数求值需要
        task.trigger_count = 0
        task.ff_calls = 0
        task.find_finish_calls = []
        task.change_auto_calls = []

        def fake_find_feature(name, box=None, threshold=0, **kw):
            task.ff_calls += 1
            return [_Box()] if presence.get(task.ff_calls, False) else []

        task.find_feature = fake_find_feature
        task.click = lambda *a, **k: task.clicks.append(('box', getattr(a[0], 'name', a[0])))
        task.change_auto = lambda: task.change_auto_calls.append(1)
        task.wait_battle_start = lambda observe=None: ('battle', False)
        task.Find_finish = lambda bt: task.find_finish_calls.append(bt) or result
        task._explore_block_reason = lambda **k: None

        clock = _Clock()
        with mock.patch.object(exploration_module, 'time', clock), \
             mock.patch.object(navigation, 'time', clock):
            task._explore_battle_once(0.3)
        return task

    def test_timeout_does_not_count_a_completed_fight(self):
        task = self._run({1: True}, result=3)
        self.assertEqual(task.count, 1)
        self.assertEqual(task.trigger_count, 0)

    def test_scene_limits_each_fight_and_keeps_combined_tasks_lap_budget(self):
        task = self._run({1: True})
        task.config['AttackNumber'] = 1
        task._time_up = lambda: False
        task._daily_capped = lambda area: False
        task._explore_scan = lambda: 'boss'
        task._explore_final_battle = lambda: True
        task.wait_until = lambda condition, **_: next((r for _ in range(6) if (r := condition())), None)
        for leader, by_laps, expected, completed in ((False, False, 'limit', 1), (True, False, 'limit', 1),
                                                     (False, True, 'done', 3)):
            with self.subTest(leader=leader, by_laps=by_laps):
                task.count = 1
                task._explore_battle_once = lambda _: setattr(task, 'count', task.count + 1)
                self.assertEqual(task._fight_chapter(leader=leader, by_laps=by_laps), expected)
                self.assertEqual(task.count - 1, completed)

    def test_exploration_daily_cap_finishes_task_and_signals_combined_loop(self):
        task = self._run({1: True})
        task._daily_capped = lambda area: True
        task.Back_Home = mock.Mock(return_value=True)
        self.assertEqual(task._fight_chapter(leader=True), 'limit')
        self.assertTrue(task.Alone_battle())
        self.assertFalse(task.Alone_battle(laps=3))
        self.assertEqual(task.Back_Home.call_count, 2)

    def test_first_click_confirmed(self):
        """首点即生效（按钮连续 2 轮不再出现）：单次点击，检测自动后进 Find_finish。"""
        task = self._run({1: True})          # 仅选目标时在场，点击后消失
        self.assertEqual(len([c for c in task.clicks if c[0] == 'box']), 1)
        self.assertEqual(task.change_auto_calls, [1])   # count==1 首场检测自动
        self.assertEqual(len(task.find_finish_calls), 1)
        self.assertEqual(task.count, 2)
        self.assertEqual(task._entry_fail_streak, 0)

    def test_reclick_then_confirmed(self):
        """首点未生效（整窗在场）→ 补点一次 → 补点生效进战：共 2 次点击。"""
        task = self._run({i: True for i in range(1, 12)})   # 选目标+窗1 全程在场
        self.assertEqual(len([c for c in task.clicks if c[0] == 'box']), 2)
        self.assertEqual(len(task.find_finish_calls), 1)
        self.assertEqual(task._entry_fail_streak, 0)

    def test_both_windows_timeout_fast_fail(self):
        """两窗都超时（始终在场）：3 次点击（首点+补点+失败链刷新点），计数入账。"""
        task = self._run({i: True for i in range(1, 500)})
        self.assertEqual(len([c for c in task.clicks if c[0] == 'box']), 3)
        self.assertEqual(task._entry_fail_streak, 1)
        self.assertEqual(task.find_finish_calls, [])
        self.assertEqual(task.count, 1)

    def test_transient_flicker_resets_gone_streak(self):
        """反向口径：按钮消失 1 轮后复现（单帧闪烁）重置连续计数，重新累计 2 轮
        不再出现才算进入。"""
        task = self._run({1: True, 2: False, 3: True, 4: False, 5: False})
        self.assertEqual(len([c for c in task.clicks if c[0] == 'box']), 1)
        self.assertEqual(len(task.find_finish_calls), 1)
        self.assertEqual(task._entry_fail_streak, 0)


@_requires_ok
class PostBossFinishTest(unittest.TestCase):
    """Boss 战后收尾分叉：默认不点小纸人，退出章节由游戏自动领取清扫奖励
    （短等自动退出，未退出走退四同款快速退出 _exit_via_back_confirm，以落地页
    可见为判据）；开启「手动领取小纸人宝箱」才走逐个领取。"""

    def _task(self, claim=False):
        class FakeExplore(FakePrimitives, ExplorationTask):
            frame = None
            _attack_total_text = 'x1'

        task = FakeExplore()
        task.frame = FakeFrame()
        task.count = 1
        task.trigger_count = 0
        task.config = {"BattleTime": 300, "手动领取小纸人宝箱": claim}
        task.log_info = lambda *a, **k: None
        task.log_warning = lambda *a, **k: None
        task.find_feature = lambda *a, **k: []       # 点 Boss 后入口即刻消失（确认进战）
        task.prepare_battle = lambda first_battle=False: None
        task.Find_finish = lambda bt: 1
        return task

    def _run_final_battle(self, task):
        clock = _Clock()
        with mock.patch.object(exploration_module, 'time', clock), \
             mock.patch.object(navigation, 'time', clock):
            return task._explore_final_battle()

    def test_default_exits_via_back_and_confirms_landing(self):
        """默认路径：场景未自动退出时点 Back，确认弹窗同帧识别点确定后见到落地页，
        全程不碰小纸人。"""
        task = self._task()
        task.features = [(0.05, 0.06, 'Back')]
        task.texts = [(0.5, 0.40, '确认退出副本吗？'), (0.56, 0.61, '确定')]

        def on_click(kind, name):
            if name == '确定':        # 点确认后退出动画完成，落地页出现
                task.texts.append((0.8, 0.8, '探索'))

        task.on_click = on_click
        self.assertTrue(self._run_final_battle(task))
        self.assertIn(('feature', 'Back'), task.clicks)
        self.assertIn(('box', '确定'), task.clicks)
        chest = [c for c in task.clicks if c[1] == 'Exploration_Finish_Treasure']
        self.assertEqual(chest, [])
        self.assertEqual(task.snapshots, [])

    def test_default_skips_exit_when_landing_visible(self):
        """场景已自动退出（落地页可见）：不点任何东西直接收尾。"""
        task = self._task()
        task.texts = [(0.8, 0.8, '探索')]
        self.assertTrue(self._run_final_battle(task))
        self.assertEqual([c for c in task.clicks if c[0] != 'feature'], [])
        self.assertNotIn(('feature', 'Back'), task.clicks)

    def test_exit_unconfirmed_leaves_evidence(self):
        """Back 与落地页都不可得：留证但不影响返回值，交调用方既有恢复路径。"""
        task = self._task()
        self.assertTrue(self._run_final_battle(task))
        self.assertEqual(task.snapshots, ['退出后未确认章节落地页'])

    def test_claim_option_routes_to_chest_path(self):
        """开启「手动领取小纸人宝箱」走逐个领取，默认走退出，两条路互斥。"""
        claim = self._task(claim=True)
        claim._claim_sweep_chests = mock.Mock()
        claim._exit_after_boss = mock.Mock()
        self.assertTrue(self._run_final_battle(claim))
        claim._claim_sweep_chests.assert_called_once()
        claim._exit_after_boss.assert_not_called()

        default = self._task(claim=False)
        default._claim_sweep_chests = mock.Mock()
        default._exit_after_boss = mock.Mock()
        self.assertTrue(self._run_final_battle(default))
        default._exit_after_boss.assert_called_once()
        default._claim_sweep_chests.assert_not_called()


if __name__ == '__main__':
    unittest.main()
