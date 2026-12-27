"""活动入场、领票和关闭透明弹窗的回归测试。"""
import os
import sys
import unittest
from unittest import mock

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from tests._support import OK_AVAILABLE, requires_ok as _requires_ok

if OK_AVAILABLE:
    import src.tasks.GameEventsBattleTask as ge_module
    from src.tasks.GameEventsBattleTask import GameEventsBattleTask
    from src.tasks.mixins.navigation import HomeNavMixin
    from tests.test_in_home_transient import _Box, _Frame
    from tests.test_team_hub import FakePrimitives, _make_fake

    SUPPLY_X = (0.856, 0.197)      # 归席补给紫粉光 X 实测中心（左缘 0.829）
    WANTED_X = (0.949, 0.150)      # 悬赏封印关闭钮实测中心带 (0.927-0.971, 0.121-0.182)
    DOCK = (0.5, 0.9, 'Home_Store')   # B('bottom') 桩返回全帧，任意位可命中底栏


def _nav_task(dock=True):
    """HomeNavMixin 桩：红叉/庭院按 features 现值实时判定。"""
    task = _make_fake(HomeNavMixin)
    task.frame = _Frame()
    task.texts = []
    task.features = [DOCK] if dock else []
    task.infos = []
    task.log_info = lambda msg, **kw: task.infos.append(msg)
    return task


def _stub_home_probe(task, closed_flag):
    """_find_home_features 桩：弹窗未关（closed_flag False）时庭院不可见，关后可见。"""
    task._find_home_features = lambda: (
        [_Box('Fox_Home_Feature', 1100, 400)] if closed_flag[0] else [])


@_requires_ok
class InHomeCancelXTest(unittest.TestCase):
    """In_Home 右上红叉检查：放宽后的框罩住归席补给 X，悬赏封印 X 不回归。"""

    def test_supply_x_closed_then_home(self):
        """归席补给 X（中心 0.856，旧框 x≥0.85 裁掉左缘）→ 关掉后判在主页。"""
        task = _nav_task()
        task.features.append((SUPPLY_X[0], SUPPLY_X[1], 'Daily_New_Cancel'))
        closed = [False]
        _stub_home_probe(task, closed)

        def on_click(kind, key):
            if kind == 'feature' and key in ('Daily_New_Cancel', 'Cancel_Old'):
                task.features = [f for f in task.features if f[2] not in
                                 ('Daily_New_Cancel', 'Cancel_Old')]
                closed[0] = True
        task.on_click = on_click
        self.assertTrue(task.In_Home())
        self.assertIn(('feature', 'Daily_New_Cancel'), task.clicks)
        self.assertTrue(any('右上角红叉弹窗' in m for m in task.infos))

    def test_wanted_x_still_closed(self):
        """悬赏封印 X（旧位置 0.949,0.150）不回归：同样关掉后判在主页。"""
        task = _nav_task()
        task.features.append((WANTED_X[0], WANTED_X[1], 'Daily_New_Cancel'))
        closed = [False]
        _stub_home_probe(task, closed)

        def on_click(kind, key):
            if kind == 'feature' and key in ('Daily_New_Cancel', 'Cancel_Old'):
                task.features = [DOCK]
                closed[0] = True
        task.on_click = on_click
        self.assertTrue(task.In_Home())
        self.assertIn(('feature', 'Daily_New_Cancel'), task.clicks)

    def test_no_x_no_click_and_home(self):
        """无红叉：零特征点击，常规主页判定不受影响。"""
        task = _nav_task()
        closed = [True]
        _stub_home_probe(task, closed)
        self.assertTrue(task.In_Home())
        feature_clicks = [c for c in task.clicks if c[0] == 'feature']
        self.assertEqual(feature_clicks, [])


