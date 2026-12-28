"""体力不足门禁（HomeNavMixin._stamina_gate/_coop_gate 第四类弹窗）单测。

用 FakePrimitives 桩复现 8 场景实测的弹窗关键文本，
断言：购买体力弹窗只关右上 X 不碰 60 勾玉购买钮、体力补给商城关自己的 X、
瞬时「体力不足」toast 只置标记不盲点、2 秒节流与推送限频、耗尽标记窗口语义、
干净收尾返回 True；含爬塔战斗循环 res==3 收场接线（体力标记=干净收工 True，
无标记=真超时 False）。需 ok-script 框架环境运行（缺失时整模块跳过）：

    python -m unittest discover tests
"""
import os
import sys
import time
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from tests._support import OK_AVAILABLE, requires_ok as _requires_ok

if OK_AVAILABLE:
    from src.tasks.GameEventsBattleTask import GameEventsBattleTask
    from src.tasks.mixins.humanize import HumanizeMixin
    from src.tasks.mixins.navigation import HomeNavMixin
    from tests.test_team_hub import FakePrimitives, _make_fake

    DIALOG_X = HomeNavMixin.STAMINA_DIALOG_CLOSE_RECT
    SHOP_X = HomeNavMixin.STAMINA_SHOP_CLOSE_RECT
    BUY_BUTTON = (0.42, 0.60, 0.58, 0.70)   # 60 勾玉购买钮区（任何桩点击都不得落入）

    def _in(point, rect):
        return rect[0] <= point[1][0] <= rect[2] and rect[1] <= point[1][1] <= rect[3]


