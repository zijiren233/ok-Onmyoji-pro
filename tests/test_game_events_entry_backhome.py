"""当期爬塔的进入流程（庭院入口、每日奖励、活动首页卡片、玩法页）和领票、关闭透明弹窗的回归测试。"""
import os
import re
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
    from tests.test_team_hub import FakeBox, FakePrimitives, _make_fake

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
class TowerEntryFlowTest(unittest.TestCase):
    """当期爬塔的进入流程：庭院入口按皮肤定位置、以活动页出现为准；每日奖励的卷轴和面板
    收掉后停在活动首页；活动首页按「战斗」标签找爬塔卡片。"""

    SIGN_RECT = (0.907, 0.224, 0.947, 0.264)   # 「活动」小字定出的灯笼点击区（桩原样返回）
    OVERVIEW_TITLE = (0.17, 0.045, '活动总览')
    VERSION_ROW = (0.09, 0.22, '版本活动')  # 左列最上面的一项
    GO = (0.9, 0.93, '前往活动')            # 右下角
    HOME = [(0.5, 0.5, 'Home_Town')]
    CARD = (0.086, 0.58, '战斗')           # 活动首页「战斗」标签
    NAME = (0.112, 0.585, '安可合战')      # 标签旁的爬塔卡片名
    X = (0.88, 0.15, 'Daily_New_Cancel')   # 每日奖励面板右上角的叉叉

    def setUp(self):
        class FakeTower(FakePrimitives, GameEventsBattleTask):
            frame = None

        task = self.task = FakeTower()
        task.frame = _Frame()
        task.features = list(self.HOME)
        task.infos = []
        task.warnings = []
        task.log_info = lambda msg, **kw: task.infos.append(msg)
        task.log_warning = lambda msg, **kw: task.warnings.append(msg)
        self.now = 0.0
        task.sleep = self._advance
        self.enterContext(mock.patch.object(ge_module.time, 'monotonic', lambda: self.now))
        self.enterContext(mock.patch.object(ge_module.time, 'time', lambda: self.now))

    def _advance(self, seconds):
        self.now += seconds

    def _task_on_skin(self, skin):
        """In_Home 认出的庭院：1 经典庭院、2 狐栖归处（真实框架里是全局属性）。"""
        self.enterContext(mock.patch.object(GameEventsBattleTask, 'home_ui',
                                            new_callable=mock.PropertyMock, return_value=skin))
        return self.task

    def _overview(self, task, version=True, opens=True):
        """桩里的灯笼点击区和总览页：点灯笼后出现总览（左上角标题 + 左列「版本活动」 +
        右下「前往活动」）。version=False 时左列没有这一项（列表被滑下去了）；
        opens=False 时灯笼点了总览也不出来。"""
        task._sign_rect = lambda: self.SIGN_RECT

        def show_overview():
            task.add_text(self.OVERVIEW_TITLE[0], self.OVERVIEW_TITLE[1], self.OVERVIEW_TITLE[2])
            if version:
                task.add_text(self.VERSION_ROW[0], self.VERSION_ROW[1], self.VERSION_ROW[2])
                task.add_text(self.GO[0], self.GO[1], self.GO[2])

        def on_click(kind, key):
            if kind == 'rel':
                if opens:
                    show_overview()
            elif kind == 'box' and key == '前往活动':
                task.texts = [self.CARD, self.NAME]
        task.on_click = on_click

    def test_entering_goes_through_the_event_overview(self):
        """新路径：点右上角「活动」灯笼 → 活动总览（左上角标题确认）→ 左列顶上的「版本活动」
        → 右下「前往活动」→ 活动首页。不碰庭院里的任何活动图标。"""
        for skin in (1, 2):
            with self.subTest(skin=skin):
                task = self._task_on_skin(skin)
                self._overview(task)
                self.assertTrue(task.event_page())
                self.assertEqual([kind for kind, _ in task.clicks],
                                 ['rel', 'box', 'box'])       # 灯笼、版本活动、前往活动
                x, y = task.clicks[0][1]
                self.assertTrue(self.SIGN_RECT[0] < x < self.SIGN_RECT[2], x)
                self.assertTrue(self.SIGN_RECT[1] < y < self.SIGN_RECT[3], y)
                self.assertTrue(any('进入活动总览' in m for m in task.infos))
                self.setUp()                                 # 下一轮皮肤换新桩

    def test_overview_that_never_opened_fails_with_evidence(self):
        """灯笼点了两下总览都没出来（标题没出现）：留证收尾。"""
        task = self._task_on_skin(1)
        self._overview(task, opens=False)
        shots = []
        task.log_warning = lambda msg, **kw: shots.append((msg, kw.get('screenshot', False)))
        self.assertFalse(task.event_page())
        self.assertEqual(len(task.clicks), 2)                  # 只点了灯笼两下
        self.assertTrue(all(kind == 'rel' for kind, _ in task.clicks))
        self.assertIn('未能打开活动总览', [shot[0] for shot in shots])
        self.assertTrue(shots[0][1])

    def test_an_unrecognised_sign_is_not_clicked(self):
        """模板和小字带都认不出灯笼：一下都不点，留证收尾。"""
        task = self._task_on_skin(1)
        task._find_template = lambda names, box: (0.4, None)
        task._sign_rect_by_ocr = lambda: None
        self.assertFalse(task.event_page())
        self.assertEqual(task.clicks, [])
        self.assertIn('未能打开活动总览', task.warnings)
        self.assertTrue(any('没认出「活动」灯笼' in m for m in task.infos))

    def test_template_hit_skips_the_caption_ocr(self):
        """模板先认：宽范围匹配过了阈值就直接点，不再去读小字带。"""
        task = self._task_on_skin(1)
        seen = {}

        def find(names, box):
            seen.update(names=names, box=box)
            return 0.95, (0.9411, 0.2282)
        task._find_template = find

        def no_ocr():
            raise AssertionError('模板认出后不应再读小字带')
        task._sign_rect_by_ocr = no_ocr
        rect = task._sign_rect()
        self.assertAlmostEqual((rect[0] + rect[2]) / 2, 0.926, delta=0.002)
        self.assertAlmostEqual((rect[1] + rect[3]) / 2, 0.235, delta=0.002)
        self.assertEqual(seen['names'], GameEventsBattleTask.SIGN_TEMPLATES)
        self.assertEqual(seen['box'], GameEventsBattleTask.SIGN_BOX)

    def test_template_miss_falls_back_to_the_caption_ocr(self):
        """模板没认出（或最像的一处不过阈值）再读小字带：点小字定出的区。"""
        task = self._task_on_skin(1)
        task._find_template = lambda names, box: (0.4, None)
        rect = (0.9065, 0.2405, 0.9465, 0.2805)
        task._sign_rect_by_ocr = lambda: rect
        self.assertEqual(task._sign_rect(), rect)

    def test_version_event_row_is_scrolled_up_when_not_at_the_top(self):
        """「版本活动」各期都在左列最上面：被顶出去时整列往上滑一屏，滑完就找得到。"""
        task = self._task_on_skin(1)
        self._overview(task, version=False)
        swipes = []

        def on_swipe():
            swipes.append(1)
            task.add_text(self.VERSION_ROW[0], self.VERSION_ROW[1], self.VERSION_ROW[2])
            task.add_text(self.GO[0], self.GO[1], self.GO[2])
        task.on_swipe = on_swipe
        self.assertTrue(task.event_page())
        self.assertEqual(len(swipes), 1)
        self.assertEqual([kind for kind, _ in task.clicks], ['rel', 'box', 'box'])
        self.assertTrue(any('往上滑一屏再找' in m for m in task.infos))

    def test_version_event_row_missing_for_good_fails_with_evidence(self):
        """往上滑了一屏还是找不到「版本活动」：留证收尾，不乱点。"""
        task = self._task_on_skin(1)
        self._overview(task, version=False)
        shots = []
        task.log_warning = lambda msg, **kw: shots.append((msg, kw.get('screenshot', False)))
        task.on_swipe = lambda: None
        self.assertFalse(task.event_page())
        self.assertEqual(len(task.clicks), 1)                  # 只点过灯笼
        self.assertIn('活动总览里没能进入版本活动', [shot[0] for shot in shots])
        self.assertTrue(shots[0][1])

    def test_daily_reward_and_panel_are_cleared_before_the_home_counts(self):
        """进去时活动的页面还在加载：奖励卷轴晚一拍才出，点掉后每日奖励面板还盖着首页，
        再点右上角的叉叉，爬塔卡片露出来才算到了首页。"""
        task = self._task_on_skin(2)
        task.ENTRY_SETTLE_SECONDS = 2
        task.POPUP_SETTLE_SECONDS = 4
        self._overview(task)
        stub_on_click = task.on_click           # 灯笼的桩：点灯笼放总览页

        def on_click(kind, key):
            stub_on_click(kind, key)               # 灯笼照常放总览页
            if kind == 'box' and key == '前往活动':
                # 「前往活动」生效：总览页切走，活动页加载完时卷轴先压上来
                task.texts = [(0.499, 0.338, '获得奖励')]
            elif kind == 'rel':
                task.remove_text('获得奖励')        # 点卷轴外面的空白：卷轴消失，面板留着
                task.features = [self.X]
            elif kind == 'box' and key == 'Daily_New_Cancel':
                task.features = []                 # 点叉叉：面板关掉，首页露出来
                task.texts = [self.CARD, self.NAME]

        task.sleep = self._advance
        task.on_click = on_click
        self.assertTrue(task.event_page())
        self.assertEqual(task.clicks, [('rel', (0.927, 0.244)), ('box', '版本活动'), ('box', '前往活动'),
                                       ('rel', self._outside_tap(task)), ('box', 'Daily_New_Cancel')])
        self.assertTrue(any('已领取每日奖励' in m for m in task.infos))

    @staticmethod
    def _outside_tap(task):
        """共享的卷轴空白点击区的中心：面板外左上。"""
        left, top, right, bottom = task.REWARD_SCROLL_TAP_RECT
        return (round((left + right) / 2, 3), round((top + bottom) / 2, 3))

    def test_the_reward_scroll_is_closed_by_tapping_outside(self):
        """实机：卷轴的纸面上点了三次都不关，点卷轴外面的空白一下就关。卷轴压着每日面板
        （右上角的叉叉露着）时先点空白收卷轴，卷轴没了面板还在，再点叉叉。"""
        task = self._task_on_skin(1)
        task.texts = [self.CARD, self.NAME, (0.499, 0.338, '获得奖励')]
        task.features = [self.X]
        order = []

        def on_click(kind, key):
            if kind == 'rel':
                order.append('scroll')                  # 点空白：只收卷轴，面板留着
                task.remove_text('获得奖励')
            else:
                order.append('panel')                   # 点叉叉：面板关掉，首页露出来
                task.features = []

        task.on_click = on_click
        self.assertTrue(task._wait_for_event_home())
        self.assertEqual(task.clicks, [('rel', self._outside_tap(task)), ('box', 'Daily_New_Cancel')])
        self.assertEqual(order, ['scroll', 'panel'])
        self.assertTrue(any('已领取每日奖励' in m for m in task.infos))

    def test_stuck_daily_panel_exhausts_its_budget(self):
        task = self._task_on_skin(1)
        task.POPUP_SETTLE_SECONDS = 2
        task.features = [self.X]
        task.on_click = lambda kind, key: self._advance(1)
        self.assertFalse(task._wait_for_event_home())
        self.assertEqual(task.clicks, [('box', 'Daily_New_Cancel')] * 2)
        self.assertIn('每日奖励面板未能关闭', task.warnings)

    def test_home_without_popups_needs_no_click(self):
        task = self._task_on_skin(1)
        task.texts = [self.CARD, self.NAME]
        self.assertTrue(task._wait_for_event_home())
        self.assertEqual(task.clicks, [])

    def test_entry_state_prefers_the_foreground(self):
        task = self._task_on_skin(1)
        task.texts = [self.CARD, self.NAME, (0.499, 0.338, '获得奖励')]
        task.features = list(self.HOME) + [self.X]
        with mock.patch.object(task, 'ocr', wraps=task.ocr) as ocr:
            self.assertEqual(task._event_entry_state(), 'reward')
            ocr.assert_called_once()               # 卷轴在场就不再往下认
        task.texts.pop()
        self.assertEqual(task._event_entry_state(), 'panel')
        task.features = list(self.HOME)
        self.assertEqual(task._event_entry_state(), 'home')
        task.texts = []
        self.assertIsNone(task._event_entry_state())

    @staticmethod
    def _label(cx, cy):
        return FakeBox(cx, cy, '战斗', w=40, h=80)              # 竖排两字的小标签

    @staticmethod
    def _column(cx, cy, name):
        return FakeBox(cx, cy, name, w=95, h=270)               # 竖排的大字名字

    def _show(self, task, *boxes):
        """当前帧上只有这些文字（中心点落在搜索框里算命中，match 同框架语义）。返回这份
        清单，改它就是翻页。"""
        visible = list(boxes)

        def ocr(box=None, match=None, **kw):
            rx = re.compile(match) if isinstance(match, (str, re.Pattern)) else None

            def inside(b):
                return (box[0] <= (b.x + b.width / 2) / 1920 <= box[2]
                        and box[1] <= (b.y + b.height / 2) / 1080 <= box[3])

            return [b for b in visible if inside(b) and (rx is None or rx.search(b.name))]

        task.ocr = ocr
        return visible

    def test_tower_card_is_the_name_beside_the_battle_label(self):
        task = self._task_on_skin(1)
        stub_ocr = task.ocr
        label, name = self._label(0.086, 0.58), self._column(0.112, 0.49, '安可合战')
        far = self._label(0.45, 0.5)                            # 远处另有一张「战斗」卡片
        self._show(task, far, label, name)
        self.assertEqual(task._tower_card().name, '安可合战')   # 名字旁边的那张：点名字
        self._show(task, far, label)
        self.assertIsNone(task._tower_card())                  # 两张标签都对不上名字：不猜
        self._show(task, label)
        self.assertEqual(task._tower_card().name, '战斗')      # 名字没读出来：只有一张标签就点它
        self._show(task, name)
        self.assertEqual(task._tower_card().name, '安可合战')  # 标签没读出来：点名字
        self._show(task, FakeBox(0.16, 0.05, '安可合战', w=100, h=55))
        self.assertIsNone(task._tower_card())                  # 横排的活动名是别的页面上的字（如标题），不是卡片
        self._show(task, self._label(0.9, 0.5))
        self.assertEqual(task._tower_card().name, '战斗')      # 卡片在右半屏：整屏都找
        task.texts, task.ocr = [(0.5, 0.5, '战斗')], stub_ocr
        self.assertEqual(task._tower_card().name, '战斗')      # 骑在两块搜索区的分界线上：只算一张

    def test_tower_page_clicks_the_card_and_confirms_by_the_title(self):
        task = self._task_on_skin(1)
        label, name = self._label(0.086, 0.58), self._column(0.112, 0.585, '安可合战')
        title = FakeBox(0.16, 0.05, '安可合战', w=100, h=55)
        visible = self._show(task, label, name)

        def on_click(kind, key):
            if kind == 'box':
                visible[:] = [title]                            # 进了玩法页：左上角标题

        task.on_click = on_click
        self.assertTrue(task.tower_page())
        self.assertEqual(task.clicks, [('box', '安可合战')])
        self.assertTrue(task.tower_page())                     # 已经在玩法页：一下都不点
        self.assertEqual(task.clicks, [('box', '安可合战')])

    def test_a_late_daily_reward_is_cleared_before_the_card_is_clicked(self):
        """首页先露出来、奖励卷轴晚一拍才压上来：卷轴后面读不到卡片，找卡片之前先把它收掉。"""
        task = self._task_on_skin(1)
        label, name = self._label(0.086, 0.58), self._column(0.112, 0.585, '安可合战')
        title = FakeBox(0.16, 0.05, '安可合战', w=100, h=55)
        scroll = FakeBox(0.499, 0.338, '获得奖励')
        visible = self._show(task, label, name)
        late = []

        def sleep(seconds):
            self._advance(seconds)
            if not late:
                late.append(1)                                 # 页面加载完，卷轴这才出来压住卡片
                visible[:] = [scroll]

        def on_click(kind, key):
            if kind == 'rel':                                  # 点卷轴空白：卷轴消失，卡片露出来
                visible[:] = [label, name]
            elif kind == 'box':
                visible[:] = [title]

        task.sleep, task.on_click = sleep, on_click
        self.assertTrue(task.tower_page())
        self.assertEqual(task.clicks, [('rel', self._outside_tap(task)), ('box', '安可合战')])
        self.assertTrue(any('已领取每日奖励' in m for m in task.infos))

    def test_a_stale_event_name_reads_the_game_name_off_the_card(self):
        """换活动没改 EVENT_NAME：卡片上「战斗」标签旁那一列大字就是玩法名，标题按它认；
        标题也认不出时点过卡片之后新出现的「剩余 N 次」一样算进了玩法页，并把这一页的标题
        记下来当玩法名；首页上本来就写着「剩余 N 次」的，这一行不算证据；两样都没有补点一次
        后收尾。"""
        task = self._task_on_skin(1)
        label, column = self._label(0.86, 0.58), self._column(0.885, 0.5, '新活动')   # 卡片在右半屏
        title = FakeBox(0.16, 0.05, '新活动', w=100, h=55)
        remain = FakeBox(0.2, 0.86, '剩余 3 次')
        pages = {'home': [label, column],
                 'home_with_remain': [label, column, remain],    # 首页上写着别的玩法的次数
                 'label_only': [label],                          # 卡片上的大字没读出来
                 'page': [title], 'preview': [remain], 'titled': [title, remain],
                 'stuck': [label, column]}                       # 点了没反应，还停在首页
        visible = self._show(task, label, column)

        def show(page):
            visible[:] = pages[page]

        self.assertEqual(task._tower_card().name, '新活动')       # 活动名对不上：点标签旁那一列大字
        for start, after_click, entered, clicked in (
                ('home', 'page', True, ('新活动',)), ('home', 'preview', True, ('新活动',)),
                ('label_only', 'titled', True, ('战斗',)),       # 只点到标签：进去后把标题记成玩法名
                ('home', 'stuck', False, ('新活动', '新活动')),
                ('home_with_remain', 'preview', False, ('新活动',)),   # 首页本就有这一行：不算
        ):
            with self.subTest(after_click=after_click, start=start):
                show(start)
                task.clicks = []
                task._card_name = None
                task.on_click = lambda kind, key, page=after_click: show(page)
                self.assertEqual(task.tower_page(), entered)
                self.assertEqual(task.clicks, [('box', name) for name in clicked])
                self.assertEqual(task._game_name, '新活动')
                if after_click in ('page', 'titled'):
                    self.assertTrue(task.ocr(match=task._title_re, box=task.box_of_screen(*task.TITLE_BOX)))

    def test_go_button_that_does_nothing_fails_with_evidence(self):
        """「前往活动」点了没反应（还停在总览页）：等到预算耗尽，留证收尾。"""
        task = self._task_on_skin(1)
        self._overview(task)
        shots = []
        task.log_warning = lambda msg, **kw: shots.append((msg, kw.get('screenshot', False)))
        self._go_clicks_nothing(task)
        self.assertFalse(task.event_page())
        self.assertTrue(any('没等到活动主界面' in shot[0] for shot in shots))
        self.assertTrue(all(shot[1] for shot in shots))

    def _go_clicks_nothing(self, task):
        """「前往活动」点了没反应：灯笼桩还在（总览出得来），只是点了键页面不跳。"""
        origin = task.on_click

        def on_click(kind, key):
            if kind == 'box' and key == '前往活动':
                return                  # 页面不跳，还停在总览页
            origin(kind, key)
        task.on_click = on_click

    def test_remaining_count_comes_from_the_preview_line_only(self):
        task = self._task_on_skin(1)
        task.add_text(0.2, 0.86, '剩余 3 次')
        task.add_text(0.6, 0.06, '4')                          # 顶栏计数器是别的货币
        self.assertEqual(task._read_remaining(), 3)
        task.remove_text('剩余 3 次')
        self.assertEqual(task._read_remaining(), -1)

    def test_preset_entry_is_cut_out_of_the_label_row(self):
        """底部一排按钮的文字被连读成一行：按字数把「队伍预设」占的一段切出来，图标在它正上方。"""
        task = self._task_on_skin(1)

        def row(cx, cy, text, width):
            task.ocr = lambda box=None, match=None, **kw: [FakeBox(cx, cy, text, w=width)]

        row(0.6915, 0.843, '牌札加成 协战 队伍预设式神录', 505)
        (left, top, right, bottom), (x, y) = task._preset_entry()
        self.assertAlmostEqual(x, 0.722, delta=0.003)
        self.assertAlmostEqual(y, task.PRESET_ENTRY_ICON_Y)
        self.assertTrue(left < x < right)
        self.assertEqual((top, bottom), (task.PRESET_LABEL_ROW_BOX[1], task.PRESET_LABEL_ROW_BOX[3]))
        row(0.664, 0.855, '加成队伍预设', 242)                 # 和左边的「加成」连读
        _box, (x, y) = task._preset_entry()
        self.assertAlmostEqual(x, 0.685, delta=0.003)
        row(0.689, 0.853, '人伍预设', 127)                      # OCR 把「队」读成「人」
        _box, (x, y) = task._preset_entry()
        self.assertAlmostEqual(x, 0.689, delta=0.003)
        row(0.6, 0.845, '牌札加成 协战', 300)
        self.assertIsNone(task._preset_entry())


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
        task._select_tower_team = lambda: True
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