@_requires_ok
class BackHomeCancelXTest(unittest.TestCase):
    """Back_Home 与右上红叉：起手先试红叉；左上按钮被透明弹窗吞点击时红叉救场。"""

    def _back_home_task(self):
        task = _make_fake(HomeNavMixin)
        task.frame = _Frame()
        task.texts = []
        task.infos = []
        task.log_info = lambda msg, **kw: task.infos.append(msg)
        task.log_warning = lambda msg, **kw: task.infos.append(msg)
        task._stat_dict = {}
        task._bump = lambda key: None
        task.remember_frame = lambda: None
        return task

    def test_cancel_x_first_when_transparent_popup(self):
        """透明弹窗页起手：红叉关掉 → 直接判主页（主页按钮阶段不跑，吞点击的空转消失）。"""
        task = self._back_home_task()
        task.features = [(SUPPLY_X[0], SUPPLY_X[1], 'Daily_New_Cancel')]
        closed = [False]
        _stub_home_probe(task, closed)
        home_button_clicks = []
        x_clicks = []

        def on_click(kind, key):
            if kind == 'rel':
                x, y = key
                if x > 0.7 and y < 0.4:               # 红叉：关弹窗、庭院显现
                    x_clicks.append(key)
                    task.features = [DOCK]
                    closed[0] = True
                else:
                    home_button_clicks.append(key)    # 左上按钮：被弹窗吞，无效果
        task.on_click = on_click
        self.assertTrue(task.Back_Home())
        self.assertEqual(len(x_clicks), 1)
        self.assertEqual(home_button_clicks, [])      # 起手红叉已回主页，按钮阶段没跑

    def test_late_x_saved_after_home_button_swallowed(self):
        """红叉晚到（主页按钮两发被吞后）：In_Home 右上红叉检查收场，回主页成功。"""
        task = self._back_home_task()
        task.features = [(0.087, 0.056, 'Home_Button')]   # 透明弹窗下左上按钮模板照样命中
        closed = [False]
        _stub_home_probe(task, closed)
        swallows = {'n': 0}
        x_clicks = []

        def on_click(kind, key):
            if kind == 'rel':
                x, y = key
                if x > 0.7 and y < 0.4:
                    x_clicks.append(key)
                    task.features = [DOCK]
                    closed[0] = True
                elif x < 0.2:
                    swallows['n'] += 1
                    if swallows['n'] >= 2:            # 第二发吞点击后弹窗才渲染出红叉
                        task.features.append((SUPPLY_X[0], SUPPLY_X[1], 'Cancel_Old'))
        task.on_click = on_click
        self.assertTrue(task.Back_Home())
        self.assertEqual(swallows['n'], 2)             # 主页按钮两发都被弹窗吞掉
        self.assertEqual(len(x_clicks), 1)             # 红叉收场一次到位
        self.assertTrue(any('点击主页按钮' in m for m in task.infos))