@_requires_ok
class StaminaGateTest(unittest.TestCase):
    """体力门禁：分流关 X、永不误买、标记窗口、节流限频。"""

    def _gate(self, texts):
        task = _make_fake(HomeNavMixin)
        task.texts = list(texts)
        task._coop_gate()
        return task

    def test_dialog_close_clicks_x_not_buy(self):
        """购买体力弹窗：点右上 X（量测主簇 0.730,0.277），绝不点 60 购买钮。"""
        task = self._gate([(0.498, 0.308, '购买体力')])
        rel = [c for c in task.clicks if c[0] == 'rel']
        self.assertEqual(len([p for p in rel if _in(p, DIALOG_X)]), 1)
        self.assertEqual([p for p in rel if _in(p, BUY_BUTTON)], [])
        self.assertTrue(task._stamina_recent())

    def test_shop_close_clicks_shop_x(self):
        """爬塔体力补给商城（全屏）：关右上 X (0.9259,0.1197)，不点弹窗 X、不碰左侧购买。"""
        task = self._gate([(0.501, 0.132, '体力补给推荐'), (0.498, 0.332, '体力不足')])
        rel = [c for c in task.clicks if c[0] == 'rel']
        self.assertEqual(len([p for p in rel if _in(p, SHOP_X)]), 1)
        self.assertEqual([p for p in rel if _in(p, DIALOG_X)], [])
        self.assertEqual([p for p in rel if _in(p, BUY_BUTTON)], [])
        self.assertTrue(task._stamina_recent())

    def test_toast_only_sets_marker_without_click(self):
        """仅「体力不足」toast（无弹窗体）：置标记，不盲点任何位置。"""
        task = self._gate([(0.498, 0.332, '体力不足')])
        self.assertEqual([c for c in task.clicks if c[0] == 'rel'], [])
        self.assertTrue(task._stamina_recent())

    def test_supply_item_name_alone_is_ignored(self):
        """仅「体力补给礼」类道具名（无 toast 同框）：不动作不置标记（防无关卖货页误点）。"""
        task = self._gate([(0.592, 0.239, '体力补给礼壹')])
        self.assertEqual([c for c in task.clicks if c[0] == 'rel'], [])
        self.assertFalse(task._stamina_recent())

    def test_gate_throttled_within_2s(self):
        """门禁 2 秒节流：紧接的第二次扫描不重复动作。"""
        task = self._gate([(0.498, 0.308, '购买体力')])
        task._coop_gate()   # 立即第二次
        rel = [c for c in task.clicks if c[0] == 'rel']
        self.assertEqual(len([p for p in rel if _in(p, DIALOG_X)]), 1)

    def test_notify_once_per_10min(self):
        """推送限频：600 秒窗口内重复命中不再 snapshot/推送，但标记持续刷新，
        且关 X 动作不受限频影响（每个新弹窗都必须被关掉）。"""
        task = self._gate([(0.498, 0.308, '购买体力')])
        self.assertEqual(len(task.snapshots), 1)
        task._coop_last_scan = 0.0   # 绕过 2s 节流模拟稍后再命中
        task._coop_gate()
        self.assertEqual(len(task.snapshots), 1)
        self.assertTrue(task._stamina_recent())
        rect = HomeNavMixin.STAMINA_DIALOG_CLOSE_RECT
        x_clicks = [p for p in task.clicks if p[0] == 'rel'
                    and rect[0] <= p[1][0] <= rect[2] and rect[1] <= p[1][1] <= rect[3]]
        self.assertEqual(len(x_clicks), 2)  # 限频只吞推送不吞点击：两个弹窗各关一次

    def test_recent_window_expiry(self):
        """耗尽标记窗口：STAMINA_RECENT_WINDOW 秒内为真，超窗为假（体力可自然恢复）。"""
        task = _make_fake(HomeNavMixin)
        task._stamina_hit_at = time.time() - HomeNavMixin.STAMINA_RECENT_WINDOW + 10
        self.assertTrue(task._stamina_recent())
        task._stamina_hit_at = time.time() - HomeNavMixin.STAMINA_RECENT_WINDOW - 10
        self.assertFalse(task._stamina_recent())

    def test_quit_returns_true_clean_finish(self):
        """收尾口径：返回 True（收工不算失败）。"""
        task = _make_fake(HomeNavMixin)
        self.assertTrue(task._stamina_quit("御魂"))

    def test_close_rects_never_overlap_buy_button(self):
        """静态防线：两个关闭 X 矩形与 60 购买钮区零交集（量测定案）。"""
        for rect in (DIALOG_X, SHOP_X):
            no_overlap = (rect[2] < BUY_BUTTON[0] or rect[0] > BUY_BUTTON[2]
                          or rect[3] < BUY_BUTTON[1] or rect[1] > BUY_BUTTON[3])
            self.assertTrue(no_overlap, f"{rect} 与购买钮区 {BUY_BUTTON} 有交集")


@_requires_ok
class BuffExpiredDialogGateTest(unittest.TestCase):
    """第五类弹窗（335 实帧）：15 分钟未使用加成自动关闭询问——点「取消」不复开，
    任务加成由 Buff Enable 配置统一管。"""

    def _gate(self, texts):
        task = _make_fake(HomeNavMixin)
        task.texts = list(texts)
        task._coop_gate()
        return task

    def test_dismiss_clicks_cancel_not_confirm(self):
        """命中正文关键词：只点「取消」，绝不点「确认」（确认会重新打开加成）。"""
        task = self._gate([(0.499, 0.415, '大人15分钟未使用加成，已'),
                           (0.499, 0.463, '自动关闭，是否再次打开？'),
                           (0.417, 0.588, '取消'), (0.579, 0.588, '确认')])
        self.assertEqual([c for c in task.clicks if c[0] == 'ocr'], [('ocr', '取消')])

    def test_keyword_without_cancel_button_is_noop(self):
        """误报防线：无关页面偶现「再次打开」类关键词（无取消钮同框）→ 零点击。"""
        task = self._gate([(0.45, 0.40, '是否再次打开？')])
        self.assertEqual(task.clicks, [])


class _FakeGlobalConfig:
    """get_config 可编程桩：table=None 模拟组未注册（框架抛 RuntimeError）。"""

    def __init__(self, table):
        self._table = table

    def get_config(self, option):
        if self._table is None:
            raise RuntimeError(f'Can not find global config {option}')
        return self._table