@_requires_ok
class ScenePageReturnHomeTest(unittest.TestCase):
    """场景页（闲庭的庭院、战斗准备页、战斗中）的回主页：探测主页时不再把它们当「闲庭模式」去点，
    统一由 Back_Home 的「左上角的返回键」退出；战斗里先按战斗内退出走。"""

    KEY = (0.027, 0.045)        # 左上角返回键的中心（闲庭、准备页、战斗中同一颗）

    def _task(self):
        task = _make_fake(HomeNavMixin)
        task.frame = _Frame()
        task.texts = []
        task.infos = []
        task.log_info = lambda msg, **kw: task.infos.append(msg)
        task.log_warning = lambda msg, **kw: task.infos.append(msg)
        task._stat_dict = {}
        task._bump = lambda key: None
        task.remember_frame = lambda: None
        return task

    def test_probing_home_on_a_scene_page_clicks_nothing(self):
        """探测主页只认主页特征：场景页上见到那排按钮不当「闲庭模式」，也不点。"""
        task = self._task()
        task.features = [(self.KEY[0], self.KEY[1], 'Home_Idle_Back'), (0.14, 0.046, 'Home_Idle_Chat')]
        _stub_home_probe(task, [False])
        self.assertFalse(task.In_Home())
        self.assertEqual(task.clicks, [])
        self.assertFalse(any('闲庭' in m for m in task.infos))

    def test_an_idle_courtyard_is_left_through_its_topleft_key(self):
        """闲庭的庭院没有主页按钮和灯笼返回键：回主页点左上角的返回键退出来，日志不再说「闲庭模式」。"""
        task = self._task()
        task.features = [(self.KEY[0], self.KEY[1], 'Home_Idle_Back')]
        left = [False]
        _stub_home_probe(task, left)

        def on_click(kind, key):
            if kind == 'rel':
                task.features = [DOCK]
                left[0] = True
        task.on_click = on_click
        self.assertTrue(task.Back_Home())
        clicks = [c for c in task.clicks if c[0] == 'rel']
        self.assertEqual(len(clicks), 1)
        x, y = clicks[0][1]
        self.assertTrue(0.01 <= x <= 0.10 and 0.02 <= y <= 0.11)
        self.assertIn('点击左上角的返回键', task.infos)
        self.assertFalse(any('闲庭' in m for m in task.infos))

    def test_a_running_battle_is_left_the_way_battles_are_left(self):
        """人还在战斗里：回主页先按战斗内退出走（弹窗正文写着退出战斗才点确定），不再靠那颗键
        加通用确认；退出确认没弹出来的（战斗刚好打完）照旧走后面的通用步骤。"""
        task = self._task()
        task.features = [(self.KEY[0], self.KEY[1], 'Home_Idle_Back')]
        left = [False]
        _stub_home_probe(task, left)
        task.battle_controls_visible = lambda: True
        exits = []

        def exit_battle():
            exits.append(1)
            task.features = [DOCK]
            left[0] = True
            return True

        task._exit_via_topleft_confirm = exit_battle
        self.assertTrue(task.Back_Home())
        self.assertEqual(exits, [1])
        self.assertEqual(task.clicks, [])
        self.assertTrue(any('先退出战斗' in m for m in task.infos))

        task = self._task()
        task.features = [(self.KEY[0], self.KEY[1], 'Home_Idle_Back')]
        left = [False]
        _stub_home_probe(task, left)
        task.battle_controls_visible = lambda: True
        task._exit_via_topleft_confirm = lambda: False

        def on_click(kind, key):
            if kind == 'rel':
                task.features = [DOCK]
                left[0] = True
        task.on_click = on_click
        self.assertTrue(task.Back_Home())
        self.assertEqual([c[0] for c in task.clicks], ['rel'])


@_requires_ok
class EventPageSettleLoopTest(unittest.TestCase):
    def setUp(self):
        class FakeEvent(FakePrimitives, GameEventsBattleTask):
            frame = None

        task = self.task = FakeEvent()
        task.frame = _Frame()
        task.features = [(0.708, 0.437, 'GameEvents_Entry')]
        task.infos = []
        task.warnings = []
        task.log_info = lambda msg, **kw: task.infos.append(msg)
        task.log_warning = lambda msg, **kw: task.warnings.append(msg)
        self.now = 0.0
        task.sleep = self._advance

        clock = mock.patch.object(ge_module.time, 'monotonic', lambda: self.now)
        masks = mock.patch.object(ge_module, 'apply_feature_masks')
        self.enterContext(clock)
        self.enterContext(mock.patch.object(ge_module.time, 'time', lambda: self.now))
        self.enterContext(masks)

    def _advance(self, seconds):
        self.now += seconds

    def test_late_reward_and_supply_use_their_own_budget(self):
        task = self.task
        task.ENTRY_SETTLE_SECONDS = 2
        task.POPUP_SETTLE_SECONDS = 4
        visible = {"reward_shown": False}

        def sleep(seconds):
            self._advance(seconds)
            if self.now >= 1 and not visible["reward_shown"]:
                visible["reward_shown"] = True
                task.add_text(0.5, 0.34, '获得奖励')

        def on_click(kind, point):
            if kind == 'feature':
                task.features.clear()
            elif point[0] < 0.7:
                task.remove_text('获得奖励')
                task.add_text(0.24, 0.36, '归席补给')
                task.add_text(0.18, 0.65, '罪狱试炼（战斗）')
                self._advance(1)
            else:
                task.remove_text('归席补给')
                self._advance(1)

        task.sleep = sleep
        task.on_click = on_click
        self.assertTrue(task.event_page())
        self.assertEqual(task.clicks, [
            ('feature', 'GameEvents_Entry'),
            ('rel', (0.5, 0.6)),
            ('rel', (0.85, 0.195)),
        ])
        self.assertGreater(self.now, task.ENTRY_SETTLE_SECONDS)

    def test_settle_deadline_fails_fast(self):
        task = self.task
        task.on_click = lambda kind, key: task.features.clear()
        task.ENTRY_SETTLE_SECONDS = 2
        self.assertFalse(task.event_page())
        self.assertLessEqual(self.now, task.ENTRY_SETTLE_SECONDS + 1)   # 两轮消失确认多耗约一轮间隔
        self.assertEqual([c for c in task.clicks if c[0] == 'feature'],
                         [('feature', 'GameEvents_Entry')])             # 图标持续消失=转场，不补点
        self.assertIn('点了活动入口但没等到活动主界面', task.warnings)

    def test_single_frame_icon_miss_keeps_reclick_alive(self):
        task = self.task
        real_find = task.find_one
        probe = {"n": 0}

        def find_one(names, box=None, threshold=0, **kw):
            probe["n"] += 1
            if probe["n"] == 1:          # 首轮误报图标消失（漂移/遮挡/窗口抖动）
                return None
            return real_find(names, box=box, threshold=threshold, **kw)

        task.find_one = find_one

        def on_click(kind, key):
            if kind == 'feature' and task.clicks.count((kind, key)) == 2:
                task.add_text(0.18, 0.65, '罪狱试炼（战斗）')

        task.on_click = on_click
        self.assertTrue(task.event_page())
        self.assertEqual(task.clicks, [('feature', 'GameEvents_Entry')] * 2)   # 单帧误报不短路补点

    def test_event_and_trial_entries_retry_only_while_the_source_is_visible(self):
        task = self.task
        def on_click(kind, key):
            if task.clicks.count((kind, key)) != 2:
                return
            if key == 'GameEvents_Entry':
                task.features.clear()
                task.add_text(0.18, 0.65, '罪狱试炼')
            else:
                task.remove_text('罪狱试炼')
                task.add_text(0.16, 0.05, '罪狱试炼')
        task.on_click = on_click
        self.assertTrue(task.event_page())
        self.assertTrue(task.trial_page())
        self.assertTrue(task.trial_page())
        self.assertEqual(task.clicks, [('feature', 'GameEvents_Entry')] * 2 + [('ocr', '罪狱试炼')] * 2)

    def test_challenge_requires_a_click_and_rechecks_stamina_before_retry(self):
        task = self.task
        task.add_text(0.91, 0.88, '挑战')
        task._stamina_recent = lambda: bool(task.clicks)
        self.assertFalse(task._start_challenge())
        self.assertEqual(task.clicks, [('ocr', '挑战')])
        task._stamina_recent = lambda: False
        task.texts.clear()
        self.assertFalse(task._start_challenge())
        self.assertEqual(task.clicks, [('ocr', '挑战')])

    def test_stuck_supply_exhausts_popup_budget(self):
        task = self.task
        task.POPUP_SETTLE_SECONDS = 2
        task.add_text(0.24, 0.36, '归席补给')
        task.on_click = lambda kind, point: self._advance(1)
        self.assertFalse(task._wait_for_event_home())
        self.assertEqual(len(task.clicks), 2)
        self.assertIn('归席补给弹窗未能关闭', task.warnings)

    def test_combined_scan_prefers_foreground_and_checks_position(self):
        task = self.task
        task.add_text(0.18, 0.65, '罪狱试炼（战斗）')
        task.add_text(0.499, 0.217, '获得奖励')
        task.add_text(0.25, 0.35, '归席补给')
        task.add_text(0.5, 0.6, '归席补给')

        with mock.patch.object(task, "ocr", wraps=task.ocr) as ocr:
            self.assertEqual(task._event_entry_state(), "reward")
            ocr.assert_called_once()
        task.remove_text('获得奖励')
        self.assertEqual(task._event_entry_state(), "supply")
        task.texts.remove((0.25, 0.35, '归席补给'))
        self.assertEqual(task._event_entry_state(), "home")

    def test_remaining_count_uses_preview_before_ticket_counter(self):
        task = self.task
        task.add_text(0.2, 0.86, '剩余 3 次')
        task.add_text(0.6, 0.06, '4')
        self.assertEqual(task._read_remaining(), 3)
        task.remove_text('剩余 3 次')
        self.assertEqual(task._read_remaining(), 4)