@_requires_ok
class CoopActionFallbackTest(unittest.TestCase):
    """协作邀请处理方式的读取链：全局组命中 / 异常回退 / 非法值兜底（默认接受）；
    多人会话里不看设置，一律拒绝。"""

    def _task(self, global_table=None, with_executor=True, task_config=None):
        # 协作邀请的处理方式要看是不是多人会话（HumanizeMixin.humanize_allowed），桩把两个 Mixin 都混上
        task = _make_fake(HumanizeMixin, HomeNavMixin)
        if with_executor:
            task.executor = type('StubExecutor', (),
                                 {'global_config': _FakeGlobalConfig(global_table)})()
            # 桩补框架的读取方法（Task.get_global_config 同构），不复写 _coop_action 分支
            task.get_global_config = lambda option, _e=task.executor: _e.global_config.get_config(option)
        task.config = dict(task_config or {})
        return task

    def test_global_hit(self):
        task = self._task(global_table={'Coop Invite': '拒绝'})
        self.assertEqual(task._coop_action(), '拒绝')

    def test_global_missing_falls_back_to_default(self):
        task = self._task(global_table=None)   # RuntimeError 路径
        self.assertEqual(task._coop_action(), '接受')

    def test_no_executor_falls_back_to_task_config(self):
        task = self._task(with_executor=False, task_config={'Coop Invite': '拒绝'})   # AttributeError 路径
        self.assertEqual(task._coop_action(), '拒绝')

    def test_task_config_fallback_default_accept(self):
        task = self._task(with_executor=False)
        self.assertEqual(task._coop_action(), '接受')

    def test_invalid_value_defaults_to_accept(self):
        task = self._task(global_table={'Coop Invite': '随便填'})
        self.assertEqual(task._coop_action(), '接受')

    def test_team_session_declines_even_when_the_setting_says_accept(self):
        """组队、匹配进行中一律拒绝：接受会跳去悬赏页，把同队的人晾在房间里。单人时照设置走。"""
        for role in ('队长', '队员', '自动匹配', '公开组队'):
            with self.subTest(role=role):
                task = self._task(global_table={'Coop Invite': '接受'}, task_config={'UserStatus': role})
                self.assertEqual(task._coop_action(), '拒绝')
        task = self._task(global_table={'Coop Invite': '接受'})
        task.TEAM_SESSION = True                      # 整任务多人的玩法不看身份
        self.assertEqual(task._coop_action(), '拒绝')
        task = self._task(global_table={'Coop Invite': '接受'}, task_config={'UserStatus': '单人'})
        self.assertEqual(task._coop_action(), '接受')
        task = self._task(global_table={'Coop Invite': '拒绝'}, task_config={'UserStatus': '单人'})
        self.assertEqual(task._coop_action(), '拒绝')

    def test_team_session_invite_popup_only_gets_the_decline_button(self):
        task = self._task(global_table={'Coop Invite': '接受'}, task_config={'UserStatus': '自动匹配'})
        task.texts = [(0.5, 0.08, '协助悬赏封印'), (0.7, 0.65, '接受'), (0.7, 0.85, '拒绝')]
        logs = []
        task.log_info = lambda msg, **kw: logs.append((msg, kw))
        self.assertTrue(task.handle_coop_invite())
        self.assertEqual([c for c in task.clicks if c[0] == 'ocr'], [('ocr', '拒绝')])
        self.assertTrue(any('组队/匹配进行中' in msg and kw.get('notify') for msg, kw in logs), logs)

    def test_a_stuck_invite_popup_only_pushes_once_in_a_team_session(self):
        """弹窗赖着不走（拒绝没点上）时每拍都会再检出：日志照记，推送一分钟内只发一条。"""
        task = self._task(global_table={'Coop Invite': '接受'}, task_config={'UserStatus': '自动匹配'})
        task.texts = [(0.5, 0.08, '协助悬赏封印'), (0.7, 0.65, '接受'), (0.7, 0.85, '拒绝')]
        logs = []
        task.log_info = lambda msg, **kw: logs.append((msg, kw))
        for _ in range(3):
            self.assertTrue(task.handle_coop_invite())
        self.assertEqual(sum('组队/匹配进行中' in msg for msg, kw in logs), 3)
        self.assertEqual(sum(bool('组队/匹配进行中' in msg and kw.get('notify')) for msg, kw in logs), 1)


@_requires_ok
class TowerRes3StaminaBranchTest(unittest.TestCase):
    """爬塔战斗循环对 Find_finish 快败（res==3）的两种收场：体力标记=干净收工 True
    （不谎报超时、不算失败），无标记=真超时 False。"""

    def _task(self, mark_at_find):
        # FakePrimitives.__init__ 要赋值 self.frame，而框架 Task.frame/enabled 均为
        # 只读 property（ok/task/task.py:552/:1243）：子类用普通类属性遮蔽 frame，
        # enabled 直接置后备字段 _enabled
        class FakeTower(FakePrimitives, GameEventsBattleTask):
            frame = None

        task = FakeTower()
        task.config = {"AttackNumber": 0, "Team Name": ""}   # 不限场数、不换队伍
        task._enabled = True
        task.texts = [(0.91, 0.88, '挑战')]                  # CHALLENGE_BOX 内
        task.results = [3]
        task.quit_calls = []
        task.homes = []
        task._read_remaining = lambda: 5                     # 有票，走战斗循环
        task.Lock_team = lambda *a, **k: True

        def _find_finish(bt):
            # 复现真实时序：门禁在点挑战后的 OCR 轮询中置标记，Find_finish 入口快败
            if mark_at_find:
                task._stamina_hit_at = time.time()
            return task.results.pop(0)

        task.Find_finish = _find_finish
        task.change_auto = lambda: None
        task._grind_rest = lambda *a, **k: None
        task._back_home_after_task = lambda: task.homes.append(1)
        task._stamina_quit = lambda what: task.quit_calls.append(what)
        task.on_click = lambda kind, key: task.texts.remove(
            next(t for t in task.texts if t[2] == '挑战'))   # 点中挑战=按钮消失进战
        return task

    def test_res3_with_stamina_marker_finishes_clean(self):
        """0 体力点挑战 → 门禁置标记 → Find_finish 快败 res==3：干净收工 True。"""
        task = self._task(mark_at_find=True)
        self.assertTrue(task.battle())
        self.assertEqual(task.quit_calls, ["爬塔"])
        self.assertEqual(task.homes, [1])   # finally 统一回主页

    def test_res3_without_marker_is_timeout_failure(self):
        """无体力标记的 res==3 仍是真超时失败 False（守卫不误吞超时语义）。"""
        task = self._task(mark_at_find=False)
        self.assertFalse(task.battle())
        self.assertEqual(task.quit_calls, [])
        self.assertEqual(task.homes, [1])

    def test_lost_challenge_after_a_win_only_finishes_if_tickets_are_spent(self):
        title = GameEventsBattleTask.EVENT_NAME
        for page_title, tickets, expected in ((title, 4, False), (title, 0, True), ('', 0, False)):
            with self.subTest(title=page_title, tickets=tickets):
                task = self._task(mark_at_find=False)
                remaining = iter((5, tickets))
                task._read_remaining = lambda: next(remaining)
                task.results = [1]
                if page_title:
                    task.texts.append((0.16, 0.05, page_title))
                self.assertEqual(task.battle(), expected)
                self.assertEqual(task.results, [])
                self.assertEqual(task.homes, [1])

    def test_stuck_reward_after_a_win_stops_the_next_challenge(self):
        task = self._task(mark_at_find=False)
        task.results = [1, 1]
        task._start_challenge = lambda: True
        task._dismiss_continue_screens = lambda **_: False
        self.assertFalse(task.battle())
        self.assertEqual(task.results, [1])
        self.assertEqual(task.homes, [1])


if __name__ == '__main__':
    unittest.main()