@_requires_ok
class BattleLoopLineupLockReuseTest(unittest.TestCase):
    """爬塔战斗循环的阵容锁复用：首场自动战斗确认成功后续场不再重复检测；
    自动未确认（首场失败）保留逐场复检；新 run 复位后重新首场确认。"""

    def _loop_task(self, first_auto_confirmed=True, rounds=3):
        class FakeEvent(FakePrimitives, GameEventsBattleTask):
            frame = None
            enabled = True    # 类属性遮蔽框架只读 property
            BattleTime = 300
            AttackNumber = rounds

        task = FakeEvent()
        task.frame = _Frame()
        task.MAX_LOSE_STREAK = 3
        task.infos = []
        task.log_info = lambda msg, **kw: task.infos.append(msg)
        task.log_warning = lambda msg, **kw: task.infos.append('W:' + msg)
        task.info_set = lambda *a, **k: None
        task.sleep = lambda s: None
        task._read_remaining = lambda: rounds
        task._select_trial_team = lambda: True
        task._start_challenge = lambda: True
        task.Find_finish = lambda bt: 1
        task._dismiss_continue_screens = lambda **k: True
        task._grind_rest = lambda what: None
        task._stamina_recent = lambda: False
        task._back_home_after_task = lambda: None
        task.locks = []

        def lock_team(*a, **k):
            task.locks.append(1)
            return True

        task.Lock_team = lock_team

        def prepare_battle(*, first_battle):
            if first_battle:
                # change_auto 的真实口径：确认成功清除 pending，失败保留
                task._auto_check_pending = not first_auto_confirmed
            return 'battle'

        task.prepare_battle = prepare_battle
        task._humanize_reset()   # 生产入口 _run_safe_body 每轮 run 都会复位
        return task

    def test_first_auto_confirmed_skips_later_lock_checks(self):
        task = self._loop_task(first_auto_confirmed=True, rounds=3)
        self.assertTrue(task.battle())
        self.assertEqual(task.locks, [1])          # 仅首场检测，续场复用
        self.assertFalse(task._auto_check_pending)

    def test_first_auto_failed_keeps_per_round_checks(self):
        task = self._loop_task(first_auto_confirmed=False, rounds=3)
        self.assertTrue(task.battle())
        self.assertEqual(task.locks, [1, 1, 1])    # 自动未确认：逐场复检
        self.assertTrue(task._auto_check_pending)

    def test_mid_run_auto_recovery_stops_later_checks(self):
        """首场自动未确认、第二场确认成功：前两场逐场复检，第三场起沿用不再重检
        （复用不限定首场，任意一场确认生效即停）。"""
        task = self._loop_task(first_auto_confirmed=False, rounds=3)
        round_no = {'n': 0}

        def prepare_battle(*, first_battle):
            round_no['n'] += 1
            if round_no['n'] >= 2:
                task._auto_check_pending = False   # 第二场 change_auto 确认成功
            return 'battle'

        task.prepare_battle = prepare_battle
        self.assertTrue(task.battle())
        self.assertEqual(task.locks, [1, 1])

    def test_new_run_reconfirms_after_humanize_reset(self):
        task = self._loop_task(first_auto_confirmed=True, rounds=2)
        self.assertTrue(task.battle())
        self.assertEqual(task.locks, [1])
        task._humanize_reset()                     # 调度器跨轮复用实例：新 run 重新确认
        self.assertTrue(task._auto_check_pending)
        self.assertTrue(task.battle())
        self.assertEqual(task.locks, [1, 1])


if __name__ == '__main__':
    unittest.main()
