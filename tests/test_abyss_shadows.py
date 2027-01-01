# -*- coding: utf-8 -*-
"""狭间暗域任务单测：入口导航 / 选择页开闭态与代开 / 战报排程 / 四模式战斗收尾 /
可恢复接管。几何锚点均为真实帧 OCR 实测中心（真实引擎口径）。
需 ok-script 框架环境运行（缺失时整模块跳过）：

    python -m unittest discover tests
"""
import json
import os
import re
import sys
import tempfile
import unittest
from contextlib import contextmanager
from copy import copy
from datetime import date
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from tests._support import OK_AVAILABLE, requires_ok as _requires_ok

# 本地素材库（AGENTS.md 约定路径，可由 OK_ASSET_LIB 覆写）；缺失时依赖真实帧的用例整类跳过
_ASSET_LIB = Path(os.environ.get("OK_ASSET_LIB") or Path.home() / ".zcode/assets/ok-Onmyoji")


def _asset_frame(num):
    """读素材库里序号 num 的干净原图（`<num>_..._orig.png`，BGR）。"""
    import cv2
    import numpy as np
    paths = list(_ASSET_LIB.glob(f'{num}_*_orig.png'))
    if len(paths) != 1:
        raise AssertionError(f'素材 {num} 应有一张原图，找到 {len(paths)} 张')
    image = cv2.imdecode(np.fromfile(paths[0], dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise AssertionError(f'无法解码素材 {num}，请检查 Git LFS 图片是否已下载')
    return image


def _vision_task(**executor_options):
    executor = SimpleNamespace(scene=None, device_manager=SimpleNamespace(supported_ratio=None),
                               **executor_options)
    task = AbyssShadowsTask(executor, None)
    task._coop_gate = lambda: None
    task.config = dict(task.default_config)
    return task


def _set_vision_frame(task, frame_id, size=None):
    import cv2

    image = _asset_frame(frame_id)
    native_size = image.shape[1::-1]
    if size and size != native_size:
        image = cv2.resize(image, size, interpolation=cv2.INTER_CUBIC)
    width, height = image.shape[1::-1]
    task.executor.method = SimpleNamespace(width=width, height=height)
    task.executor.frame = image


if OK_AVAILABLE:
    from src.tasks.abyss_ledger import AbyssLedger
    from src.tasks.AbyssShadowsTask import AbyssShadowsTask
    from src.tasks.BaseBattleTask import BaseBattleTask
    from tests.test_team_hub import FakeFrame, FakePrimitives


def all_modes(mode):
    """三类成绩模式同值：等价于旧版全局《成绩模式》的配置写法。"""
    return dict.fromkeys(("Elite Mode", "General Mode", "Boss Mode"), mode)

# 实测锚点（素材库帧归一化中心）
LODGE = (0.5, 0.917, 'YinYang_Lodge')            # 底栏阴阳寮（真模板由 features 桩表达）
CARD = (0.598, 0.688, '狭间暗域')                 # 神社排期卡标题
SELECT_TITLE = (0.168, 0.05, '狭间暗域')          # 选择页标题
OPEN_BTN = (0.911, 0.874, '开启')                 # 未开启态菱形钮
DIFF_MENU = (0.516, 0.70, '易普难极')
BOOK_PROGRESS = (0.194, 0.569, '0%')
OPEN_PROMPT = [(0.5, 0.396, '是否消耗900寮勋章开启'), (0.5, 0.438, '狭间暗域·难?'),
               (0.588, 0.608, '确定')]
TAG = (0.330, 0.242, '精英')                      # 怪物页类型签
GO_BTN = (0.906, 0.875, '前往')                   # 怪物页菱形前往
CHALLENGE_BTN = (0.904, 0.874, '挑战')            # 怪物页菱形挑战（就近怪/走图后）
CONFIRM = (0.588, 0.608, '确定')                  # 退出确认弹窗
EXIT_DIALOG = [(0.5, 0.40, '确认退出战斗吗？'), (0.41, 0.61, '取消'), CONFIRM]
# BATTLE_EXIT_RECT 中心（基类单源推导；桩 click_relative 落账按 3 位小数取整，同口径取整后再比）
EXIT_CENTER = (0.028, 0.048) if not OK_AVAILABLE else (
    (round((BaseBattleTask.BATTLE_EXIT_RECT[0] + BaseBattleTask.BATTLE_EXIT_RECT[2]) / 2, 3),
     round((BaseBattleTask.BATTLE_EXIT_RECT[1] + BaseBattleTask.BATTLE_EXIT_RECT[3]) / 2, 3)))
SCORE_LABEL = (0.085, 0.141, '当前成绩')
SCORE_NUM = (0.162, 0.186, '5000000')             # 战斗内当前成绩 500 万
BATTLE_HP = (0.5, 0.044, '29532328/33600000')
SETTLE_TXT = (0.361, 0.557, '本次伤害')            # 结算锚
DAMAGE_NUM = (0.508, 0.657, '64363257')           # 结算伤害数字
TIP = (0.5, 0.961, '点击屏幕继续')
CONTINUE_CENTER = (0.8, 0.87)                     # CONTINUE_TAP_RECT 中心


_PROTO = None


def _default_config():
    """从真实例（StubExecutor 桩，同 test_task_registry 口径）取 default_config，
    保证测试与任务声明的默认值单源。"""
    global _PROTO
    if _PROTO is None:
        stub = type('StubExecutor', (), {'scene': None})()
        _PROTO = AbyssShadowsTask(stub, None)
    return dict(_PROTO.default_config)


def _fake_task():
    class FakeAbyss(FakePrimitives, AbyssShadowsTask):
        frame = None

        def _read_ready_drum(self, rect=None, **_):
            return self.find_one('Ready_Drum', box=rect or self.PREP_READY_BOX), False

        def _read_score(self):
            return self._read_damage_points(self.SCORE_BOX, ('当前成绩',))

    task = FakeAbyss()
    task.frame = FakeFrame()
    task._enabled = True
    task._executor = SimpleNamespace(current_task=None)  # run() 停止接线读 owner，桩体无框架装配
    task.config = _default_config()
    task.default_config = _default_config()
    task.config_type = _PROTO.config_type
    task._invalid_numbers = set()
    # FakeAbyss 不链 Task.__init__：任务在 __init__ 声明的实例态在此补齐
    task._type_exhausted = set()
    task._ledger = AbyssLedger()
    task._fought_run = set()
    task._reopen = False
    task._finish = False
    task._deadline = None
    task._timer_seen = False
    task._assembly_ends = None
    task._regions = list(task.BOOK_POINTS)
    task._order_cache = {}
    task._report_region_selected = lambda region: True
    task._report_card_hp = lambda card: None      # 桩帧无战报血量：选怪默认区内时保持卡位顺序
    task._ghost_g = {}
    task._ghost_miss = {}
    task._ledger_save = lambda: None      # 单测不落盘（主循环用例另有计数桩）
    task._humanize_reset = lambda: None
    task.log_summary = lambda *a, **k: None
    task._back_home_after_task = lambda: task.clicks.append(('nav', 'back_home'))
    task.in_home_and_back = lambda: task.clicks.append(('nav', 'home'))
    return task


@contextmanager
def _window_clock(task):
    """将入口确认窗与弹窗稳定等待换成同一个假时钟，
    并让桩的 sleep 推进它、同时给当前帧换新身份（时间流逝=画面刷新）——
    窗耗尽/补点路径不必空转真实秒数，连续新帧确认也能按实况数到。
    click_entry_confirm 读 navigation.time，_stable_popup_button 读本任务模块的 time，
    两者必须同源，否则消失信号与稳定等待的时间线会对不上。"""
    from src.tasks import AbyssShadowsTask as abyss_module
    from src.tasks.mixins import navigation
    real_time, real_sleep = navigation.time, task.sleep
    real_abyss_time = abyss_module.time

    class Clock:
        t = 1000.0

        @staticmethod
        def time():
            return Clock.t

    def sleep(seconds):
        Clock.t += seconds
        # 浅拷贝换身份：不依赖帧类型（ndarray / FakeFrame 桩），同画面但已是「下一帧」。
        # 桩的 frame 是可写属性；真实任务的 frame 是只读属性（转发 executor.frame），改写执行器
        frame = task.frame
        refreshed = None if frame is None else copy(frame)
        try:
            task.frame = refreshed
        except AttributeError:
            task.executor.frame = refreshed

    navigation.time, abyss_module.time, task.sleep = Clock, Clock, sleep
    try:
        yield Clock
    finally:
        navigation.time, abyss_module.time, task.sleep = real_time, real_abyss_time, real_sleep


def _icon_center(region):
    """战报左列该区头像盘搜索框的中心（归一化）。"""
    x0, y0, x1, y1 = AbyssShadowsTask.REGION_ICON_BOXES[region]
    return (x0 + x1) / 2, (y0 + y1) / 2


@_requires_ok
class RegionStateTest(unittest.TestCase):
    """战报左列条目状态：红蛋/「封」两模板=该区已全部打完；头像原样与识别不出一律 None。"""

    def test_egg_and_sealed_mean_cleared(self):
        task = _fake_task()
        for name, want in (('Abyss_Red_Egg', 'egg'), ('Abyss_Region_Sealed', 'sealed')):
            task.features = [(*_icon_center('白藏主暗域'), name)]
            self.assertEqual(task.region_state('白藏主暗域'), want)

    def test_unfinished_or_unknown_is_none(self):
        task = _fake_task()
        self.assertIsNone(task.region_state('孔雀暗域'))       # 头像原样：两模板都不中
        task.features = [(*_icon_center('白藏主暗域'), 'Abyss_Red_Egg')]
        self.assertIsNone(task.region_state('孔雀暗域'))       # 别区的蛋不算本区
        task.features = [(0.5, 0.5, 'Abyss_Red_Egg')]
        self.assertIsNone(task.region_state('孔雀暗域'))       # 搜索框外的命中不算
        self.assertIsNone(task.region_state('未知暗域'))

    def test_search_uses_task_templates_box_and_threshold(self):
        """红蛋与封印只在指定分区的头像范围内匹配。"""
        task = _fake_task()
        seen = []

        def find_one(name, box=None, threshold=0, **kw):
            seen.append((name, box, threshold))
            return None

        task.find_one = find_one
        self.assertIsNone(task.region_state('黑豹暗域'))
        box = AbyssShadowsTask.REGION_ICON_BOXES['黑豹暗域']
        self.assertEqual(seen, [(name, box, threshold)
                                for name, (_, threshold) in AbyssShadowsTask.REGION_DONE_TEMPLATES.items()])

    def test_icon_boxes_one_per_region_and_disjoint(self):
        """四个区各一个搜索框，上下正好相接：一次模板命中只可能落进一个区的框。"""
        boxes = AbyssShadowsTask.REGION_ICON_BOXES
        self.assertEqual(set(boxes), set(AbyssShadowsTask.BOOK_POINTS))
        spans = sorted((y0, y1) for _, y0, _, y1 in boxes.values())
        self.assertEqual([s[1] for s in spans[:-1]], [s[0] for s in spans[1:]])

    def test_templates_registered_with_crop_files(self):
        """两模板在 coco 有分类，且仓库里有同名裁片（FeatureSet 以裁片覆盖 coco 图）。"""
        assets = os.path.join(REPO_ROOT, 'assets')
        with open(os.path.join(assets, 'coco_annotations.json'), encoding='utf-8') as f:
            names = {c['name'] for c in json.load(f)['categories']}
        crops = os.listdir(os.path.join(assets, 'templates'))
        for name in AbyssShadowsTask.REGION_DONE_TEMPLATES:
            self.assertIn(name, names)
            self.assertTrue(any(p.startswith(name + '_') for p in crops), name)


@_requires_ok
class SelectPageNavTest(unittest.TestCase):
    """入口：寮首页直入 / 神社排期卡兜底 → 选择页标题复核（click_entry_confirm 单源）。"""

    def test_direct_from_guild_home(self):
        """寮首页 OCR 到「狭间暗域」直接点入：底栏阴阳寮 + 卡片 + 标题复核。"""
        task = _fake_task()
        task.features = [LODGE]
        task.texts = [CARD]

        def on_click(kind, key):
            if kind == 'ocr' and key == '狭间暗域':
                task.texts.append(SELECT_TITLE)

        task.on_click = on_click
        self.assertTrue(task.abyss_select_page())
        self.assertIn(('box', 'YinYang_Lodge'), task.clicks)
        self.assertLess(task.clicks.index(('box', 'YinYang_Lodge')),
                        task.clicks.index(('ocr', '狭间暗域')))

    def test_shrine_board_fallback(self):
        """寮首页无入口：底栏神社 → 排期卡（首屏未见则下滑一屏后命中）。"""
        task = _fake_task()
        # 真实 swipe_relative 走框架输入通道（需 executor）；转发真实参数到桩并捕获
        # 方向向量（防滑反方向回归假绿）
        swiped = []
        task.swipe_relative = lambda x, y, to_x, to_y, duration=0, settle_time=0, **k: (
            swiped.append((x, y, to_x, to_y)), task._swipe(x, y, to_x, to_y, duration))
        task.features = [LODGE, (0.705, 0.91, 'YinYang_Shrine')]
        task.texts = []          # 寮首页无狭间入口；进神社后首屏也没有（swipe 后出现）
        state = {'in_shrine': False}

        def on_click(kind, key):
            if kind == 'feature' and key == 'YinYang_Shrine':
                state['in_shrine'] = True

        def on_swipe():
            if state['in_shrine']:
                task.texts.append(CARD)
                task.texts.append(SELECT_TITLE)   # 点卡后落选择页（第二次 wait_click 命中）

        task.on_click = on_click
        task.on_swipe = on_swipe
        self.assertTrue(task.abyss_select_page())
        self.assertIn(('feature', 'YinYang_Shrine'), task.clicks)
        self.assertEqual(task.swipes, 1)
        self.assertEqual(swiped, [(0.5, 0.75, 0.5, 0.45)])   # 方向锁定：向上滑一屏


@_requires_ok
class SelectStateTest(unittest.TestCase):
    """选择页开闭态：未开启+不代开=按完成收工；未开启+代开=切难度→开启→确认。"""

    def test_state_detection(self):
        task = _fake_task()
        task.texts = [SELECT_TITLE, OPEN_BTN]
        self.assertEqual(task.select_page_state(), 'closed')
        task.remove_text('开启')
        self.assertIsNone(task.select_page_state())
        task.texts.append(BOOK_PROGRESS)
        self.assertEqual(task.select_page_state(), 'open')
        task.texts = [BOOK_PROGRESS]
        self.assertIsNone(task.select_page_state())

    def test_closed_without_open_enable_ends_pass(self):
        task = _fake_task()
        task.config["Open Enable"] = False
        task.abyss_select_page = lambda: True
        task.texts = [OPEN_BTN, SELECT_TITLE]
        task.select_page_state = lambda: 'closed'
        opened = []
        task.open_activity = lambda: opened.append(1) or True
        self.assertTrue(task.run())
        self.assertEqual(opened, [])
        self.assertIn(('nav', 'back_home'), task.clicks)

    def test_open_enable_clicks_difficulty_then_open(self):
        task = _fake_task()
        task.config["Open Enable"] = True
        task.config["Difficulty"] = "难"
        task.abyss_select_page = lambda: True
        task.texts = [OPEN_BTN, SELECT_TITLE]

        def on_click(kind, key):
            if kind == 'rel' and key == task.DIFF_ARROW_POINT:
                task.texts.append(DIFF_MENU)
            elif kind == 'rel' and key == task.DIFF_POINTS['难']:
                task.remove_text('易普难极')
            elif kind == 'ocr' and key == '开启':
                task.texts += OPEN_PROMPT
            elif kind == 'box' and key == '确定':
                task.texts = [SELECT_TITLE, BOOK_PROGRESS]

        task.on_click = on_click
        task._hunt_loop = lambda resume=None: task.clicks.append(('nav', 'loop')) or True
        self.assertTrue(task.run())
        names = task.clicks
        self.assertIn(('rel', (0.565, 0.933)), names)      # 难度圆圈箭头（261/264 实测中心）
        self.assertIn(('rel', (0.516, 0.76)), names)       # 「难」圆标
        self.assertIn(('box', '确定'), names)
        self.assertLess(names.index(('rel', (0.516, 0.76))),
                        names.index(('ocr', '开启')))

    def test_open_activity_missing_confirm_fails(self):
        """无开启权限等：确认弹窗没出现 → open_activity False（run 传播为任务失败）。"""
        task = _fake_task()
        task.texts = [OPEN_BTN, DIFF_MENU]
        self.assertFalse(task.open_activity())
        self.assertIn(('ocr', '开启'), task.clicks)
        self.assertNotIn(('box', '确定'), task.clicks)

    def test_open_activity_missing_progress_fails(self):
        task = _fake_task()
        task.config['Difficulty'] = '难'
        task.texts = [OPEN_BTN, DIFF_MENU, *OPEN_PROMPT]
        task.on_click = lambda kind, key: task.texts.clear() if (kind, key) == ('box', '确定') else None
        self.assertFalse(task.open_activity())
        self.assertIn(('box', '确定'), task.clicks)

    def test_open_blocked_by_another_guild_activity_cancels(self):
        """点「确定」被「同一时间只能开启一个阴阳寮集体活动」挡住（寮里同时还有宴会、退治、道馆
        在进行）：提示压上来、弹窗不关，不再重点，点「取消」收场并写明原因，open_activity False。
        提示只停几秒，淡出以后照样收场。"""
        busy = (0.491, 0.330, '同一时间只能开启个阴阳寮集体活动。')   # OCR 吞了「一」
        for toast_life in (None, 1):
            with self.subTest(toast_life=toast_life):
                task = _fake_task()
                task.config['Difficulty'] = '难'
                warnings = []
                task.log_warning = lambda message, **_: warnings.append(message)
                task.texts = [OPEN_BTN, DIFF_MENU, *OPEN_PROMPT, EXIT_DIALOG[1]]

                def on_click(kind, key):
                    if key == '确定':
                        task.texts.append(busy)      # 开启被挡：提示压上来，弹窗不关
                    elif key == '取消':
                        task.texts.clear()           # 取消收场

                task.on_click = on_click
                with _window_clock(task):
                    real_sleep = task.sleep

                    def sleep(seconds):
                        real_sleep(seconds)
                        if toast_life and busy in task.texts:
                            task.texts.remove(busy)

                    task.sleep = sleep
                    self.assertFalse(task.open_activity())
                self.assertEqual(task.clicks.count(('box', '确定')), 1)
                self.assertEqual(task.clicks.count(('box', '取消')), 1)
                self.assertEqual(task.texts, [])
                self.assertTrue(any('别的集体活动' in message for message in warnings), warnings)
                self.assertFalse(any('未能关闭' in message for message in warnings), warnings)

    def test_an_open_prompt_that_will_not_close_is_cancelled(self):
        """点「确定」三次开启弹窗都还在（没被别的活动挡住，就是没开成）：告警、点「取消」收场，
        open_activity False，不把弹窗留在画面上。"""
        task = _fake_task()
        task.config['Difficulty'] = '难'
        warnings = []
        task.log_warning = lambda message, **_: warnings.append(message)
        task.texts = [OPEN_BTN, DIFF_MENU, *OPEN_PROMPT, EXIT_DIALOG[1]]
        task.on_click = lambda kind, key: task.texts.clear() if key == '取消' else None
        with _window_clock(task):
            self.assertFalse(task.open_activity())
        self.assertEqual(task.clicks.count(('box', '确定')), 3)
        self.assertEqual(task.clicks.count(('box', '取消')), 1)
        self.assertEqual(task.texts, [])
        self.assertTrue(any('没有开启' in message for message in warnings), warnings)

    def test_run_open_failure_returns_false(self):
        """开启失败 → run() False + 回主页收尾（调度记失败，当周可重试）。"""
        task = _fake_task()
        task.config["Open Enable"] = True
        task.abyss_select_page = lambda: True
        task.select_page_state = lambda: 'closed'
        task.open_activity = lambda: False
        self.assertFalse(task.run())
        self.assertIn(('nav', 'back_home'), task.clicks)


@_requires_ok
class PlanAndPickTest(unittest.TestCase):
    """战报排程：已击败章跳过、类型顺序、配额与「不打」跳过、补打判定。"""

    def test_plan_cards_seal_skip(self):
        task = _fake_task()
        e1 = task.CARDS[0]
        task.features = [(sum(e1['box'][::2]) / 2, sum(e1['box'][1::2]) / 2, 'Abyss_Sealed')]
        alive, all_dead = task.plan_cards()
        self.assertEqual(len(alive), 5)
        self.assertFalse(all_dead)
        self.assertNotIn(e1, alive)
        task.features = [(sum(c['box'][::2]) / 2, sum(c['box'][1::2]) / 2, 'Abyss_Sealed')
                         for c in task.CARDS]
        alive, all_dead = task.plan_cards()
        self.assertEqual((len(alive), all_dead), (0, True))

    def test_first_round_pick_order_and_skips(self):
        """阶段一候选：按「挑战顺序」排类型、同类型按卡位；名额满/不打/游戏侧耗尽/
        已占过名额/本次运行打过的怪不选；首扫跳过已知低血量，补扫不再跳。"""
        task = _fake_task()
        region = '神龙暗域'
        def pick(cards, defer):
            return [c['idx'] for c in task._pick_first_round(cards, region, defer)]
        self.assertEqual(pick(task.CARDS, True), [5, 3, 4, 0, 1, 2])      # 默认 首领→副将→精英
        task.config["Challenge Order"] = "1,2,3"
        self.assertEqual(pick(task.CARDS, True), [0, 1, 2, 3, 4, 5])
        task.config["Challenge Order"] = task.DEFAULT_TYPE_ORDER
        task.config.update(all_modes("打死为止"))
        self.assertEqual(pick(task.CARDS, True), [5, 3, 4, 0, 1, 2])
        task.config.update(all_modes("奖励挡位"))
        task._ledger.slots('elite')['used'] = 6                           # 精英名额满
        self.assertEqual(pick(task.CARDS, True), [5, 3, 4])
        task.config["General Tier"] = "不打"
        self.assertEqual(pick(task.CARDS, True), [5])
        task._type_exhausted.add('boss')                                   # 游戏侧耗尽
        self.assertEqual(pick(task.CARDS, True), [])
        task2 = _fake_task()
        task2._ledger.rec('神龙暗域#1', 'elite')['rw'] = True              # 已占过名额
        task2._fought_run.add('神龙暗域#2')                                # 本次运行打过
        task2._ledger.rec('神龙暗域#3', 'elite')['hp'] = 11.5             # 已知低血量
        def pick2(cards, defer):
            return [c['idx'] for c in task2._pick_first_round(cards, region, defer)]
        self.assertEqual(pick2(task2.CARDS, True), [5, 3, 4])              # 首扫：低血量延后
        self.assertEqual(pick2(task2.CARDS, False), [5, 3, 4, 2])          # 补扫：回头打

    def test_refight_pick_cheapest_gap_first(self):
        """回打候选：只选计入过奖励、未达标、未封顶、未放弃的；距下一档最近的排前。"""
        task = _fake_task()
        task.config.update({"Difficulty": "难", "Elite Tier": "5档"})   # 档位线=档位表原值，目标 5 档
        region = '神龙暗域'
        led = task._ledger
        led.fought('神龙暗域#1', 'elite', 16_000_000, reward=True)    # 距 3档(1748) 还差 148
        led.fought('神龙暗域#2', 'elite', 3_000_000, reward=True)     # 距 2档(437) 还差 137
        led.fought('神龙暗域#3', 'elite', 62_000_000, reward=True)    # 已过 5档
        led.fought('神龙暗域#4', 'general', 10, reward=False)   # 没占过奖励名额
        def pick():
            return [c['idx'] for c in task._pick_refight(task.CARDS, region)]
        self.assertEqual(pick(), [1, 0])
        task.config["Refight Cap"] = 1
        self.assertEqual(pick(), [])                            # 各只都已打过 1 场=封顶
        task.config["Refight Cap"] = 0
        led.monsters['神龙暗域#2']['stall'] = task.STALL_GIVEUP
        self.assertEqual(pick(), [0])                           # 读不到伤害放弃的不回打

    def test_region_sweep_pre_defers_per_type_thresholds(self):
        """区内首扫按战报血量预延后：各类阈值独立生效，阈值 0 的打死为止类型残血也照打。"""
        task = _fake_task()
        task.config.update({"Target Selection": "区内优先高血量",
                            "Elite Mode": "自定义成绩", "Elite Score": 1, "Elite Low HP Skip": "40",
                            "General Mode": "自定义成绩", "General Score": 1, "General Low HP Skip": "40",
                            "Boss Mode": "打死为止", "Refight Cap": 1, "After Round": "退出"})
        hp_map = {0: 10, 1: 80, 2: 30, 3: 20, 4: 90, 5: 15}
        task._alive_cards = lambda region: task.CARDS if region == '神龙暗域' else []
        task._report_card_hp = lambda card: hp_map[card['idx']]
        visits = []

        def fight(card, key, **kw):
            visits.append(key)
            hp = hp_map[card['idx']]
            if kw.get('defer_hp') and task._is_low_hp(hp, card['type']):
                return 'deferred', hp
            return 'ok', 10_000

        task.fight_card = fight
        deferred = set()
        self.assertTrue(task._round_pass(True, deferred))
        # 首领阈值自动=0：15% 照打并进入连打（上限 1 即止）；副将 90% 照打；精英 80% 照打
        self.assertEqual(visits, ['神龙暗域#6', '神龙暗域#5', '神龙暗域#2'])
        self.assertEqual(sorted(deferred), ['神龙暗域#1', '神龙暗域#3', '神龙暗域#4'])

    def test_refight_includes_tapped_low_hp(self):
        """占过奖励名额的残血怪仍可补分，按血量回打时保留类型和卡位的并列顺序。"""
        task = _fake_task()
        task.config.update({"Difficulty": "难", "Elite Tier": "5档"})   # 档位线=档位表原值，目标 5 档
        region = '神龙暗域'
        led = task._ledger
        led.fought('神龙暗域#1', 'elite', 16_000_000, reward=True)
        led.fought('神龙暗域#2', 'elite', 3_000_000, reward=True)
        led.monsters['神龙暗域#2']['hp'] = 11.5                 # 摸一下占过名额的残血怪
        def pick():
            return [c['idx'] for c in task._pick_refight(task.CARDS, region)]
        self.assertEqual(pick(), [1, 0])                        # 默认：残血怪照常回打（距 2 档最近）
        task.config["Low HP Tactic"] = "摸一下"
        self.assertEqual([c['idx'] for c in task._pick_refight(task.CARDS, region, by_gap=False)], [0, 1])
        task.config["Elite Low HP Skip"] = "0"
        self.assertEqual(pick(), [1, 0])

    def test_help_pick_skips_no_fight_types_and_capped(self):
        """帮打候选：「不打」的类型照旧不打；达连打上限的跳过。"""
        task = _fake_task()
        task.config.update({"Boss Tier": "不打", "Refight Cap": 1})
        task._ledger.fought('神龙暗域#4', 'general', 10, reward=True)
        self.assertEqual([c['idx'] for c in task._pick_help(task.CARDS, '神龙暗域')], [4, 0, 1, 2])

    def test_tier_target_modes(self):
        task = _fake_task()
        task.config.update({**all_modes("奖励挡位"), "Elite Tier": "2档",
                            "General Tier": "不打", "Boss Tier": "6档"})
        self.assertEqual(task._tier_target('elite'), 8_740_000)    # 双倍血量场次的玩家参考值
        self.assertEqual(task._tier_target('general'), 0)    # 不打
        self.assertEqual(task._tier_target('boss'), 350_420_000)   # 满档
        task.config["Difficulty"] = "难"
        self.assertEqual((task._tier_target('elite'), task._tier_target('boss')), (4_370_000, 175_210_000))
        task.config.update({**all_modes("自定义成绩"), "Elite Score": 800})
        self.assertEqual(task._tier_target('elite'), 8_000_000)
        task.config.update(all_modes("限时打满"))
        self.assertIsNone(task._tier_target('elite'))
        task.config.update(all_modes("打死为止"))
        self.assertIsNone(task._tier_target('boss'))
        # 三类各选各的模式，互不影响（Difficulty 此处已是难）
        task.config.update({"Elite Mode": "摸一下", "General Mode": "奖励挡位",
                            "Boss Mode": "自定义成绩", "General Tier": "2档", "Boss Score": 300})
        self.assertEqual([task._tier_target(t) for t in ('elite', 'general', 'boss')],
                         [1, 1_690_000, 3_000_000])

    def test_tier_bounds_scale_by_difficulty(self):
        """沿用已有的各难度估算目标和手动难度设置。"""
        task = _fake_task()
        task.config.update({"Elite Mode": "奖励挡位", "Elite Tier": "5档"})
        self.assertEqual(task._tier_bounds('elite'), [1, 8_740_000, 34_960_000, 61_160_000, 122_320_000])     # 默认极
        task.config["Difficulty"] = "难"
        self.assertEqual(task._tier_bounds('elite'), [1, 4_370_000, 17_480_000, 30_580_000, 61_160_000])     # 档位表原值
        self.assertEqual(task._tier_target('elite'), 61_160_000)
        task.config["Difficulty"] = "普"
        self.assertEqual(task._tier_bounds('elite'), [1, 2_880_000, 11_540_000, 20_180_000, 40_370_000])
        task.config["Difficulty"] = "易"
        self.assertEqual(task._tier_bounds('elite'), [1, 1_440_000, 5_770_000, 10_090_000, 20_180_000])
        task.config.update({"Tier Difficulty": "难"})                                 # 手动指定优先
        self.assertEqual(task._tier_target('elite'), 61_160_000)
        task.config["Tier Difficulty"] = "未来难度"
        self.assertEqual(task._tier_bounds('elite')[1], 8_740_000)                          # 未知难度按极保守处理

    def test_auto_low_hp_thresholds_follow_modes_and_targets(self):
        """自动阈值=目标伤害对怪物总血量的占比：剩余血量够不到目标的残血怪延后；
        摸一下只延后几乎必死的怪，打死为止不延后，限时打满沿用经验值。"""
        task = _fake_task()
        task.config["Difficulty"] = "难"                     # 精英总血量 3360 万、首领 13440 万
        task.config.update({"Elite Mode": "奖励挡位", "Elite Tier": "2档"})
        self.assertEqual(task._low_hp_threshold('elite'), 13)      # 437万 / 3360万
        task.config["Elite Tier"] = "3档"
        self.assertEqual(task._low_hp_threshold('elite'), 52)
        task.config["Elite Tier"] = "5档"                           # 目标超过怪物总血量：不延后
        self.assertEqual(task._low_hp_threshold('elite'), 0)
        task.config["Elite Tier"] = "不打"
        self.assertEqual(task._low_hp_threshold('elite'), 0)
        task.config.update({"Boss Mode": "奖励挡位", "Boss Tier": "4档"})
        self.assertEqual(task._low_hp_threshold('boss'), 32)        # 4381万 / 13440万
        # 自定义成绩按同一条公式
        task.config.update({"Elite Mode": "自定义成绩", "Elite Score": 800})
        self.assertEqual(task._low_hp_threshold('elite'), 23)       # 800万 / 3360万
        task.config["Elite Score"] = 4000                           # 超过总血量：不延后
        self.assertEqual(task._low_hp_threshold('elite'), 0)
        # 其余模式取固定档
        task.config.update({"Elite Mode": "摸一下", "General Mode": "限时打满", "Boss Mode": "打死为止"})
        self.assertEqual([task._low_hp_threshold(t) for t in ('elite', 'general', 'boss')], [10, 40, 0])
        # 目标与血量按同一难度缩放，占比与难度无关
        task.config["Difficulty"] = "极"
        task.config.update({"Elite Mode": "奖励挡位", "Elite Tier": "2档"})
        self.assertEqual(task._low_hp_threshold('elite'), 13)       # 874万 / 6720万

    def test_default_targets_and_random_rewards(self):
        task = _fake_task()
        self.assertEqual([task._tier_target(t) for t in ('elite', 'general', 'boss')],
                         [8_740_000, 16_820_000, 29_220_000])
        for card_type, tier in task.DEFAULT_TIERS.items():
            reward = task.TIER_REWARDS[card_type][int(tier[:-1]) - 1]
            self.assertEqual(reward[2], 2, card_type)

    def test_config_sub_configs_declaration(self):
        """每类模式各自联动档位/成绩参数，所有声明的选项均有帮助。"""
        stub = type('StubExecutor', (), {'scene': None})()
        task = AbyssShadowsTask(stub, None)
        options = {"奖励挡位", "自定义成绩", "限时打满", "打死为止", "摸一下"}
        for mode_key, tier_key, score_key in (("Elite Mode", "Elite Tier", "Elite Score"),
                                              ("General Mode", "General Tier", "General Score"),
                                              ("Boss Mode", "Boss Tier", "Boss Score")):
            spec = task.config_type[mode_key]
            self.assertEqual(set(spec["options"]), options)
            self.assertEqual(spec["sub_configs"], {"奖励挡位": [tier_key], "自定义成绩": [score_key]})
        for choice, keys in task.config_type["Elite Mode"]["sub_configs"].items():
            self.assertIn(choice, options)
            for key in keys:
                self.assertIn(key, task.default_config)
                self.assertIn(key, task.config_description)
        self.assertIn("Difficulty", task.default_config)
        self.assertEqual(task.config_type["Preset Enable"]["sub_configs"],
                         {True: ["Team Name", "Group Name", "翻页上限"]})
        for key in ("Team Name", "Group Name"):
            self.assertIn(key, task.default_config)
        # 三类模式默认同为奖励挡位；其余顶层配置默认值与声明齐备
        self.assertEqual([task.default_config[k] for k in ("Elite Mode", "General Mode", "Boss Mode")],
                         ["奖励挡位"] * 3)
        self.assertEqual(task.default_config["Target Selection"], task.TARGET_OPTIONS[1])
        self.assertEqual(task.default_config["After Round"], "回打达标后帮打")
        self.assertEqual(task.config_type["After Round"]["options"], task.AFTER_ROUND_OPTIONS)
        self.assertEqual([task.default_config[k] for k in
                          ("Elite Low HP Skip", "General Low HP Skip", "Boss Low HP Skip")], ["自动"] * 3)
        self.assertEqual(task.default_config["Challenge Order"], "3,2,1")
        self.assertEqual(task.default_config["Tier Difficulty"], "跟随挑战难度")
        self.assertNotIn("Challenge Order", task.config_type)
        # 默认档位和下拉档数。
        self.assertEqual([task.default_config[k] for k in ("Elite Tier", "General Tier", "Boss Tier")],
                         ["2档", "3档", "3档"])
        self.assertEqual([task.default_config[k] for k in ("Elite Tier", "General Tier", "Boss Tier")],
                         [task.DEFAULT_TIERS[k] for k in ('elite', 'general', 'boss')])
        self.assertEqual(task.config_type["Elite Tier"]["options"], ["不打", "1档", "2档", "3档", "4档", "5档"])
        self.assertEqual(task.config_type["General Tier"]["options"],
                         ["不打", "1档", "2档", "3档", "4档", "5档", "6档"])
        self.assertEqual(task.config_type["Boss Tier"]["options"], task.config_type["General Tier"]["options"])
        # 设置页每一行都要有描述（防改文案时整条被误删而静默留空）
        for key in task.default_config:
            if not key.startswith("_"):
                self.assertTrue(task.config_description.get(key), f'配置 {key} 缺少行描述')
        for card_type, key in task.TIER_KEYS.items():
            desc = task.config_description[key]
            self.assertIn('极难度双倍血量', desc)
            self.assertIn('1 档 1 点、', desc)
            for tier, bound in enumerate(task.TIER_DAMAGE[card_type][1:], 2):
                self.assertIn(f'{tier} 档 {bound * 2 // 10_000} 万', desc)
        for key in ("After Round", "Refight Cap", "Elite Low HP Skip", "Tier Difficulty"):
            self.assertIn(key, task.config_description)
            self.assertIn(key, task.config_type)

    def test_flow_chart_parses(self):
        """流程页 DSL 必须能被 GUI 渲染器解析（写错节点类型会让「流程」页签直接报解析失败）；
        README 渲染器逐行成块：续行以 '- ' 开头会被当成新列表项、竖线表格不支持。"""
        from src.ui.flow_dsl import normalize
        nodes = normalize(AbyssShadowsTask.FLOW_CHART)
        self.assertGreaterEqual(len(nodes), 5)
        self.assertEqual(nodes[0]['kind'], 'start')
        for line in AbyssShadowsTask.README.splitlines():
            self.assertFalse(line.strip().startswith('|'), 'README 不支持表格')
            if line.startswith(' '):
                self.assertFalse(line.lstrip().startswith(('- ', '## ')),
                                 f'续行会被当成新块：{line!r}')

    def test_readme_marks_and_covers_configs(self):
        """README 书写约定与配置覆盖：成对符号逐行闭合（渲染器逐行成块，跨行引号在界面上
        会断开）；无重复小节/列表项；《》只用于真实的配置译名或下拉选项值（游戏内文案用
        「」、强调用 **）；每个业务配置键都要被文档讲到（提到键名或其任一下拉选项）。"""
        import re
        import polib
        task = AbyssShadowsTask(type('StubExecutor', (), {'scene': None})(), None)
        lines = AbyssShadowsTask.README.splitlines()
        for i, line in enumerate(lines, 1):
            for a, b in (('「', '」'), ('《', '》'), ('**', '**')):
                self.assertEqual(line.count(a), line.count(b), f'README 第 {i} 行 {a}{b} 未闭合: {line!r}')
        for seq in ([ln for ln in lines if ln.startswith('## ')],
                    [ln for ln in lines if ln.lstrip().startswith('- ')]):
            self.assertEqual(len(seq), len(set(seq)), 'README 有重复小节或重复列表项')
        po = polib.pofile(os.path.join(REPO_ROOT, 'i18n', 'zh_CN', 'LC_MESSAGES', 'ok.po'))
        zh = {e.msgid: e.msgstr for e in po if e.msgstr}
        options = {o for typ in task.config_type.values() if isinstance(typ, dict)
                   for o in (typ.get('options') or [])}
        valid = {zh[k] for k in task.default_config if zh.get(k)} | {zh.get(o, o) for o in options}
        refs = re.findall(r'《([^《》\n]+)》', AbyssShadowsTask.README)
        self.assertGreater(len(refs), 10)
        self.assertEqual(sorted({r for r in refs if r not in valid}), [], '《》引用了不存在的配置/选项')
        generic = {'BattleTime', 'Green Enable', 'Evidence Shots', '翻页上限'}   # 继承的通用键
        for key in task.default_config:
            if not zh.get(key) or key in generic:
                continue
            mentioned = zh[key] in refs or any(
                o in refs for o in ((task.config_type.get(key) or {}).get('options') or []
                                    if isinstance(task.config_type.get(key), dict) else []))
            self.assertTrue(mentioned, f'README 未讲到配置 {key}（{zh[key]}）')

    def test_score_mode_editor_hides_and_restores_after_round_settings(self):
        from src.ui.task_settings_patch import TaskSettingsForm
        from ok.util.config import Config
        from tests.test_instances import _qapp

        app = _qapp()
        task = _vision_task()
        with tempfile.TemporaryDirectory() as folder:
            config = Config("AbyssShadowsTask", task.default_config, folder=folder)
            config["After Round"] = "帮打"
            config["Help Target Selection"] = "按卡位"   # 「低血量优先」仅按卡位帮打生效
            config["Help Low HP First"] = True
            form = TaskSettingsForm(task, config, task.default_config, task.config_description, task.config_type)
            rows = form.config_widget_by_key
            for setting, hidden in (("摸一下", True), ("奖励挡位", False)):
                for key in ("Elite Mode", "General Mode", "Boss Mode"):
                    row = rows[key]
                    row.combo_box.setCurrentIndex(row.options.index(setting))
                app.processEvents()
                self.assertEqual(config["Elite Mode"], setting)
                for key in ("After Round", "Help Low HP First", "Refight Cap", "Low HP Tactic"):
                    self.assertEqual(rows[key].isHidden(), hidden, key)
                self.assertFalse(rows["Challenge Order"].isHidden())
                self.assertEqual(config["After Round"], "帮打")
                self.assertIs(config["Help Low HP First"], True)
            # 任一类不是摸一下就保留打满一轮后；各类的档位/成绩行随自己的模式显隐
            rows["Elite Mode"].combo_box.setCurrentIndex(rows["Elite Mode"].options.index("摸一下"))
            app.processEvents()
            self.assertFalse(rows["After Round"].isHidden())
            self.assertTrue(rows["Elite Score"].isHidden())
            self.assertFalse(rows["General Tier"].isHidden())
            form.close()

    def test_flow_tables_mirror_tier_data(self):
        task = _fake_task()
        table, = task.FLOW_TABLES
        self.assertEqual(table['columns'],
                         ['档位', '难·成绩', '极·估算目标', '金币', '御魂', '随机奖励次数'])
        expected = []
        for card_type, name in task.TYPE_ZH.items():
            expected.append([name])
            estimates = task._tier_bounds(card_type)
            for i, reward in enumerate(task.TIER_REWARDS[card_type]):
                hard = f'{task.TIER_DAMAGE[card_type][i] // 10_000} 万' if i else '1 点'
                extreme = f'{estimates[i] // 10_000} 万' if i else '1 点'
                expected.append([f'{i + 1}档', hard, extreme,
                                 *(str(amount) for amount in reward)])
            self.assertIn(f'{name} {task.DEFAULT_TIERS[card_type][:-1]} 档', table['note'])
        self.assertEqual(table['rows'], expected)
        draws = {k: [r[2] for r in v] for k, v in task.TIER_REWARDS.items()}
        self.assertEqual(draws, {'elite': [1, 2, 2, 2, 3], 'general': [1, 1, 2, 2, 3, 3],
                                 'boss': [2, 2, 2, 3, 3, 3]})
        for word in ('难模式奖励表', '双倍血量场次', '估算'):
            self.assertIn(word, table['note'])

    def test_compiled_english_options_and_descriptions(self):
        from gettext import translation

        tr = translation('ok', localedir=Path(REPO_ROOT) / 'i18n', languages=['en_US']).gettext
        task = _vision_task()
        texts = [task.name, task.description, *task.config_description.values()]
        for spec in task.config_type.values():
            if isinstance(spec, dict):
                texts.extend(spec.get('options', []))
        for source in set(texts):
            with self.subTest(source=source):
                self.assertFalse(re.search(r'[\u4e00-\u9fff]', tr(source)))

    def test_flow_page_renders_with_tables(self):
        """「流程」页签整页可渲染（说明 + 档位表 + 流程图），带表比不带表高。"""
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from src.ui.flowchart import render_flow_png
        T = AbyssShadowsTask
        with tempfile.TemporaryDirectory() as d:
            plain = os.path.join(d, 'plain.png')
            full = os.path.join(d, 'full.png')
            saved1, h1 = render_flow_png(T.FLOW_CHART, plain, readme=T.README, scale=0.5)
            saved2, h2 = render_flow_png(T.FLOW_CHART, full, readme=T.README, scale=0.5,
                                         tables=T.FLOW_TABLES)
        self.assertTrue(saved1 and saved2)
        self.assertGreater(h2 - h1, 400)


@_requires_ok
class BarMaxHpTest(unittest.TestCase):
    """顶栏主怪血条解析：真实战斗帧的两种读法都认，非战斗页与对不上已知血量的读数不认。"""

    def test_real_battle_frame_reads(self):
        from src.tasks.abyss_vision import bar_max_hp
        # 三张真实战斗帧在 BOSS_HP_BOX 下的 OCR 原样输出（含同框的无关块）
        self.assertEqual(bar_max_hp(['49', '59532328/67200000', '不懈努力'], 'elite'), 67200000)
        self.assertEqual(bar_max_hp(['40', '38968591/67200000', '远乡的梦之', '米', 'V'], 'elite'),
                         67200000)
        # 紧框形态：斜杠被读成 7 粘成一长串（上限在串尾，按已知血量后缀匹配）
        self.assertEqual(bar_max_hp(['53558917767200000', '米'], 'elite'), 67200000)
        self.assertEqual(bar_max_hp(['389685917134400000'], 'boss'), 134400000)
        self.assertEqual(bar_max_hp(['53558917780640000'], 'elite'), 80640000)    # 极·倍率 1.2
        self.assertEqual(bar_max_hp(['1234567890/1344000000'], 'boss', known_only=True), 1344000000)

    def test_non_battle_and_unknown_reads_rejected(self):
        from src.tasks.abyss_vision import bar_max_hp
        # 同一框在场景/大地图/结算页的真实读数：只有标题与人名
        for texts in (['神龙暗域', '小徐徐博硕'], ['集结'], ['日师帝释天'], [], ['', None]):
            self.assertIsNone(bar_max_hp(texts, 'elite'), texts)
        # 小怪血条、没有斜杠的长串、位数不够：都不是主怪血条
        for texts in (['345678/1200000'], ['12345678'], ['12/345'], ['1/6720000']):
            self.assertIsNone(bar_max_hp(texts, 'elite'), texts)
        # 带斜杠的读数只要是「难的 2 倍起」就认（极的倍率不限定在 0.2 的整数倍）
        self.assertEqual(bar_max_hp(['59532328/71234567'], 'elite'), 71234567)

    def test_known_hp_per_type_and_difficulty(self):
        from src.tasks.abyss_vision import bar_max_hp, hp_base
        self.assertEqual([hp_base(t) for t in ('elite', 'general', 'boss')],
                         [33600000, 67200000, 134400000])
        # 易/普/难 = 难难度血量的 0.33/0.66/1 倍（容差 1.5%）；极 = 2 倍×倍率（不低于 1.95 倍）
        for t in ('elite', 'general', 'boss'):
            base = hp_base(t)
            for s in (0.33, 0.66, 1.0):
                hp = int(round(base * s))
                self.assertEqual(bar_max_hp([f'1234567/{hp}'], t), hp, (t, s))
                self.assertEqual(bar_max_hp([f'1234567/{hp + 1234}'], t), hp + 1234, (t, s))
                self.assertEqual(bar_max_hp([f'{hp}/12345'], t), None)          # 数字在斜杠左侧=当前血量，不是上限
            for a in (1.0, 1.2, 2.0):
                hp = int(round(base * 2 * a))
                self.assertEqual(bar_max_hp([f'1/{hp}'], t), hp, (t, a))
            self.assertIsNone(bar_max_hp([f'1/{int(base * 1.5)}'], t))      # 介于难与极之间：没有这种血量
            self.assertIsNone(bar_max_hp([f'1/{int(base * 0.5)}'], t))      # 介于普与难之间
            self.assertIsNone(bar_max_hp([f'1/{int(base * 1.1)}'], t))      # 离「难」差一成：超容差


@_requires_ok
class BattleScoreTargetTest(unittest.TestCase):
    def test_score_exit_uses_configured_target_at_different_max_hp(self):
        for bar in ('29532328/33600000', '59532328/67200000', '74000000/80640000', ''):
            with self.subTest(bar=bar):
                task = _fake_task()
                task.config.update({"Elite Mode": "奖励挡位", "Tier Difficulty": "难", "Elite Tier": "2档"})
                task.texts = [(0.5, 0.044, bar), SCORE_LABEL, SCORE_NUM]

                def on_click(kind, key):
                    k = (round(key[0], 3), round(key[1], 3)) if kind == 'rel' else key
                    if kind == 'rel' and k == EXIT_CENTER:
                        task.texts.extend(EXIT_DIALOG)
                    elif kind == 'box' and key == '确定':
                        task.texts = [SETTLE_TXT, DAMAGE_NUM, TIP]   # 点中确认弹窗消失（消失信号口径）
                    elif kind == 'rel' and k == CONTINUE_CENTER:
                        task.texts.clear()

                task.on_click = on_click
                # 保留三次当前成绩，第四次轮询保底自然结算，防止测试空等。
                waits = []
                def sleep(seconds):
                    waits.append(seconds)
                    if len(waits) >= 3:
                        task.texts.extend([SETTLE_TXT, DAMAGE_NUM, TIP])
                task.sleep = sleep
                self.assertEqual(task._battle_watch({'type': 'elite'}, '神龙暗域#1'), (True, 64_363_257))
                self.assertEqual(task.clicks.count(('rel', EXIT_CENTER)), 1)

    def test_fight_target_overrides(self):
        task = _fake_task()
        self.assertEqual(task._fight_target('elite', '神龙暗域#1'), 8_740_000)
        self.assertIsNone(task._fight_target('elite', '神龙暗域#1', early_exit=False))
        self.assertEqual(task._fight_target('elite', '神龙暗域#1', tap=True), 1)
        task.config.update({"Elite Mode": "自定义成绩", "Elite Score": 702})
        self.assertEqual(task._fight_target('elite', '神龙暗域#1'), 7_020_000)

    def test_refight_only_needs_remaining_points_for_this_monster(self):
        task = _fake_task()
        key = '神龙暗域#1'
        task._ledger.fought(key, 'elite', 8_739_999, reward=True)
        self.assertEqual(task._fight_target('elite', key), 1)
        self.assertEqual(task._fight_target('elite', '神龙暗域#2'), 8_740_000)
        task.config.update({"Elite Mode": "自定义成绩", "Elite Score": 874})
        self.assertEqual(task._fight_target('elite', key), 1)
        task._ledger.fought(key, 'elite', 1, reward=True)
        self.assertEqual(task._fight_target('elite', key), 0)
        self.assertEqual(task._pick_refight(task.CARDS, '神龙暗域'), [])
        self.assertIsNone(task._fight_target('elite', key, early_exit=False))

    def test_refight_settles_when_last_point_is_earned(self):
        task = _fake_task()
        key = '神龙暗域#1'
        task._ledger.fought(key, 'elite', 8_739_999, reward=True)
        task.texts = [CHALLENGE_BTN]

        def start(button, card_type, require_reward):
            task.texts = [SCORE_LABEL, (0.162, 0.186, '1')]
            return 'battle'

        def click(kind, value):
            k = (round(value[0], 3), round(value[1], 3)) if kind == 'rel' else value
            if kind == 'rel' and k == EXIT_CENTER:
                task.texts.extend(EXIT_DIALOG)
            elif kind == 'box' and value == '确定':
                task.texts = [SETTLE_TXT, (0.508, 0.657, '1'), TIP]   # 点中确认弹窗消失
            elif kind == 'rel' and k == CONTINUE_CENTER:
                task.texts.clear()

        task._start_challenge = start
        task.change_auto = lambda: None
        task.on_click = click
        sleeps = []
        task.sleep = lambda s: sleeps.append(s)   # 确认窗轮询会带 0.3~0.6s 小睡，只校验整秒等待
        self.assertEqual(task._fight_from_page(task.CARDS[0], key), ('ok', 1))
        self.assertEqual([s for s in sleeps if s >= 1], [1, 1])
        self.assertEqual(task.clicks.count(('rel', EXIT_CENTER)), 1)


@_requires_ok
class SharedSourceWiringTest(unittest.TestCase):
    """狭间接入共享单源的回归：战报入口走 click_entry_confirm、奖励弹窗走基类公共框、
    整数配置走 _num_config 容错。"""

    REPORT_ANCHOR = (0.305, 0.236, '怪物分布')
    REPORT_BTN = (0.954, 0.588, '战报')

    def _report_task(self, texts):
        task = _fake_task()
        task.texts = list(texts)
        task.warnings = []
        task.log_warning = lambda msg, **kw: task.warnings.append(msg)
        return task

    def test_open_report_already_open_passes_through(self):
        task = self._report_task([self.REPORT_ANCHOR])
        self.assertTrue(task._open_report())
        self.assertEqual(task.clicks, [])          # 已在战报页：零点击直通

    def test_open_report_clicks_then_confirms_anchor(self):
        task = self._report_task([self.REPORT_BTN])

        def on_click(kind, key):
            if kind == 'box' and key == '战报':
                task.texts.append(self.REPORT_ANCHOR)

        task.on_click = on_click
        self.assertTrue(task._open_report())
        self.assertEqual(task.clicks, [('box', '战报')])

    def test_open_report_swallows_first_click_then_reclicks(self):
        """首点被吞（确认窗内锚点没出现）→ 自动补点一次，第二次生效。"""
        task = self._report_task([self.REPORT_BTN])
        clicks = {'n': 0}

        def on_click(kind, key):
            if kind == 'box' and key == '战报':
                clicks['n'] += 1
                if clicks['n'] == 2:
                    task.texts.append(self.REPORT_ANCHOR)

        task.on_click = on_click
        with _window_clock(task):
            self.assertTrue(task._open_report())
        self.assertEqual((clicks['n'], task.warnings), (2, []))

    def test_open_report_never_opens_fails(self):
        """两轮（各带补点）后战报页仍不出现 → False 告警；战报按钮本身不在则
        全程无点击也只告警一次。"""
        task = self._report_task([self.REPORT_BTN])
        with _window_clock(task):
            self.assertFalse(task._open_report())
        self.assertEqual(task.clicks.count(('box', '战报')), 4)
        self.assertEqual(len(task.warnings), 1)
        task = self._report_task([])
        with _window_clock(task):
            self.assertFalse(task._open_report())
        self.assertEqual(task.clicks, [])
        self.assertEqual(len(task.warnings), 1)

    def test_open_report_clicks_button_upper_band(self):
        """「战报」OCR 框下段在游戏响应区外（点穿到地图会让角色走动）：
        落点必须锁在框内上段，不得回到框内均匀散布。"""
        task = self._report_task([self.REPORT_BTN])
        bands = []
        real_click_box = task.click_box

        def click_box(b, **kw):
            bands.append(kw.get('relative_y'))
            return real_click_box(b, **kw)

        def on_click(kind, key):
            if kind == 'box' and key == '战报':
                task.texts.append(self.REPORT_ANCHOR)

        task.click_box = click_box
        task.on_click = on_click
        self.assertTrue(task._open_report())
        self.assertEqual(task.clicks, [('box', '战报')])
        self.assertLessEqual(bands[0], 0.4)

    def _switch_task(self, on_click=None):
        """战报页已开、人在神龙暗域；点左列条目后的状态迁移由 on_click 给定。"""
        task = self._report_task([self.REPORT_ANCHOR, (0.5, 0.044, '神龙暗域')])
        task.on_click = on_click
        task.selected_region = '神龙暗域'
        task._report_region_selected = lambda region: task.selected_region == region
        return task

    def test_switch_region_confirms_report_selection(self):
        """点击左列条目后，角色位置不变，战报切换到白藏主。"""
        entry = AbyssShadowsTask.SIDE_POINTS['白藏主暗域']

        def on_click(kind, key):
            if kind == 'rel' and key == entry:
                task.selected_region = '白藏主暗域'

        task = self._switch_task(on_click)
        with _window_clock(task):
            self.assertTrue(task._switch_region_via_report('白藏主暗域'))
        self.assertEqual([c for c in task.clicks if c[0] == 'rel'], [('rel', (0.128, 0.679))])
        self.assertEqual(task.warnings, [])

    def test_switch_egg_after_missed_state_returns_done(self):
        """点分区时弹出奖励并出现「封」，关弹窗后跳过该区。"""
        entry = AbyssShadowsTask.SIDE_POINTS['白藏主暗域']

        def on_click(kind, key):
            if kind == 'rel' and key == entry:     # 首点/补点都落在红蛋条目上
                task.texts = [self.REPORT_ANCHOR, (0.5, 0.217, '获得奖励')]
                task.features = [(*_icon_center('白藏主暗域'), 'Abyss_Region_Sealed')]
            elif kind == 'rel':                    # 点底部空白关弹窗
                task.texts = [self.REPORT_ANCHOR]

        task = self._switch_task(on_click)
        with _window_clock(task):
            self.assertEqual(task._switch_region_via_report('白藏主暗域'), 'done')
        rel = [c[1] for c in task.clicks if c[0] == 'rel']
        self.assertEqual(rel, [entry, (0.6, 0.925)])

    def test_switch_failure_without_cleared_state_fails(self):
        """点击被吞、条目也不是红蛋/「封」：补点一次仍没到 → 照旧「切区没到」判 False。"""
        task = self._switch_task()
        with _window_clock(task):
            self.assertFalse(task._switch_region_via_report('白藏主暗域'))
        self.assertEqual([c for c in task.clicks if c[0] == 'rel'], [('rel', (0.128, 0.679))] * 2)
        self.assertEqual(task.warnings, ['战报未选中白藏主暗域'])

    def test_dismiss_gain_popup_shared_box_bottom_tap(self):
        """「获得奖励」弹窗（点到红蛋条目触发的暗域奖励）：标题在卷轴型（靠上）/面板型（居中）两种
        竖直位置都认——基类公共框；点本场景底部空白，关掉即停。不在场不点。"""
        task = _fake_task()
        self.assertIsNone(task._dismiss_gain_popup())
        self.assertEqual(task.clicks, [])
        for cy in (0.217, 0.345):
            task.texts = [(0.5, cy, '获得奖励')]
            task.on_click = lambda kind, key: setattr(task, 'texts', [])
            self.assertTrue(task._dismiss_gain_popup())
        self.assertEqual([c for c in task.clicks if c[0] == 'rel'], [('rel', (0.6, 0.925))] * 2)
        task.texts = [(0.5, 0.217, '奖励')]             # 宿主页的「奖励」类文字：不算弹窗
        task.on_click = None
        self.assertIsNone(task._dismiss_gain_popup())

    def test_int_config_tolerant(self):
        task = _fake_task()
        warnings = []
        task.log_warning = warnings.append
        for raw, want in ((30, 30), ('45', 45), (0, 0)):
            task.config["Refight Cap"] = raw
            self.assertEqual(task._refight_cap(), want, raw)
        for raw in (None, 'abc', -5, 101, True, 0.8, float('nan'), float('inf')):
            task.config["Refight Cap"] = raw
            self.assertEqual(task._refight_cap(), 0)
        self.assertEqual(len(warnings), 1)
        task.config.update({"Elite Mode": "自定义成绩", "Elite Score": "abc"})
        self.assertEqual(task._tier_target('elite'), 0)        # 非数字=不打该类型
        task.config["Elite Score"] = 312
        self.assertEqual(task._tier_target('elite'), 3_120_000)
        # 每类延后阈值：手动值直读；非法值按自动推导并只告警一次
        task.config.update({**all_modes("奖励挡位"), "Elite Tier": "2档"})
        for raw, want in (('35', 35), ('0', 0), ('100', 100), (20, 20)):
            task.config["Elite Low HP Skip"] = raw
            self.assertEqual(task._low_hp_threshold('elite'), want, raw)
        for raw in ('abc', -5, 101, None):
            task.config["Elite Low HP Skip"] = raw
            self.assertEqual(task._low_hp_threshold('elite'), 13)   # 自动：2 档 874万 / 6720万
        # Refight Cap、Elite Score、精英延后阈值各在首次非法时告警一次
        self.assertEqual(len(warnings), 3)


@_requires_ok
class LedgerTest(unittest.TestCase):
    """个人账本的按日持久化、奖励名额和怪物记录。"""

    def test_unreadable_monster_map_reopens_first_round(self):
        ledger = AbyssLedger({'p1_done': True, 'monsters': None, 'slots': {'elite': {'used': 2}}})
        self.assertFalse(ledger.data['p1_done'])
        self.assertEqual(ledger.used('elite'), 2)

    def _ledger_task(self, folder, day):
        """账本落盘走真实文件（临时目录）；游戏日由测试给定。"""
        task = _fake_task()
        task.day_state_path = lambda name: os.path.join(folder, name)
        task._game_day = lambda: day
        task._ledger_fresh = False
        task._ledger_save = lambda: AbyssShadowsTask._ledger_save(task)   # 撤掉夹具的「不落盘」桩
        return task

    def test_round_trip_and_scope(self):
        with tempfile.TemporaryDirectory() as d:
            today = date(2030, 1, 1).isoformat()          # 账本键：任意固定「今日」
            tomorrow = date(2030, 1, 2).isoformat()
            task = self._ledger_task(d, today)
            task._ledger_load()
            led = task._ledger                                   # 文件缺失=空账本
            self.assertTrue(led.fought('神龙暗域#1', 'elite', 312, reward=True))
            self.assertFalse(led.fought('神龙暗域#1', 'elite', 298, reward=True))   # 同怪不重复占名额
            led.fought('神龙暗域#2', 'elite', 100, reward=False)
            led.data['p1_done'] = True
            led.data['p1_types'] = list(task.QUOTA)
            task._ledger_save()
            self.assertNotIn('day', led.data)                    # 日戳只进文件，不混进内存账本
            self.assertFalse(os.path.exists(os.path.join(d, 'abyss_ledger.json.tmp')))   # 原子写不留临时文件
            task._ledger_load()
            again = task._ledger
            self.assertEqual((again.used('elite'), again.open_slots('elite', 6)), (1, 5))
            rec = again.monsters['神龙暗域#1']
            self.assertEqual((rec['fights'], AbyssLedger.total(rec), rec['rw']), (2, 610, True))
            self.assertTrue(again.data['p1_done'])
            other = self._ledger_task(d, tomorrow)
            other._ledger_load()
            self.assertEqual(other._ledger.used('elite'), 0)   # 隔日失效
            path = os.path.join(d, 'abyss_ledger.json')
            with open(path, 'w', encoding='utf-8') as f:
                f.write('{bad')
            task._ledger_load()
            self.assertEqual(task._ledger.used('elite'), 0)    # 损坏从空起步
            stale = dict(again.data, version=999)              # 内容有效但结构版本不符
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(stale, f, ensure_ascii=False)
            task._ledger_load()
            self.assertEqual(task._ledger.used('elite'), 0)    # 旧结构存档按无效处理
            malformed = dict(again.data, slots=None, monsters={'坏记录': None})
            task._ledger_save()
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(dict(malformed, day=today, version=AbyssLedger.VERSION), f,
                          ensure_ascii=False)
            task._ledger_load()
            self.assertEqual(task._ledger.used('elite'), 0)    # 损坏字段按空结构恢复
            self.assertEqual(task._ledger.monsters, {})
            partial = dict(again.data, slots={'elite': {'used': 'bad'}},
                           monsters={'可用记录': {'type': 'elite', 'fights': 2,
                                                'dmg': [10, 'bad'], 'rw': True},
                                     '坏记录': {'type': 'unknown'}}, p1_done='true')
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(dict(partial, day=today, version=AbyssLedger.VERSION), f,
                          ensure_ascii=False)
            task._ledger_load()
            self.assertEqual(task._ledger.used('elite'), 1)
            self.assertFalse(task._ledger.data['p1_done'])
            self.assertEqual(AbyssLedger.total(task._ledger.monsters['可用记录']), 10)
            self.assertEqual(task._ledger.monsters['可用记录']['fights'], 2)
            self.assertNotIn('坏记录', task._ledger.monsters)

    def test_v1_scores_are_converted_once_and_preserve_reward_slots(self):
        with tempfile.TemporaryDirectory() as folder:
            task = self._ledger_task(folder, '2030-01-01')
            key = '神龙暗域#1'
            old = {'version': 1, 'p1_done': True, 'slots': {'elite': {'used': 1}},
                   'monsters': {key: {'type': 'elite', 'rw': True, 'fights': 2, 'dmg': [312, 298]}}}
            task.save_day_state(task.day_state_path('abyss_ledger.json'), old, task._game_day())
            task._ledger_load()
            self.assertEqual(task._ledger.monsters[key]['dmg'], [3_120_000, 2_980_000])
            self.assertFalse(task._ledger.data['p1_done'])  # 旧账本未记录首轮扫过的类型。
            task._ledger.fought(key, 'elite', 1, reward=True)
            task._ledger_save()
            task._ledger_load()
            self.assertEqual(task._ledger.total(task._ledger.monsters[key]), 6_100_001)
            self.assertEqual(task._ledger.used('elite'), 1)

    def test_fresh_flag_starts_empty_even_with_valid_file(self):
        """本任务刚开启活动=新一场：盘上有当日的有效账本也不沿用，从空起步。"""
        with tempfile.TemporaryDirectory() as d:
            today = date(2030, 1, 1).isoformat()
            task = self._ledger_task(d, today)
            task._ledger_load()
            task._ledger.fought('神龙暗域#1', 'elite', 312, reward=True)
            task._ledger_save()
            task._ledger_fresh = True
            task._ledger_load()
            self.assertEqual(task._ledger.used('elite'), 0)
            self.assertFalse(task._ledger_fresh)
            task._ledger_load()
            self.assertEqual(task._ledger.used('elite'), 0)    # 首战前重启也从新活动续算

    def test_enabling_an_unchecked_type_reopens_only_with_available_rewards(self):
        with tempfile.TemporaryDirectory() as folder:
            task = self._ledger_task(folder, '2030-01-01')
            task.config.update({"General Tier": "不打", "Boss Tier": "不打"})
            task._ledger_load()
            task._alive_cards = lambda region: []
            self.assertTrue(task._first_round())
            task._ledger_load()
            self.assertTrue(task._ledger.data['p1_done'])
            task.config["Boss Tier"] = "1档"
            task._ledger_load()
            self.assertFalse(task._ledger.data['p1_done'])
            task._ledger.data['p1_done'] = True
            task._ledger.close_type('boss', 2)
            task._ledger_save()
            task._ledger_load()
            self.assertTrue(task._ledger.data['p1_done'])

    def test_legacy_completion_without_type_list_preserves_earned_rewards(self):
        with tempfile.TemporaryDirectory() as folder:
            task = self._ledger_task(folder, '2030-01-01')
            task._ledger_load()
            task._ledger.fought('神龙暗域#1', 'elite', 200, reward=True)
            task._ledger.data['p1_done'] = True
            task._ledger_save()
            task._ledger_load()
            self.assertFalse(task._ledger.data['p1_done'])
            self.assertTrue(task._ledger.monsters['神龙暗域#1']['rw'])
            self.assertEqual(task._ledger.used('elite'), 1)

    def test_identity_lost_and_close(self):
        led = AbyssLedger()
        led.fought('神龙暗域#1', 'elite', 10, reward=True)
        led.fought('神龙暗域#3', 'elite', 10, reward=True)
        led.fought('神龙暗域#4', 'general', 10, reward=True)
        led.identity_lost('elite', 3)            # 游戏侧已用 3：精英记录作废、名额重建
        self.assertEqual(led.used('elite'), 3)
        self.assertEqual([k for k, v in led.monsters.items() if v['type'] == 'elite'], [])
        self.assertIn('神龙暗域#4', led.monsters)  # 其他类型记录保留
        led.close_type('boss', 2)
        self.assertEqual(led.open_slots('boss', 2), 0)
        led.set_total('general', 5)               # 游戏侧名额与内置不一致以游戏侧为准
        self.assertEqual(led.open_slots('general', 4), 4)

    def test_progress_displays_reported_quota(self):
        task = _fake_task()
        updates = {}
        task.info_set = updates.__setitem__
        task._ledger.set_total('general', 5)
        task._ledger.fought('神龙暗域#4', 'general', 10, reward=True)
        task._progress('神龙暗域')
        self.assertIn('副将 1/5', updates['步骤'])


@_requires_ok
class FightFlowTest(unittest.TestCase):
    """fight_card 全链：目标达标提前退出→结算读数→点继续；点卡不开页判死。"""

    def _battle_task(self, mode="奖励挡位", tier="2档"):
        task = _fake_task()
        task.config.update({"Elite Mode": mode, "Elite Tier": tier, "BattleTime": 240,
                            "Difficulty": "难"})        # 档位线=档位表原值（精英 2 档 437 万）
        task._open_report = lambda: True            # 点卡前「确保战报开着」在战斗夹具里直通
        task._accum = {}
        task.texts = [TAG, GO_BTN]
        task.change_auto_calls = 0
        task.change_auto = lambda: setattr(task, 'change_auto_calls', task.change_auto_calls + 1)
        return task

    def test_target_reached_exits_and_settles(self):
        """精英 2 档（437 万）：前往→走图变挑战→点挑战→当前成绩 500 万≥目标 →
        左上退出 → 确认弹窗 → 结算 6436 万 → 继续（同区前往两段式全链）。"""
        task = self._battle_task()
        task.texts.extend([SCORE_LABEL, SCORE_NUM])
        order = []

        def on_click(kind, key):
            k = (round(key[0], 3), round(key[1], 3)) if kind == 'rel' else key
            if kind == 'box' and key == '前往':
                order.append('go')
                task.texts.append(CHALLENGE_BTN)     # 同区走图后按钮变「挑战」
            elif kind == 'box' and key == '挑战':
                order.append('challenge')
                task.texts = [SCORE_LABEL, SCORE_NUM, BATTLE_HP]
            elif kind == 'rel' and k == EXIT_CENTER:
                order.append('exit')
                task.texts.extend(EXIT_DIALOG)
            elif kind == 'box' and key == '确定':
                order.append('ok')
                task.texts = [SETTLE_TXT, DAMAGE_NUM, TIP]   # 点中确认弹窗消失（消失信号口径）
            elif kind == 'rel' and k == CONTINUE_CENTER:
                task.texts.clear()

        task.on_click = on_click
        status, damage = task.fight_card(task.CARDS[0], '神龙暗域#1')
        self.assertEqual((status, damage), ('ok', 64_363_257))
        self.assertEqual(order, ['go', 'challenge', 'exit', 'ok'])
        names = task.clicks
        self.assertIn(('box', '前往'), names)
        self.assertIn(('box', '挑战'), names)
        self.assertLess(names.index(('box', '前往')), names.index(('box', '挑战')))
        self.assertEqual(names.count(('rel', EXIT_CENTER)), 1)
        self.assertIn(('box', '确定'), names)
        self.assertLess(names.index(('rel', EXIT_CENTER)), names.index(('box', '确定')))
        self.assertIn(('rel', CONTINUE_CENTER), names)
        self.assertEqual(task.change_auto_calls, 1)

    def test_phase_ended_never_records_a_fight(self):
        for path in ('direct', 'walk', 'no_reward'):
            with self.subTest(path=path):
                task = self._battle_task(mode='限时打满')
                task.texts = [TAG, GO_BTN if path == 'walk' else CHALLENGE_BTN]
                ended = (0.5, 0.33, '挑战阶段已束')

                def click(kind, key):
                    if kind == 'box' and key == '前往':
                        task.texts = [TAG, CHALLENGE_BTN]
                    elif kind == 'box' and key == '挑战':
                        if path == 'no_reward':
                            task.texts = [TAG, CHALLENGE_BTN, (0.5, 0.39, '无法获得奖励'), CONFIRM]
                        else:
                            task.texts = [TAG, CHALLENGE_BTN, ended]
                    elif kind == 'box' and key == '确定':   # 弹窗确认改走同帧派发 click_box
                        task.texts = [TAG, CHALLENGE_BTN, ended]

                task.on_click = click
                task._battle_watch = lambda *args, **kw: self.fail('被拒绝的挑战不应等结算')
                self.assertEqual(task._fight_once('神龙暗域', task.CARDS[0]), 'finish')
                self.assertTrue(task._finish)
                self.assertEqual(task.change_auto_calls, 0)
                record = task._ledger.rec('神龙暗域#1', 'elite')
                self.assertEqual((record['fights'], record['dmg'], record['rw']), (0, [], False))
                self.assertEqual(task.clicks.count(('box', '挑战')), 1)

    def test_rate_limit_has_at_most_one_retry(self):
        for after_cooldown, expected, clicks in (
                ('busy', 'failed', 1), ('still_blocked', 'failed', 2), ('finish', 'finish', 1),
                ('battle', 'ok', 1), ('retry_allowed', 'ok', 2)):
            with self.subTest(after_cooldown=after_cooldown):
                task = self._battle_task(mode='限时打满')
                task.texts = [TAG, CHALLENGE_BTN]
                busy = (0.5, 0.33, '请勿频繁点击')

                def click(kind, key):
                    if kind == 'box' and key == '挑战':
                        task.texts = ([BATTLE_HP] if after_cooldown == 'retry_allowed'
                                      and task.clicks.count(('box', '挑战')) == 2 else [TAG, CHALLENGE_BTN, busy])

                def sleep(seconds):
                    if seconds == 3:      # 限频冷却整秒等待驱动状态；补点轮询的小睡不动场景
                        task.texts = {'busy': [TAG, CHALLENGE_BTN, busy],
                                      'finish': [TAG, CHALLENGE_BTN, (0.5, 0.33, '挑战阶段已结束')],
                                      'battle': [BATTLE_HP]}.get(after_cooldown, [TAG, CHALLENGE_BTN])

                task.on_click, task.sleep = click, sleep
                task._battle_watch = lambda *args, **kw: (True, 150)
                self.assertEqual(task._fight_from_page(task.CARDS[0], '神龙暗域#1')[0], expected)
                self.assertEqual(task.clicks.count(('box', '挑战')), clicks)
                self.assertEqual(task.change_auto_calls, int(expected == 'ok'))

    def test_click_without_page_transition_does_not_wait_for_battle(self):
        task = self._battle_task(mode='限时打满')
        task.texts = [TAG, CHALLENGE_BTN]
        task._battle_watch = lambda *args, **kw: self.fail('怪物详情未关闭')
        self.assertEqual(task._fight_from_page(task.CARDS[0], '神龙暗域#1'), ('failed', None))

    def test_walk_waits_up_to_twelve_seconds_after_go_or_confirmation(self):
        """跨区/零奖励弹窗确认后，走图等「挑战」的窗口是 12s；弹窗出现前的时间不占窗口。
        事件表按时间驱动画面（弹窗、挑战钮）；弹窗上的「确定/取消」由 _confirm_popup 点击，
        点中即生效（弹窗消失），走图计时从确认那一刻起算。"""
        cross = (0.5, 0.397, '是否前往白藏主暗域挑战该怪物？')
        reward = (0.5, 0.391, '无法获得奖励，是否继续挑战？')
        for events, elapsed, reached in (
                ([(0, [CHALLENGE_BTN])], 0, True),
                ([(7.5, [CHALLENGE_BTN])], 7.5, True),
                ([(8.5, [CHALLENGE_BTN])], 8.5, True),   # 实测跨区 8s 超时误判的现场：12s 内到达
                ([(11.5, [CHALLENGE_BTN])], 11.5, True),
                ([(12.5, [CHALLENGE_BTN])], 12, False)):
            with self.subTest(events=events):
                task = self._battle_task()
                now = 0

                def wait(condition, time_out, settle_time):
                    nonlocal now
                    self.assertEqual((time_out, settle_time), (12, 0))
                    end = now + time_out
                    while now <= end:
                        for at, state in events:
                            if now >= at:
                                task.texts = [TAG, *state]
                        result = condition()
                        if result or now == end:
                            return result
                        now += 0.5

                task.wait_until = wait
                task.wait_ocr = lambda **_: self.fail('走图轮询只能探测当前帧')
                _, button = task._await_challenge(task.CARDS[0], '白藏主暗域#1')
                self.assertEqual(bool(button), reached)
                self.assertEqual(now, elapsed)
                self.assertNotIn(('box', '确定'), task.clicks)

        # 弹窗在场时：点中即生效，只点一次、没有补点，也没碰到另一个按钮
        for prompt, answer, other in ((cross, '确定', '取消'), (reward, '取消', '确定')):
            with self.subTest(prompt=prompt[2][:6]):
                task = self._battle_task()
                task.texts = [TAG, prompt, CONFIRM, (0.41, 0.61, '取消')]

                def on_click(kind, key):
                    if kind == 'box' and key == answer:
                        task.remove_text(prompt[2])

                task.on_click = on_click
                with _window_clock(task):
                    task._await_challenge(task.CARDS[0], '白藏主暗域#1', require_reward=prompt is reward)
                self.assertEqual(task.clicks.count(('box', answer)), 1)
                self.assertNotIn(('box', other), task.clicks)

    def test_popup_confirm_reclicks_until_the_prompt_disappears(self):
        """弹窗确认以正文消失为准：首点被吞（弹窗仍在）时自动补点，补点时重新定位按钮；
        正文连续两帧消失才算生效。这正是实机「前往后 0.4s 点确定落空」现场的回归。"""
        cross = (0.5, 0.397, '是否前往白藏主暗域挑战该怪物？')
        for swallowed, expected_clicks in ((0, 1), (1, 2), (2, 3)):
            with self.subTest(swallowed=swallowed):
                task = self._battle_task()
                task.texts = [TAG, cross, CONFIRM]
                taps = []

                def on_click(kind, key):
                    if kind == 'box' and key == '确定':
                        taps.append(key)
                        if len(taps) > swallowed:          # 被吞的点击不关弹窗
                            task.remove_text(cross[2])
                            task.remove_text('确定')
                            task.texts.append(CHALLENGE_BTN)

                task.on_click = on_click
                with _window_clock(task):
                    _, button = task._await_challenge(task.CARDS[0], '白藏主暗域#1')
                self.assertEqual(len(taps), expected_clicks)
                self.assertTrue(button)

    def test_walk_into_a_running_battle_takes_it_over(self):
        """点「前往」后战斗已经开打（到站时补点误中「挑战」的现场）：没等到「挑战」按钮也认得出
        战斗/结算，先记本场身份再接着打完——不判失败，更不回庭院把这场收掉。"""
        for state, shown, damage in (('battle', [SCORE_LABEL, SCORE_NUM, BATTLE_HP], 150),
                                     ('settlement', [SETTLE_TXT, DAMAGE_NUM, TIP], 64_363_257)):
            with self.subTest(state=state):
                task = self._battle_task(mode='限时打满')
                watched = []

                def on_click(kind, key):
                    if kind == 'box' and key == '前往':
                        task.texts = list(shown)      # 到站时「挑战」已被点下：直接是战斗/结算
                    elif kind == 'rel' and key == CONTINUE_CENTER:
                        task.texts.clear()

                def watch(card, key, target=None):
                    pending = task._ledger.data.get('pending')
                    watched.append((key, pending and pending['key']))
                    return True, damage

                task.on_click, task._battle_watch = on_click, watch
                task._close_monster_page = lambda: self.fail('战斗进行中不能关怪物页')
                with _window_clock(task):
                    self.assertEqual(task._fight_from_page(task.CARDS[0], '神龙暗域#1'), ('ok', damage))
                self.assertNotIn(('box', '挑战'), task.clicks)
                self.assertEqual(task.snapshots, [])
                # 本场身份先记下：账本里有这只怪、挂着的 pending 指向它，结算和崩溃恢复才认得出
                self.assertEqual(task._ledger.monsters['神龙暗域#1']['type'], 'elite')
                self.assertEqual(task._ledger.data['pending']['key'], '神龙暗域#1')
                self.assertEqual(watched, [('神龙暗域#1', '神龙暗域#1')] if state == 'battle' else [])

    def test_go_reclick_only_targets_a_visible_go_button(self):
        """「前往」首点 3 秒内没见到弹窗或「挑战」要补点：只点还看得见的「前往」。到站时按钮已变成
        「挑战」就不点（开战交给开战流程，它还要先记本场身份），详情页收起、原位置是场景时也不盲点。"""
        for at_recick, expected, entry in ((CHALLENGE_BTN, ['前往'], 'ready'), (None, ['前往'], 'failed'),
                                           (GO_BTN, ['前往', '前往'], 'failed')):
            with self.subTest(at_recick=at_recick and at_recick[2]):
                task = self._battle_task(mode='限时打满')
                go, = task.ocr(match=re.compile('^前往$'), box=task.box_of_screen(*task.GO_BOX))

                def on_click(kind, key):
                    # 首点：落空（页面不变）或详情页收起、角色走图
                    if kind == 'box' and key == '前往' and task.clicks.count(('box', '前往')) == 1:
                        task.texts = [TAG, GO_BTN] if at_recick is GO_BTN else []

                with _window_clock(task) as Clock:
                    began = Clock.t
                    tick = task.sleep

                    def sleep(seconds):
                        tick(seconds)
                        if Clock.t - began >= 3 and at_recick is CHALLENGE_BTN:
                            task.texts = [TAG, CHALLENGE_BTN]     # 到站：详情页重开，按钮已是「挑战」

                    task.on_click, task.sleep = on_click, sleep
                    result = task._await_challenge(task.CARDS[0], '神龙暗域#1', go_button=go)
                self.assertEqual([key for kind, key in task.clicks if kind == 'box'], expected)
                self.assertEqual(result[0], entry)
                self.assertEqual(getattr(result[1], 'name', None), '挑战' if entry == 'ready' else None)

    def test_time_mode_waits_settlement(self):
        """限时打满：不提前退（零退出点击），等到结算自然出现再点继续。"""
        task = self._battle_task(mode="限时打满")
        task.texts.extend([SCORE_LABEL, SCORE_NUM])

        def on_click(kind, key):
            if kind == 'box' and key == '前往':
                task.texts.append(CHALLENGE_BTN)
            elif kind == 'box' and key == '挑战':
                task.texts.extend([SETTLE_TXT, DAMAGE_NUM, TIP])
            elif kind == 'rel' and key == CONTINUE_CENTER:
                task.texts.clear()

        task.on_click = on_click
        status, damage = task.fight_card(task.CARDS[0], '神龙暗域#1')
        self.assertEqual((status, damage), ('ok', 64_363_257))
        self.assertNotIn(('rel', EXIT_CENTER), task.clicks)
        self.assertNotIn(('ocr', '确定'), task.clicks)
        self.assertIn(('box', '挑战'), task.clicks)
        self.assertIn(('rel', CONTINUE_CENTER), task.clicks)

    def test_stuck_settlement_fails_with_or_without_continue_tip(self):
        import time

        for tip in ([], [TIP]):
            with self.subTest(tip=bool(tip)):
                task = self._battle_task(mode="限时打满")
                task.texts = [TAG, CHALLENGE_BTN, SETTLE_TXT, DAMAGE_NUM, *tip]
                task._deadline = time.time() + task.FIGHT_RESERVE + 10
                self.assertFalse(task._fight_once('神龙暗域', task.CARDS[0]))
                self.assertFalse(task._finish)

    def test_settle_damage_unreadable_still_ok(self):
        """结算页「本次伤害」读不到（特效遮挡/OCR 抖动）：这场照常算打完（'ok', None），
        既不补等也不判失败——伤害读不到与没等到结算是两回事，两者不能共用一个返回值。"""
        task = self._battle_task(mode="限时打满")
        task.texts = [TAG, CHALLENGE_BTN]
        waits = []
        real_wait = task.wait_ocr

        def record_wait(box=None, match=None, time_out=0, **kw):
            waits.append(time_out)
            return real_wait(box=box, match=match, time_out=time_out, **kw)

        task.wait_ocr = record_wait

        def on_click(kind, key):
            if kind == 'box' and key == '挑战':
                task.texts.extend([SETTLE_TXT, TIP])     # 有结算页，但伤害数字读不出
            elif kind == 'rel' and key == CONTINUE_CENTER:
                task.texts.clear()

        task.on_click = on_click
        status, damage = task.fight_card(task.CARDS[0], '神龙暗域#1')
        self.assertEqual((status, damage), ('ok', None))
        self.assertNotIn(15, waits)                      # 读不到伤害 ≠ 没等到结算：不触发超时补等

    def test_read_settle_damage_reads_big_numbers(self):
        """有结算标签时保留个位，支持半角、全角千分位。"""
        task = _fake_task()
        NUM = (0.508, 0.657)
        for text, want in (('64363257', 64_363_257), ('64,363,257', 64_363_257),
                           ('64，363，257', 64_363_257), ('1', 1), ('9999', 9999),
                           ('0', 0), ('获得1个', None), ('', None)):
            task.texts = [SETTLE_TXT, (*NUM, text)]
            self.assertEqual(task._read_settle_damage(), want, text)
        task.texts = [(*NUM, '3')]
        self.assertIsNone(task._read_settle_damage())

    def test_battle_timeout_marks_failed(self):
        """战斗看护超时（结算永不出现）→ fight ('failed', None)，超时记账。"""
        import src.tasks.AbyssShadowsTask as ab
        real_time = ab.time

        class FakeClock:
            def __init__(self):
                self.t = real_time.time()

            def time(self):
                self.t += 50
                return self.t

        clock = FakeClock()
        ab.time = clock
        try:
            task = self._battle_task(mode="限时打满")
            task.texts = [TAG, CHALLENGE_BTN]   # 直接挑战、永不结算
            task.on_click = lambda kind, key: setattr(task, 'texts', [BATTLE_HP]) if key == '挑战' else None
            status, damage = task.fight_card(task.CARDS[0], '神龙暗域#1')
        finally:
            ab.time = real_time
        self.assertEqual((status, damage), ('failed', None))
        self.assertEqual(task._stat_dict.get('timeout_fight'), 1)

    def test_goto_popup_confirms_then_challenge(self):
        """跨暗域前往确认（点前往后出现）：确定 → 等挑战 → 点挑战 → 战斗。"""
        task = self._battle_task(mode="限时打满")
        order = []

        def on_click(kind, key):
            if kind == 'box' and key == '前往':
                order.append('go')
                task.texts.extend([(0.5, 0.397, '是否前往白藏主暗域挑战该怪物？'), CONFIRM])
            elif kind == 'box' and key == '确定':   # 弹窗确认改走同帧派发 click_box
                order.append('ok')
                task.remove_text('是否前往白藏主暗域挑战该怪物？')
                task.remove_text('确定')
                task.texts.append(CHALLENGE_BTN)
            elif kind == 'box' and key == '挑战':
                order.append('challenge')
                task.texts.extend([SETTLE_TXT, DAMAGE_NUM, TIP])
            elif kind == 'rel' and key == CONTINUE_CENTER:
                task.texts.clear()

        task.on_click = on_click
        status, damage = task.fight_card(task.CARDS[0], '白藏主暗域#1')
        self.assertEqual((status, damage), ('ok', 64_363_257))
        self.assertEqual(order, ['go', 'ok', 'challenge'])

    def test_click_swallow_reclick_then_dead(self):
        """点卡被吞：清弹窗后补点一次仍无怪物页 → 判已击败跳过（防误判死怪补点在先）。"""
        task = self._battle_task()
        task.texts = []     # 点击后不出现怪物页
        status, damage = task.fight_card(task.CARDS[0], '神龙暗域#1')
        self.assertEqual((status, damage), ('dead', None))
        self.assertEqual([c for c in task.clicks if c[0] == 'rel'], [('rel', task.CARDS[0]['click'])] * 2)

    def test_no_go_button_means_dead(self):
        """怪物页打开但无前往/挑战（他人刚击杀）：按已击败跳过。"""
        task = self._battle_task()
        task.texts = [TAG]
        status, _ = task.fight_card(task.CARDS[0], '神龙暗域#1')
        self.assertEqual(status, 'dead')
        self.assertTrue(any(label.startswith('判死') for label in task.snapshots))

    def test_fight_card_ensures_report_open_first(self):
        """点卡前先确保战报开着。怪物页叠在哪一层看来源：从战报点卡弹出时叠在战报上
        （关闭回战报），点过「前往」后叠在地图上（关闭回地图）；战斗结算也回地图。任务不断言
        上一步停在哪一层——上一次关过怪物页或打完一场回到地图时，直接点卡位会点空、把活卡
        误判死；战报打不开则本场失败、不点卡。"""
        task = self._battle_task(mode="限时打满")
        order = []
        task._open_report = lambda: order.append('report') or True

        def on_click(kind, key):
            order.append(kind)
            if kind == 'box' and key == '挑战':
                task.texts.extend([SETTLE_TXT, DAMAGE_NUM, TIP])
            elif kind == 'rel' and key == CONTINUE_CENTER:
                task.texts.clear()

        task.on_click = on_click
        task.texts = [TAG, CHALLENGE_BTN]
        status, _ = task.fight_card(task.CARDS[0], '神龙暗域#1')
        self.assertEqual(status, 'ok')
        self.assertEqual(order[:2], ['report', 'rel'])        # 先开战报，再点卡
        task2 = self._battle_task(mode="限时打满")
        task2._open_report = lambda: False
        self.assertEqual(task2.fight_card(task2.CARDS[0], '神龙暗域#1'), ('failed', None))
        self.assertEqual(task2.clicks, [])                    # 战报打不开不点卡

    def test_a_walk_that_ends_without_the_detail_page_reopens_it_from_the_report(self):
        """走图到站详情页没有重新弹出来（人在目标暗域的场景里、怪物页没了）：不算进场失败，从战报把这只怪
        再点开一次——人已在跟前，第二回直接是「挑战」，接着打完。再点开还是走不到「挑战」就跳过这一只，
        不按失败结束。"""
        scene = (0.5, 0.044, '白藏主暗域')
        for reopen_ok, expected in ((True, ('ok', 1000)), (False, ('dead', None))):
            with self.subTest(reopen_ok=reopen_ok):
                from unittest.mock import Mock

                task = self._battle_task(mode="限时打满")
                task.log_info, task.snapshot = Mock(), Mock()
                task._battle_watch = lambda *args, **kw: (True, 1000)
                cards, order = [], []

                def on_click(kind, key):
                    if kind == 'rel' and len(cards) < 2:      # 从战报点卡：第一次出「前往」，再点开看情况
                        cards.append(key)
                        order.append('card')
                        task.texts = [TAG, CHALLENGE_BTN if reopen_ok and len(cards) == 2 else GO_BTN]
                    elif kind == 'box' and key == '前往':
                        order.append('go')
                        task.texts = [scene]                # 走图：详情页收起，只剩场景
                    elif kind == 'box' and key == '挑战':
                        order.append('challenge')
                        task.texts = [SCORE_LABEL, SCORE_NUM, BATTLE_HP]

                task.on_click = on_click
                with _window_clock(task):
                    self.assertEqual(task.fight_card(task.CARDS[0], '白藏主暗域#1'), expected)
                self.assertEqual(order, ['card', 'go', 'card', 'challenge'] if reopen_ok else ['card', 'go'] * 2)
                task.log_info.assert_any_call("白藏主暗域#1 到站后详情页没有重新弹出来，从战报再点开一次")
                # 再打不开才留证；走图超时但人是到了的不算超时，不留证
                self.assertEqual(task.snapshot.call_count, 0 if reopen_ok else 1)

    def test_a_challenge_click_that_gets_no_reply_after_lead_entry_is_tried_again(self):
        """提前进场的那一场：按倒计时等过了再点「挑战」，集结却比读数晚结束，这一下没有反应——过 15 秒
        再点一次就开打，不按进场失败收场。不是提前进场、或「挑战」已经不在了，照旧判失败。"""
        for gated, button_left, expected, taps_wanted in ((True, True, 'battle', 3), (False, True, 'failed', 2),
                                                          (True, False, 'failed', 1)):
            with self.subTest(gated=gated, button_left=button_left):
                from unittest.mock import Mock

                task = self._battle_task(mode="限时打满")
                task.log_info = Mock()
                task._assembly_ends = 1000.0 if gated else None
                task.texts = [TAG, CHALLENGE_BTN]
                taps, slept = [], []
                with _window_clock(task) as clock:

                    def on_click(kind, key):
                        if kind == 'box' and key == '挑战':
                            taps.append(round(clock.t, 1))
                            if clock.t >= 1015 and button_left:
                                task.texts = [BATTLE_HP]
                            elif not button_left:
                                task.texts = [TAG]          # 按钮没了（怪被别人打掉等）

                    def sleep(seconds):
                        slept.append(seconds)
                        clock.t += seconds

                    task.on_click, task.sleep = on_click, sleep
                    entry = AbyssShadowsTask._start_challenge(task, SimpleNamespace(name='挑战'), 'elite', False)
                self.assertEqual(entry, expected)
                self.assertEqual(len(taps), taps_wanted)
                self.assertEqual(15 in slept, gated and button_left)
                if gated and button_left:
                    self.assertGreaterEqual(taps[-1], 1015)     # 最后一下是在补等之后点的

    def test_the_retry_after_a_rate_limit_clicks_the_challenge_even_if_its_text_hides_for_a_frame(self):
        """限频提示闪过之后的重点是新一轮：第一下就该点下去（按钮文字恰好没读出来时点上次记下的位置），
        不能因为上一轮补点过就当成「按钮已不在原位」而不点。"""
        from src.tasks.AbyssShadowsTask import _CHALLENGE_BTN_RE
        from unittest.mock import Mock

        task = self._battle_task(mode="限时打满")
        notice = (0.5, 0.33, '频繁点击，请稍后再试')
        task.texts = [TAG, CHALLENGE_BTN, notice]
        task.log_info = Mock()
        state = {'clicks': 0, 'reads': 0}
        real_ocr = task.ocr

        def ocr(box=None, match=None, **kw):
            hits = real_ocr(box=box, match=match, **kw)
            if match is _CHALLENGE_BTN_RE and state['clicks']:
                state['reads'] += 1
                if state['reads'] == 2:                    # 限频后的第一下：按钮文字这一帧没读出来
                    return []
            return hits

        def on_click(kind, key):
            if kind == 'box' and key == '挑战':
                state['clicks'] += 1
                if state['clicks'] >= 2:
                    task.texts = [BATTLE_HP]

        task.ocr, task.on_click = ocr, on_click
        with _window_clock(task):
            clock_sleep = task.sleep

            def sleep(seconds):
                if seconds == 3:                           # 限频提示闪一下就没了，战斗没开
                    task.remove_text(notice[2])
                clock_sleep(seconds)

            task.sleep = sleep
            entry = AbyssShadowsTask._start_challenge(task, SimpleNamespace(name='挑战'), 'elite', False)
        self.assertEqual((entry, state['clicks']), ('battle', 2))
        task.log_info.assert_not_called()

    def test_close_monster_page_clicks_top_right_x(self):
        """关怪物页点右上红叉（通用 Daily_New_Cancel 复用）：左上返回箭头是外层地图页的
        组件，弹窗背景透明才看得见，点它关不掉怪物页。页没开着直接算已关、不点任何东西。"""
        task = _fake_task()
        self.assertTrue(task._close_monster_page())
        self.assertEqual(task.clicks, [])
        task.texts = [TAG]
        task.features = [(0.796, 0.158, 'Daily_New_Cancel')]
        task.on_click = lambda kind, key: setattr(task, 'texts', [])      # 点红叉 → 类型签消失
        self.assertTrue(task._close_monster_page())
        self.assertEqual(task.clicks, [('feature', 'Daily_New_Cancel')])

    def test_close_monster_page_reports_failure(self):
        """红叉点不到、类型签还在 → 关闭失败返回 False；搜索框外的同名红叉不点。"""
        task = _fake_task()
        task.texts = [TAG]
        with _window_clock(task):
            self.assertFalse(task._close_monster_page())
        task.features = [(0.90, 0.80, 'Daily_New_Cancel')]
        with _window_clock(task):
            self.assertFalse(task._close_monster_page())
        self.assertNotIn(('feature', 'Daily_New_Cancel'), task.clicks)

    def test_close_report_clicks_top_right_x(self):
        """收尾关战报页点其右上红叉（不是左上返回——那是外层地图的退出钮）；战报没开着不点。"""
        task = _fake_task()
        task._close_report_if_open()
        self.assertEqual(task.clicks, [])
        task.texts = [(0.305, 0.236, '怪物分布')]
        task.features = [(0.914, 0.158, 'Daily_New_Cancel')]
        task._close_report_if_open()
        self.assertEqual(task.clicks, [('feature', 'Daily_New_Cancel')])

    def test_preset_swap_failure_fails_fight(self):
        """预设换队失败 → fight ('failed', None)；换队成功则锁阵容收 (LOCK_BOX, lock=True)。"""
        task = self._battle_task()
        task.config.update({"Preset Enable": True, "Team Name": "葛叶土"})
        task.switch_team_by_page_panel = lambda *a, **k: False
        status, _ = task.fight_card(task.CARDS[0], '神龙暗域#1')
        self.assertEqual(status, 'failed')
        lock_calls = []
        task2 = self._battle_task()
        task2.config.update({"Preset Enable": True, "Team Name": "葛叶土"})
        task2.switch_team_by_page_panel = lambda *a, **k: True
        task2.Lock_team = lambda box, lock=True, confirm=0: lock_calls.append((box, lock)) or True
        task2.texts = [TAG, CHALLENGE_BTN]
        self.assertTrue(task2._deploy_preset_and_lock())
        self.assertEqual(lock_calls, [(task2.LOCK_BOX, True)])

    def test_unconfirmed_lock_uses_prepare_page_after_preset(self):
        task = self._battle_task(mode='限时打满')
        task.config.update({'Preset Enable': True, 'Team Name': '预设一'})
        task.texts = [TAG, CHALLENGE_BTN]
        task.switch_team_by_page_panel = lambda *a, **k: True
        task.Lock_team = lambda *a, **k: False
        def click(_, key):
            if key == '挑战':
                task.features = [(0.92, 0.81, 'Ready_Drum')]
            elif key == 'Ready_Drum':
                task.features = []
                task.texts = [BATTLE_HP]

        def poll(condition, **_):
            for _ in range(4):
                task.frame = FakeFrame()
                if state := condition():
                    return state

        task.on_click = click
        task.wait_until = poll
        task._battle_watch = lambda *a, **k: (True, 1)
        self.assertEqual(task.fight_card(task.CARDS[0], '神龙暗域#1'), ('ok', 1))
        self.assertEqual(task.clicks.count(('box', 'Ready_Drum')), 1)

    def test_prepare_can_transition_directly_to_battle_or_settlement(self):
        for page, clicked in (('battle', False), ('settlement', False), ('settlement', True), ('unknown', True)):
            with self.subTest(page=page, clicked=clicked):
                task = self._battle_task(mode='限时打满')
                task.texts = [TAG, CHALLENGE_BTN]
                def advance():
                    task.features = []
                    task.texts = {'battle': [BATTLE_HP], 'settlement': [SETTLE_TXT, DAMAGE_NUM, TIP],
                                  'unknown': []}[page]

                def click(_, key):
                    if key == '挑战':
                        task.features = [(0.92, 0.81, 'Ready_Drum')]
                    elif key == 'Ready_Drum':
                        advance()
                    elif key == CONTINUE_CENTER:
                        task.texts = []
                task.on_click = click
                def poll(condition, **_):
                    for _ in range(4):
                        task.frame = FakeFrame()
                        if state := condition():
                            return state
                        if task.features and not clicked:
                            advance()
                task.wait_until = poll
                task._battle_watch = lambda *a, **k: (True, 123)
                expected = {'battle': ('ok', 123), 'settlement': ('ok', 64_363_257),
                            'unknown': ('failed', None)}[page]
                self.assertEqual(task.fight_card(task.CARDS[0], '神龙暗域#1'), expected)
                self.assertEqual(task.clicks.count(('box', '挑战')), 1)
                self.assertEqual(task.clicks.count(('box', 'Ready_Drum')), int(clicked))
                self.assertEqual(task.clicks.count(('rel', CONTINUE_CENTER)), int(page == 'settlement'))
                self.assertEqual(task.change_auto_calls, int(page == 'battle'))

    def test_no_reward_popup_checks_remember_then_confirms(self):
        """零奖励弹窗：勾「本次活动不再提醒」→ 确定 → 等挑战 → 正常进战斗。"""
        task = self._battle_task(mode="限时打满")
        task.texts.extend([TAG, GO_BTN])
        seen = []

        def on_click(kind, key):
            if kind == 'box' and key == '前往':
                seen.append('go')
                task.texts.extend([(0.5, 0.391, '无法获得奖励，是否继续挑战?'),
                                   (0.536, 0.5, '本次活动不再提醒'),
                                   CONFIRM])
            elif kind == 'rel' and key == task.NO_REMEMBER_POINT:
                seen.append('check')
            elif kind == 'box' and key == '确定':   # 弹窗确认改走同帧派发 click_box
                seen.append('ok')
                task.remove_text('无法获得奖励，是否继续挑战?')
                task.remove_text('确定')
                task.texts.append(CHALLENGE_BTN)
            elif kind == 'box' and key == '挑战':
                task.texts.extend([SETTLE_TXT, DAMAGE_NUM, TIP])
            elif kind == 'rel' and key == CONTINUE_CENTER:
                task.texts.clear()

        task.on_click = on_click
        status, damage = task.fight_card(task.CARDS[0], '神龙暗域#1')
        self.assertEqual(status, 'ok')
        self.assertEqual(seen, ['go', 'check', 'ok'])
        self.assertIn('elite', task._type_exhausted)   # 零奖励弹窗=该类型奖励已耗尽

    def test_help_can_fight_when_rewards_are_exhausted(self):
        """回打或帮打仍可挑战零名额类型，账本中该类型的奖励名额已用完。"""
        task = self._battle_task(mode="限时打满")
        task.texts = [TAG, CHALLENGE_BTN, (0.88, 0.938, '奖励剩余0/6')]

        def on_click(kind, key):
            if kind == 'box' and key == '挑战':
                task.texts.extend([SETTLE_TXT, DAMAGE_NUM, TIP])
            elif kind == 'rel' and key == CONTINUE_CENTER:
                task.texts.clear()

        task.on_click = on_click
        status, _ = task.fight_card(task.CARDS[0], '神龙暗域#1')
        self.assertEqual(status, 'ok')
        self.assertEqual(task._type_exhausted, {'elite'})
        self.assertFalse(task._type_open('elite'))

    def test_impossible_reward_counter_is_ignored(self):
        task = self._battle_task()
        task.texts = [(0.88, 0.938, '奖励剩余8/6'), (0.88, 0.938, '奖励剩余0/0')]
        self.assertIsNone(task._read_reward_left())

    def test_read_hp(self):
        """怪物页血量百分比（真实帧取值 100.00/81.35/11.50，文字 @(0.502,0.750)）；
        提示行「减少50%」无小数点不匹配；读不出 None。"""
        task = _fake_task()
        HP = (0.502, 0.750)
        task.texts = [(*HP, '100.00%'), (0.5026, 0.6995, '血量减少50%')]
        self.assertEqual(task._read_hp(), 100.0)
        task.texts = [(*HP, '81.35%')]
        self.assertEqual(task._read_hp(), 81.35)
        task.texts = [(*HP, '11.50%')]
        self.assertEqual(task._read_hp(), 11.5)
        task.texts = [(*HP, '811.50%'), (*HP, '11.50%')]
        self.assertEqual(task._read_hp(), 11.5)
        task.texts = [(*HP, '1002.64%'), (*HP, '-2.64%'), (*HP, ' 42.61％ ')]
        self.assertEqual(task._read_hp(), 42.61)
        task.texts = [(0.5026, 0.6995, '血量减少50%')]
        self.assertIsNone(task._read_hp())
        task.texts = []
        self.assertIsNone(task._read_hp())


    def test_fight_card_defers_low_hp(self):
        """首扫（defer_hp）读到血量 11.5% < 阈值 30% → 关页延后不开打并记血量；
        补扫（defer_hp=False）照常打；血量读不出按不低处理。"""
        task = self._battle_task(mode="限时打满")
        task._close_monster_page = lambda: True
        task.texts = [TAG, CHALLENGE_BTN, (0.502, 0.750, '11.50%')]

        def on_click(kind, key):
            if kind == 'box' and key == '挑战':
                task.texts.extend([SETTLE_TXT, DAMAGE_NUM, TIP])
            elif kind == 'rel' and key == CONTINUE_CENTER:
                task.texts.clear()

        task.on_click = on_click
        self.assertEqual(task.fight_card(task.CARDS[0], '神龙暗域#1', defer_hp=True),
                         ('deferred', 11.5))
        self.assertNotIn(('box', '挑战'), task.clicks)
        self.assertEqual(task._ledger.rec('神龙暗域#1', 'elite')['hp'], 11.5)
        self.assertEqual(task.fight_card(task.CARDS[0], '神龙暗域#1', defer_hp=False)[0], 'ok')
        task.texts = [TAG, CHALLENGE_BTN]
        self.assertEqual(task.fight_card(task.CARDS[0], '神龙暗域#2', defer_hp=True)[0], 'ok')

    def test_hit_once_auto_threshold_defers_almost_dead(self):
        """摸一下的自动阈值 10%：怪物页读到 5% 时首扫延后（几乎必死的怪不值得专程跑），
        补扫照常摸；阈值不需要手动配置。"""
        task = self._battle_task(mode="摸一下")
        task._close_monster_page = lambda: True
        task.texts = [TAG, CHALLENGE_BTN, (0.502, 0.750, '5.00%')]

        def on_click(kind, key):
            if kind == 'box' and key == '挑战':
                task.texts.extend([SETTLE_TXT, DAMAGE_NUM, TIP])
            elif kind == 'rel' and key == CONTINUE_CENTER:
                task.texts.clear()

        task.on_click = on_click
        self.assertEqual(task.fight_card(task.CARDS[0], '神龙暗域#1', defer_hp=True),
                         ('deferred', 5.0))
        self.assertEqual(task.fight_card(task.CARDS[0], '神龙暗域#1', defer_hp=False)[0], 'ok')

    def test_tap_low_hp_exits_at_first_score(self):
        """残血场读到首个正数即可摸一下，0 和无关数字都不能触发退出。"""
        import src.tasks.AbyssShadowsTask as ab
        real = ab.time

        class Clock:
            t = real.time()

            def time(self):
                Clock.t += 50            # 看护循环几轮即到等待上限，不空转真实时间
                return Clock.t

        def run(mode, tactic, hp_text, points='1', first=True):
            ab.time = Clock()
            try:
                task = self._battle_task(mode=mode, tier="5档")
                task.config["Low HP Tactic"] = tactic
                task.config["Elite Low HP Skip"] = "30"   # 残血战术需要阈值大于 0
                task.config["Elite Score"] = 500
                score = (0.162, 0.186, points)
                task.texts = [TAG, CHALLENGE_BTN, (0.502, 0.750, hp_text), SCORE_LABEL, score]

                def on_click(kind, key):
                    k = (round(key[0], 3), round(key[1], 3)) if kind == 'rel' else key
                    if kind == 'box' and key == '挑战':
                        task.texts = [SCORE_LABEL, score, BATTLE_HP]
                    elif kind == 'rel' and k == EXIT_CENTER:
                        task.texts.extend(EXIT_DIALOG)
                    elif kind == 'box' and key == '确定':
                        task.texts.extend([SETTLE_TXT, DAMAGE_NUM, TIP])     # 提前退出即结算
                    elif kind == 'rel' and k == CONTINUE_CENTER:
                        task.texts.clear()

                task.on_click = on_click
                status, _ = task.fight_card(task.CARDS[0], '神龙暗域#1', defer_hp=False, require_reward=first)
                return status, task.clicks.count(('rel', EXIT_CENTER))
            finally:
                ab.time = real

        self.assertEqual(run("奖励挡位", "摸一下", '11.50%'), ('ok', 1))
        self.assertEqual(run("奖励挡位", "摸一下", '11.50%', first=False), ('failed', 0))
        self.assertEqual(run("自定义成绩", "摸一下", '11.50%', '9999'), ('ok', 1))
        self.assertEqual(run("奖励挡位", "摸一下", '11.50%', '0'), ('failed', 0))
        self.assertEqual(run("奖励挡位", "摸一下", '11.50%', '+6%'), ('failed', 0))
        self.assertEqual(run("奖励挡位", "延后补打", '11.50%'), ('failed', 0))   # 没到目标，等结算到超时
        self.assertEqual(run("奖励挡位", "摸一下", '100.00%'), ('failed', 0))    # 满血怪不受影响
        self.assertEqual(run("限时打满", "摸一下", '11.50%'), ('failed', 0))
        self.assertEqual(run("打死为止", "摸一下", '11.50%'), ('failed', 0))

    def test_reward_left_mismatch_rebuilds_slots(self):
        """怪物页「奖励剩余」校验账本：一致不动；对不上 → 该类型记录作废、名额按游戏侧
        重建并要求补扫；重建后游戏侧没动=空打，连续两次停打该类型。"""
        task = self._battle_task()
        task._ledger.fought('神龙暗域#1', 'elite', 10, reward=True)
        task._note_reward_left('elite', (5, 6))
        self.assertFalse(task._reopen)
        task._note_reward_left('elite', (6, 6))            # 游戏侧一只没打（换号/当天第二场）
        self.assertTrue(task._reopen)
        self.assertEqual((task._ledger.used('elite'), task._ledger.monsters), (0, {}))
        task._reopen = False
        task._ledger.fought('神龙暗域#1', 'elite', 10, reward=True)
        task._note_reward_left('elite', (6, 6))            # 游戏侧名额没动 → 空打一次
        self.assertEqual(task._ghost_miss['elite'], 1)
        task._ledger.fought('神龙暗域#2', 'elite', 10, reward=True)
        task._note_reward_left('elite', (6, 6))            # 再空打 → 连续两次停打
        self.assertIn('elite', task._type_exhausted)
        self.assertEqual(task._ledger.open_slots('elite', 6), 0)
        task._note_reward_left('elite', (5, 6))
        self.assertTrue(task._type_open('elite'))
        self.assertNotIn('elite', task._ghost_miss)


@_requires_ok
class LoopAndResumeTest(unittest.TestCase):
    """两阶段主循环与可恢复：先打一轮恒 PASS、挑战结束即收、接管崩溃残留战斗、
    「打满一轮后」各行为、低血量延后、连打上限、账本续算。"""

    def _loop_task(self, alive=None):
        """主循环夹具：导航/战报/落盘全部桩化；默认「打满一轮后=退出」只跑阶段一。
        alive=callable(region) → 该区活卡列表（默认全区无活卡）。"""
        task = _fake_task()
        task.calls = []
        task.config["After Round"] = "退出"
        # 战报页锚（切区补点前复核用）：真实战报页常驻「怪物分布」标题
        task.texts = [(0.305, 0.236, '怪物分布')]
        task.enter_region = lambda region: task.calls.append(('book', region)) or True
        task.selected_region = None
        task._report_region_selected = lambda region: task.selected_region == region

        def select_tab(kind, key):
            if kind == 'rel' and key in task.SIDE_POINTS.values():
                task.selected_region = next(region for region, point in task.SIDE_POINTS.items() if point == key)
                task.calls.append(('enter', task.selected_region))

        task.on_click = select_tab

        def open_report_stub():
            task.calls.append(('report',))
            # 真实战报页常驻「怪物分布」锚；用例可能整体替换 texts，开页时补齐
            if not any(name == '怪物分布' for _, _, name in task.texts):
                task.texts.append((0.305, 0.236, '怪物分布'))
            return True

        task._open_report = open_report_stub
        task._close_report_if_open = lambda: None
        task.wait_assembly = lambda: 'ready'
        task._ledger_load = lambda: None
        task.saves = []
        task._ledger_save = lambda: task.saves.append(1)
        task.plan_cards = lambda: (alive(task.selected_region) if alive else [], False)
        return task

    def test_all_dead_regions_pass_without_fights(self):
        task = self._loop_task()
        self.assertTrue(task._hunt_loop())
        self.assertEqual([c for c in task.calls if c[0] == 'enter'],
                         [('enter', r) for r in task.BOOK_POINTS])

    def test_unscored_monster_waits_for_other_regions_then_earns_one_slot(self):
        regions = ('神龙暗域', '孔雀暗域')
        for selection in AbyssShadowsTask.TARGET_OPTIONS:
            with self.subTest(selection=selection):
                task = self._loop_task(lambda r: task.CARDS[:1] if r in regions else [])
                task.config.update({"Target Selection": selection, "Low HP Tactic": "摸一下"})
                task._report_card_hp = lambda c: 90
                keys = [r + '#1' for r in regions]
                for key in keys:
                    task._ledger.rec(key, 'elite')['hp'] = 10
                attempts = []

                def fight(card, key, **kw):
                    self.assertTrue(kw['require_reward'])
                    self.assertFalse(kw['defer_hp'])
                    attempts.append(key)
                    self.assertLessEqual(len(attempts), 3)
                    return 'ok', 0 if len(attempts) == 1 else 1

                task.fight_card = fight
                self.assertTrue(task._hunt_loop())
                self.assertEqual(attempts, [keys[0], keys[1], keys[0]])
                self.assertEqual(task._ledger.used('elite'), 2)
                record = task._ledger.monsters[keys[0]]
                self.assertEqual((record['dmg'], record['fights'], record['stall']), ([1], 2, 0))

    def test_repeated_zero_or_unreadable_scores_stop_without_claiming(self):
        for mode in ('奖励挡位', '自定义成绩', '限时打满', '打死为止'):
            for damage, cap in ((0, 0), (None, 0), (0, 1)):
                with self.subTest(mode=mode, damage=damage, cap=cap):
                    task = self._loop_task(lambda region: task.CARDS[:1] if region == '神龙暗域' else [])
                    task.config.update({"Elite Mode": mode, "Elite Score": 1, "Refight Cap": cap,
                                        "After Round": "回打达标后帮打"})
                    attempts = []
                    limit = cap or task.STALL_GIVEUP

                    def fight(card, key, **kw):
                        attempts.append(key)
                        self.assertLessEqual(len(attempts), limit)
                        return 'ok', damage

                    task.fight_card = fight
                    self.assertTrue(task._hunt_loop())
                    self.assertEqual(len(attempts), limit)
                    self.assertEqual(task._ledger.used('elite'), 0)
                    self.assertFalse(task._ledger.monsters['神龙暗域#1']['rw'])

    def test_unreadable_settlement_uses_only_a_confirmed_battle_score(self):
        for mode, final, expected in (('奖励挡位', None, 1), ('限时打满', None, 1),
                                      ('奖励挡位', 9, 9), ('奖励挡位', 0, 0)):
            with self.subTest(mode=mode, final=final):
                task = self._loop_task(lambda region: task.CARDS[:1] if region == '神龙暗域' else [])
                task.config.update({"Elite Mode": mode, "Elite Tier": "1档", "Refight Cap": 1})

                def settle():
                    task.texts = [SETTLE_TXT, TIP]
                    if final is not None:
                        task.texts.append((0.508, 0.657, str(final)))

                def fight(card, key, **kw):
                    task.texts = [SCORE_LABEL, (0.162, 0.186, '1')]
                    task._exit_via_topleft_confirm = lambda: settle() or True
                    waits = iter((None, None, True))
                    task.sleep = lambda seconds: settle() if next(waits, True) else None
                    return ('ok', task._battle_watch(card, key)[1])

                click_report = task.on_click
                def click(kind, value):
                    if kind == 'rel' and value == CONTINUE_CENTER:
                        task.texts.clear()
                    else:
                        click_report(kind, value)

                task.on_click = click
                task.fight_card = fight
                self.assertTrue(task._hunt_loop())
                self.assertEqual(task._ledger.total(task._ledger.monsters['神龙暗域#1']), expected)
                self.assertEqual(task._ledger.used('elite'), int(expected > 0))

    def test_no_reward_slots_skips_report_for_all_selection_modes(self):
        for selection in AbyssShadowsTask.TARGET_OPTIONS:
            with self.subTest(selection=selection):
                task = self._loop_task()
                task.config["Target Selection"] = selection
                for card_type, quota in task.QUOTA.items():
                    task._ledger.close_type(card_type, quota)
                task._alive_cards = lambda region: self.fail('奖励名额已满不应再扫描战报')
                self.assertTrue(task._hunt_loop())

    def test_first_round_skips_new_boss_with_no_reward_slots(self):
        task = self._loop_task(lambda region: [task.CARDS[5]])
        task.texts = [(0.33, 0.242, '首领'), CHALLENGE_BTN, (0.88, 0.938, '奖励剩余0/2')]
        task._close_monster_page = lambda: task.calls.append(('close_detail',)) or True
        task._deploy_preset_and_lock = lambda: self.fail('名额已满不应换队或开新场')
        self.assertTrue(task._hunt_loop())
        self.assertEqual(task.calls.count(('close_detail',)), 1)
        self.assertEqual(task._ledger.open_slots('boss', 2), 0)
        self.assertTrue(all(rec['fights'] == 0 for rec in task._ledger.monsters.values()))

    def test_cleared_regions_skipped_without_switching(self):
        """战报左列出现红蛋或「封」时，该区已全部打完，直接查看下一区。"""
        task = self._loop_task(lambda region: [] if region in ('神龙暗域', '白藏主暗域')
                               else self.fail(f'{region} 已打完不应排卡'))
        task.features = [(*_icon_center('孔雀暗域'), 'Abyss_Red_Egg'),
                         (*_icon_center('黑豹暗域'), 'Abyss_Region_Sealed')]
        self.assertTrue(task._hunt_loop())
        self.assertEqual([c for c in task.calls if c[0] == 'enter'],
                         [('enter', '神龙暗域'), ('enter', '白藏主暗域')])
        self.assertTrue(task._ledger.data['p1_done'])            # 照常走完阶段一

    def test_all_cleared_regions_finish_without_visits(self):
        """四个区全是「封」：一圈只读四次左列，不切区不排卡，按打完收工。"""
        task = self._loop_task(lambda region: self.fail('全区已打完不应排卡'))
        task.features = [(*_icon_center(r), 'Abyss_Region_Sealed') for r in task.BOOK_POINTS]
        self.assertTrue(task._hunt_loop())
        self.assertEqual([c for c in task.calls if c[0] == 'enter'], [])
        self.assertEqual(task._ledger.monsters, {})

    def test_cleared_current_region_not_visited_on_resume(self):
        """重启后按区域顺序继续，跳过已打完的区。"""
        task = self._loop_task(lambda region: self.fail('已打完的区不应排卡')
                               if region == '孔雀暗域' else [])
        task.features = [(*_icon_center('孔雀暗域'), 'Abyss_Red_Egg')]
        self.assertTrue(task._hunt_loop(resume=('scene', '孔雀暗域')))
        self.assertEqual([c for c in task.calls if c[0] == 'enter'],
                         [('enter', r) for r in ('神龙暗域', '白藏主暗域', '黑豹暗域')])

    def test_switch_that_hit_egg_skips_region(self):
        """切区点到的其实是红蛋（状态漏判，enter_region 返回 'done'）：该区按打完跳过。"""
        task = self._loop_task(lambda region: self.fail('点到红蛋的区不应排卡')
                               if region == '孔雀暗域' else [])
        select = task._switch_region_via_report

        def enter(region):
            return 'done' if region == '孔雀暗域' else select(region)

        task._switch_region_via_report = enter
        self.assertTrue(task._hunt_loop())
        self.assertEqual([c for c in task.calls if c[0] == 'enter'],
                         [('enter', r) for r in task.BOOK_POINTS if r != '孔雀暗域'])

    def test_finish_banner_ends_immediately(self):
        task = self._loop_task()
        task.wait_assembly = lambda: 'finish'
        task._alive_cards = lambda region: self.fail('挑战结束后不应再排卡')
        self.assertTrue(task._hunt_loop())
        self.assertEqual(task.calls, [('book', '神龙暗域')])

    def test_each_card_fought_once_per_region(self):
        """先打一轮：同区每卡只打一场（限时一场即换下一只），不重复打同一只；
        跨区名额封顶后整类跳过（精英 6/副将 4/首领 2）；每场后账本落盘。"""
        task = self._loop_task(lambda region: list(task.CARDS))
        task.config.update(all_modes("限时打满"))
        fights = []
        task.fight_card = lambda c, k, **kw: fights.append(k) or ('ok', 100)
        self.assertTrue(task._hunt_loop())
        # 区1 全打 6 场；区2 再 6 场（精英 3+3=6 满、副将 2+2=4 满、首领 1+1=2 满）
        # → 区3/区4 三类全封顶，零场次
        self.assertEqual(len(fights), 12)
        self.assertEqual(len(set(fights)), len(fights))   # 无重复场次
        self.assertEqual(len(task.saves), 13)             # 12 场各存一次 + 阶段一收口
        led = task._ledger
        self.assertEqual([led.used(t) for t in ('elite', 'general', 'boss')], [6, 4, 2])
        self.assertTrue(led.data['p1_done'])
        self.assertEqual(led.monsters['神龙暗域#1']['fights'], 1)
        self.assertTrue(led.monsters['神龙暗域#1']['rw'])

    def test_enter_region_failure_fails_task(self):
        """点书册进场景失败 → 任务 False（调度记失败，不静默吞）。"""
        task = self._loop_task()
        task.enter_region = lambda region, first=False: False
        self.assertFalse(task._hunt_loop())

    def test_open_report_failure_fails_task(self):
        """战报打不开 → 任务 False。"""
        task = self._loop_task()
        task._open_report = lambda: False
        self.assertFalse(task._hunt_loop())

    def test_finish_banner_after_fight_stops_loop(self):
        """战后顶栏「挑战结束」复检命中 → 立即收工，不再进下一区。"""
        task = self._loop_task(lambda region: [task.CARDS[0]])
        task.config.update(all_modes("限时打满"))
        task.fight_card = lambda c, k, **kw: ('ok', 100)
        task.texts = [(0.513, 0.105, '挑战结束 00:36')]
        self.assertTrue(task._hunt_loop())
        self.assertEqual(task.calls, [('book', '神龙暗域')])

    def test_finish_banner_checked_between_regions(self):
        """扫完一区后活动结束，不再选下一区。"""
        task = self._loop_task()
        def finish():
            task.texts = [(0.513, 0.105, '挑战结束 00:36')]
            return [], True

        task.plan_cards = finish
        self.assertTrue(task._hunt_loop())
        self.assertEqual([c for c in task.calls if c[0] == 'enter'], [('enter', '神龙暗域')])
        self.assertTrue(task._finish)

    def test_finish_banner_checked_on_map_after_settlement(self):
        """战后回到怪物所在地图，直接查结束横幅。"""
        task = self._loop_task(lambda region: [task.CARDS[0]])
        task._close_monster_page = lambda: self.fail('结算返回地图后不应关闭怪物详情')
        task.config.update(all_modes("限时打满"))
        fights = []

        def fight_then_banner(card, key, **kw):
            fights.append(key)
            task.texts = [(0.513, 0.105, '挑战结束 00:36')]         # 这场打完活动正好结束
            return 'ok', 100

        task.fight_card = fight_then_banner
        self.assertTrue(task._hunt_loop())
        self.assertEqual(len(fights), 1)
        # 战报只在开打前开过一次；战后读到横幅就不再开
        self.assertEqual([c for c in task.calls if c[0] == 'report'], [('report',)])
        self.assertTrue(task._finish)

    def test_fight_ledger_saved_even_if_report_reopen_fails(self):
        """战后战报打不开（任务失败）也不丢这一场的账：落盘先于导航。"""
        task = self._loop_task(lambda region: [task.CARDS[0]])
        task.config.update(all_modes("限时打满"))
        task.fight_card = lambda c, k, **kw: ('ok', 100)

        def report():
            task.calls.append(('report',))
            return len([c for c in task.calls if c[0] == 'report']) <= 1     # 战后那一次打不开

        task._open_report = report
        self.assertFalse(task._hunt_loop())
        self.assertEqual(task.saves, [1])
        self.assertEqual(task._ledger.monsters['神龙暗域#1']['fights'], 1)

    def test_wait_assembly_states(self):
        """集结期间超时不能当作已经开战。"""
        task = _fake_task()
        task.texts = [(0.513, 0.105, '挑战结束 00:36')]
        self.assertEqual(task.wait_assembly(), 'finish')
        task.texts = []
        self.assertEqual(task.wait_assembly(), 'ready')
        task.texts = [(0.51, 0.104, '集结中 02:25')]
        task.ASSEMBLY_WAIT = 0
        self.assertEqual(task.wait_assembly(), 'failed')
        loop = self._loop_task()
        loop.wait_assembly = lambda: 'failed'
        loop._alive_cards = lambda region: self.fail('仍在集结时不能排卡')
        self.assertFalse(loop._hunt_loop())

    def test_wait_assembly_enters_a_few_seconds_before_the_countdown_ends(self):
        """倒计时连续两拍读到剩 10 秒以内就放行进场（开战报、换队、走图都要时间），并按后一拍的读数
        记下集结结束的时刻；还早、或集结提示在而倒计时读不出时，照旧等到「集结中」消失，不记结束时刻。"""
        from unittest.mock import patch

        for text, left in (('集结中 00:10', 10), ('集结中 00:08', 8), ('集结中00:07', 7), ('集结中 0:05', 5),
                           ('集结中 00:11', None), ('集结中 02:25', None), ('集结中 02:2S', None), ('集结中', None)):
            with self.subTest(text=text):
                task = _fake_task()
                clock = [1000.0]
                task.ASSEMBLY_WAIT = 5
                task.sleep = lambda seconds: clock.__setitem__(0, clock[0] + seconds)
                task.texts = [(0.51, 0.104, text)]
                with patch('src.tasks.AbyssShadowsTask.time.time', side_effect=lambda: clock[0]):
                    self.assertEqual(task.wait_assembly(), 'ready' if left else 'failed')
                self.assertEqual(task._assembly_ends, 1000.0 + 2 + left if left else None)

    def test_wait_assembly_needs_two_low_readings_in_a_row(self):
        """倒计时单拍读错（三分零八秒读成八秒）不放行：连续两拍都读到剩得不多了才进场，
        结束时刻按后一拍的读数记。"""
        from unittest.mock import patch

        task = _fake_task()
        clock = [1000.0]
        task.sleep = lambda seconds: clock.__setitem__(0, clock[0] + seconds)
        readings = iter(['集结中 00:05', '集结中 03:08', '集结中 00:08', '集结中 00:06', '集结中 00:04'])
        task._read_event_status = lambda: next(readings)
        with patch('src.tasks.AbyssShadowsTask.time.time', side_effect=lambda: clock[0]):
            self.assertEqual(task.wait_assembly(), 'ready')
        self.assertEqual(task._assembly_ends, 1000.0 + 2 * 3 + 6)

    def test_lead_entry_holds_the_first_challenge_until_the_assembly_ends(self):
        """倒计时剩 10 秒进场：主循环照常挑怪进场，第一场的「挑战」等集结结束（含余量）才点下去。"""
        from unittest.mock import patch

        task = self._loop_task(alive=lambda region: [task.CARDS[0]] if region == task._regions[0] else [])
        task.wait_assembly = lambda: AbyssShadowsTask.wait_assembly(task)
        task.texts = [*task.texts, (0.51, 0.104, '集结中 00:08')]
        clock, tapped = [1000.0], []
        select = task.on_click

        def sleep(seconds):
            clock[0] += seconds

        def on_click(kind, key):
            select(kind, key)
            if kind == 'box' and key == '挑战':
                tapped.append(clock[0])
                task.texts = [BATTLE_HP]

        def fight(card, key, **_):
            task.texts.append(CHALLENGE_BTN)
            entry = AbyssShadowsTask._start_challenge(task, SimpleNamespace(name='挑战'), card['type'], False)
            return ('ok', 100) if entry == 'battle' else (entry, None)

        task.sleep, task.on_click, task.fight_card = sleep, on_click, fight
        with patch('src.tasks.AbyssShadowsTask.time.time', side_effect=lambda: clock[0]):
            self.assertTrue(task._hunt_loop())
        self.assertEqual(tapped, [1013.0])          # 第二拍读到剩 8 秒 + 3 秒余量

    def test_wait_assembly_ignores_single_frame_miss(self):
        """「集结中」单帧漏读：下一拍又读到 → 继续等；连续两拍不见才放行
        （单帧漏读就放行会提前开打、把活动截止算早）。"""
        task = _fake_task()
        polls = {'n': 0}
        real_ocr = task.ocr

        def flaky_ocr(box=None, match=None, **kw):
            polls['n'] += 1
            task.texts = [(0.51, 0.104, '集结中 02:25')] if polls['n'] in (2, 3) else []
            return real_ocr(box=box, match=match, **kw)

        task.ocr = flaky_ocr
        self.assertEqual(task.wait_assembly(), 'ready')
        self.assertEqual(polls['n'], 5)             # 漏读一拍 → 读到两拍 → 连续两拍不见

    def test_late_entry_and_resume_use_the_visible_attack_timer(self):
        for resume in (None, ('scene', '神龙暗域')):
            with self.subTest(resume=resume):
                task = self._loop_task()
                task.wait_assembly = lambda: AbyssShadowsTask.wait_assembly(task)
                task.texts = [(0.51, 0.105, '进攻中00:27')]
                task._alive_cards = lambda region: self.fail('进入收尾窗口后不应再挑怪')
                self.assertTrue(task._hunt_loop(resume=resume))
                self.assertTrue(task._finish)

    def test_resume_from_open_monster_detail(self):
        for notice in ('finish', 'busy', None):
            with self.subTest(notice=notice):
                task = self._loop_task()
                task.texts = [(0.33, 0.242, '首领'), CHALLENGE_BTN]
                task._challenge_notice = lambda: notice
                task._close_monster_page = lambda: task.calls.append(('close_detail',)) or True
                self.assertTrue(task._hunt_loop(resume=('scene', '黑豹暗域')))
                self.assertEqual(task.calls[0], ('close_detail',))
                self.assertEqual(task._finish, notice == 'finish')
                self.assertEqual(('report',) in task.calls, notice != 'finish')

    def test_captured_deadline_survives_a_hidden_timer(self):
        from unittest.mock import patch

        task = _fake_task()
        with patch('src.tasks.AbyssShadowsTask.time.time', return_value=1000):
            for text in ('集结中 02:25', '01:23', '进攻中01:83', '进攻中 30:01'):
                task.texts = [(0.51, 0.105, text)]
                task._check_finish()
                self.assertIsNone(task._deadline)
            task.texts = [(0.49, 0.105, '进攻中'), (0.54, 0.105, '01:23')]
            task._check_finish()
            self.assertEqual(task._deadline, 1083)
            self.assertFalse(task._finish)
        with patch('src.tasks.AbyssShadowsTask.time.time', return_value=1040):
            task.texts = []
            task._check_finish()
            self.assertTrue(task._finish)

    def test_only_estimated_deadline_has_extra_entry_grace(self):
        from unittest.mock import patch

        with patch('src.tasks.AbyssShadowsTask.time.time', return_value=1000):
            task = _fake_task()
            task._deadline = 1100
            self.assertEqual(task._entry_timeout(), 'finish')
            task.texts = [(0.51, 0.105, '进攻中 01:40')]
            self.assertEqual(task._entry_timeout(), 'failed')
            task.texts = []
            self.assertEqual(task._entry_timeout(), 'failed')
        with patch('src.tasks.AbyssShadowsTask.time.time', return_value=1060):
            self.assertEqual(task._entry_timeout(), 'finish')

    def test_resume_battle_collects_then_continues(self):
        """恢复战斗先等接管场结算，再按配置的区域顺序续打。"""
        for mode, expected in (("奖励挡位", None), ("摸一下", 1)):
            with self.subTest(mode=mode):
                task = self._loop_task()
                task.config.update(all_modes(mode))
                watched = []
                controls = []
                task.apply_battle_controls = lambda *, first_battle: controls.append(first_battle) or True
                task._battle_watch = lambda card, key, target: watched.append(target) or (True, 55)
                self.assertTrue(task._hunt_loop(resume=('battle', '孔雀暗域')))
                self.assertEqual(watched, [expected])
                self.assertEqual(controls, [True])
                task._apply_abyss_controls()
                self.assertEqual(controls, [True, False])
                self.assertEqual([c for c in task.calls if c[0] == 'enter'],
                                 [('enter', r) for r in task.BOOK_POINTS])

    def test_resume_scene_respects_region_order(self):
        """恢复到场景时，仍从优先区域开始读战报。"""
        task = self._loop_task()
        self.assertTrue(task._hunt_loop(resume=('scene', '白藏主暗域')))
        self.assertEqual([c for c in task.calls if c[0] == 'enter'],
                         [('enter', r) for r in task.BOOK_POINTS])

    def test_settlement_resume_reenters_named_region_before_fighting(self):
        task = self._loop_task()
        task._close_monster_page = lambda: self.fail('恢复结算后已在地图上')
        task._settle_click_through = lambda: (True, 64_363_257)
        self.assertTrue(task._hunt_loop(('settlement', None)))
        self.assertEqual([r for action, *r in task.calls if action == 'enter'],
                         [[region] for region in task.BOOK_POINTS])
        task._settle_click_through = lambda: (False, None)
        self.assertFalse(task._hunt_loop(('settlement', None)))

    def test_resume_cancels_exit_without_a_saved_target_and_confirmed_score(self):
        task = self._loop_task()
        task.texts = EXIT_DIALOG.copy()
        task._battle_watch = lambda *a, **kw: (('box', '取消') in task.clicks, None)
        self.assertTrue(task._hunt_loop(('battle', None)))
        self.assertNotIn(('box', '确定'), task.clicks)

    def test_resume_scene_missing_region_falls_back_to_first(self):
        """崩溃恢复-区名读不出：回退首区续打（后续区正常切）。"""
        task = self._loop_task()
        self.assertTrue(task._hunt_loop(resume=('scene', None)))
        self.assertEqual([c for c in task.calls if c[0] == 'enter'],
                         [('enter', r) for r in task.BOOK_POINTS])

    def test_dead_card_blacklisted_after_two_strikes(self):
        """同卡连续两次判死（点卡开不了页）→ 拉黑不再选，防章漏判死循环。"""
        task = self._loop_task(lambda region: [task.CARDS[0]] if f"{region}#1" not in task._skip_keys
                               else [])
        count = {'n': 0}

        def fake_fight(c, k, **kw):
            count['n'] += 1
            return 'dead', None

        task.fight_card = fake_fight
        self.assertTrue(task._hunt_loop())
        # 拉黑按 '区#卡位' 键：每区两连死后拉黑该卡，切下区重新计数 → 4 区 × 2 = 8
        self.assertEqual(count['n'], 8)

    def test_resume_state_detection(self):
        task = _fake_task()
        self.assertIsNone(task._resume_state())
        task.texts = [(0.086, 0.141, '当前成绩')]
        self.assertIsNone(task._resume_state())
        task.texts = [(0.5, 0.044, '神龙暗域')]
        self.assertEqual(task._resume_state(), ('scene', '神龙暗域'))
        # 首击前已有成绩标题。单条血量既可能在普通战斗里，也可能是别的玩法。
        task.texts = [(0.5, 0.044, '59532328/67200000')]
        self.assertIsNone(task._resume_state())
        task.texts.append(SCORE_LABEL)
        self.assertEqual(task._resume_state(), ('battle', None))
        task.texts = [SCORE_LABEL, (0.5, 0.044, '53558917767200000')]
        self.assertEqual(task._resume_state(), ('battle', None))
        task.texts = [(0.5, 0.044, '206678/336570')]
        self.assertIsNone(task._resume_state())
        task.texts = [(0.5, 0.044, '集结中 02:12')]
        self.assertIsNone(task._resume_state())

    def test_unfamiliar_battle_hp_needs_a_current_checkpoint(self):
        import time

        task = _fake_task()
        task._ledger_load = lambda: None
        task.texts = [(0.5, 0.044, '22222222/123456789')]
        self.assertIsNone(task._resume_state())
        task.texts.append(SCORE_LABEL)
        self.assertIsNone(task._resume_state())
        key = '神龙暗域#1'
        task._ledger.rec(key, 'elite')
        now = int(time.time())
        pending = {'key': key, 'started': now - 1, 'expires': now + 60}
        task._ledger.data['pending'] = pending
        self.assertEqual(task._resume_state(), ('battle', None))
        pending['expires'] = now - 1
        self.assertIsNone(task._resume_state())

    def test_stop_during_first_round_does_not_persist_completion(self):
        from ok import TaskDisabledException

        task = self._loop_task()

        def stop_during_pass(*args, **kwargs):
            task._enabled = False
            return True

        task._pass_regions = stop_during_pass
        with self.assertRaises(TaskDisabledException):
            task._first_round()
        self.assertFalse(task._ledger.data['p1_done'])

    # ---- 「打满一轮后」行为 ----
    def _refight_task(self, after):
        """只有神龙有 3 只精英活卡；每场伤害按卡固定（e1=300/e2=100/e3=400 万）。"""
        task = self._loop_task(lambda region: task.CARDS[:3] if region == '神龙暗域' else [])
        task.config.update({**all_modes("奖励挡位"), "Elite Tier": "2档",   # 目标 437 万
                            "Difficulty": "难", "General Tier": "不打", "Boss Tier": "不打",
                            "After Round": after,
                            # 本夹具只断言卡位/差额顺序；帮打血量优先另有专门引用测试
                            "Help Target Selection": "按卡位"})
        dmg = {'神龙暗域#1': 3_000_000, '神龙暗域#2': 1_000_000, '神龙暗域#3': 4_000_000}
        fights = []
        task.fight_card = lambda c, k, **kw: fights.append(k) or ('ok', dmg[k])
        return task, fights

    def test_after_round_quit(self):
        """打满一轮后=退出：阶段一打完即收工，不再加场。"""
        task, fights = self._refight_task("退出")
        self.assertTrue(task._hunt_loop())
        self.assertEqual(fights, ['神龙暗域#1', '神龙暗域#2', '神龙暗域#3'])

    def test_after_round_refight_cheapest_first_until_target(self):
        """回打达标：距下一档最近的先补，达标即换；全部达标收工。"""
        task, fights = self._refight_task("回打达标")
        self.assertTrue(task._hunt_loop())
        # 阶段一各一场后：e3=400（差 37）、e1=300（差 137）、e2=100（差 337）
        self.assertEqual(fights[3:], ['神龙暗域#3', '神龙暗域#1'] + ['神龙暗域#2'] * 4)
        led = task._ledger
        self.assertEqual([led.total(led.monsters[k]) for k in ('神龙暗域#1', '神龙暗域#2', '神龙暗域#3')],
                         [6_000_000, 5_000_000, 8_000_000])
        self.assertEqual(task._pick_refight(task.CARDS[:3], '神龙暗域'), [])
        self.assertEqual(led.used('elite'), 3)             # 回打不重复占名额

    def test_after_round_refight_respects_cap(self):
        """同怪连打上限=1：回打一场即封顶换下一只（默认 0=不限见上一例）。"""
        task, fights = self._refight_task("回打达标")
        task.config["Refight Cap"] = 1
        self.assertTrue(task._hunt_loop())
        self.assertEqual(fights, ['神龙暗域#1', '神龙暗域#2', '神龙暗域#3'])

    def test_after_round_help_passes_until_nothing_left(self):
        """帮打：不看目标，活卡轮流打到没有能打的怪为止（限时模式「回打达标」等同帮打）。"""
        task = self._loop_task()
        task.config.update({**all_modes("限时打满"), "After Round": "回打达标"})
        state = {'alive': 2}
        card = task.CARDS[0]
        task._alive_cards = lambda region: [card] if region == '神龙暗域' and state['alive'] else []
        fights = []

        def fake_fight(c, k, **kw):
            fights.append(kw.get('early_exit'))
            state['alive'] -= 1
            return 'ok', 100

        task.fight_card = fake_fight
        self.assertTrue(task._hunt_loop())
        self.assertEqual(fights, [True, False])     # 阶段一 1 场 + 帮打一圈 1 场，随后无活卡
        self.assertEqual(task._ledger.monsters['神龙暗域#1']['fights'], 2)

    def test_after_round_refight_then_help(self):
        """回打达标后帮打：先补到达标，再把活怪按顺序轮流打一圈（这里打完怪就没了）。"""
        task, fights = self._refight_task("回打达标后帮打")
        state = {'left': 12}                   # 神龙三怪合计还能被打 12 场
        task._alive_cards = lambda region: (task.CARDS[:3] if region == '神龙暗域' and state['left'] else [])
        dmg = {'神龙暗域#1': 3_000_000, '神龙暗域#2': 1_000_000, '神龙暗域#3': 4_000_000}

        def fake_fight(c, k, **kw):
            fights.append(k)
            state['left'] -= 1
            return 'ok', dmg[k]

        task.fight_card = fake_fight
        self.assertTrue(task._hunt_loop())
        self.assertEqual(fights, ['神龙暗域#1', '神龙暗域#2', '神龙暗域#3',      # 一轮
                                  '神龙暗域#3', '神龙暗域#1'] + ['神龙暗域#2'] * 4   # 回打
                                 + ['神龙暗域#1', '神龙暗域#2', '神龙暗域#3'])   # 帮打一圈

    # ---- 每类各自的成绩模式 ----
    def test_after_round_stages_follow_per_type_modes(self):
        """阶段二步骤按三类各自的模式推导：全摸一下没有阶段二；回打只看有成绩目标的
        类型，剩下的都是限时/打死类时回打按帮打执行。"""
        from src.tasks.AbyssShadowsTask import _after_round_stages

        def config(**modes):
            return {**all_modes("奖励挡位"), "After Round": "回打达标", **modes}

        cases = [
            ({**all_modes("摸一下"), "After Round": "回打达标后帮打"}, ()),
            ({**all_modes("摸一下"), "After Round": "帮打"}, ()),
            ({**all_modes("奖励挡位"), "After Round": "退出"}, ()),
            ({**config(**{"Elite Mode": "限时打满", "General Mode": "打死为止",
                          "Boss Mode": "摸一下"})}, ("help",)),
            ({**config(**{"Elite Mode": "摸一下", "Boss Mode": "打死为止"})}, ("refight",)),
            ({**config(**{"Elite Mode": "自定义成绩", "Boss Mode": "限时打满",
                          "After Round": "回打达标后帮打"})}, ("refight", "help")),
            ({**config(**{"Elite Mode": "自定义成绩", "Boss Mode": "限时打满",
                          "After Round": "帮打"})}, ("help",)),
        ]
        for cfg, want in cases:
            with self.subTest(**cfg):
                self.assertEqual(_after_round_stages(cfg), want)

    def test_mixed_modes_tap_elite_kill_boss_skip_general(self):
        """精英摸一下、副将不打、首领打死为止：首轮连打首领到上限再摸满精英名额，
        帮打不再碰摸一下的精英和已封顶的首领。"""
        task = self._loop_task(lambda region: list(task.CARDS) if region == '神龙暗域' else [])
        task.config.update({"Elite Mode": "摸一下", "General Mode": "奖励挡位", "General Tier": "不打",
                            "Boss Mode": "打死为止", "After Round": "帮打", "Refight Cap": 2})
        fights = []
        task.fight_card = lambda c, k, **kw: fights.append((k, kw.get('can_claim'))) or ('ok', 100)
        self.assertTrue(task._hunt_loop())
        self.assertEqual(fights, [('神龙暗域#6', True), ('神龙暗域#6', False), ('神龙暗域#1', True),
                                  ('神龙暗域#2', True), ('神龙暗域#3', True)])
        self.assertEqual({t: task._ledger.used(t) for t in task.QUOTA},
                         {'elite': 3, 'general': 0, 'boss': 1})

    # ---- 打死为止与连打上限 ----
    def _kill_task(self, cap, lives):
        task = self._loop_task()
        task.config.update({**all_modes("打死为止"), "Refight Cap": cap})
        card = task.CARDS[0]
        state = {'lives': lives}
        task._alive_cards = lambda region: [card] if region == '神龙暗域' and state['lives'] else []

        def fake_fight(c, k, **kw):
            state['lives'] -= 1
            return 'ok', 100

        task.fight_card = fake_fight
        return task

    def test_kill_mode_unlimited_until_dead(self):
        """打死为止默认不限：同怪连打到已击败（章出现）才换，名额只占一次。"""
        task = self._kill_task(0, lives=3)
        self.assertTrue(task._hunt_loop())
        rec = task._ledger.monsters['神龙暗域#1']
        self.assertEqual((rec['fights'], rec['rw'], task._ledger.used('elite')), (3, True, 1))

    def test_kill_mode_cap_stops_focusing(self):
        """连打上限=2：打满 2 场仍未击败即换下一只。"""
        task = self._kill_task(2, lives=9)
        self.assertTrue(task._hunt_loop())
        self.assertEqual(task._ledger.monsters['神龙暗域#1']['fights'], 2)

    # ---- 低血量延后 / 账本续算 ----
    def test_low_hp_deferred_then_swept(self):
        """首扫读到低血量 → 关页延后，其余照打；全区扫完再回头补扫这些怪。"""
        task = self._loop_task(lambda region: list(task.CARDS[:3]) if region == '神龙暗域' else [])
        task.config.update(all_modes("限时打满"))
        calls = []

        def fake_fight(card, key, **kw):
            calls.append((key, kw.get('defer_hp')))
            if kw.get('defer_hp') and card['idx'] == 0:
                task._ledger.rec(key, 'elite')['hp'] = 11.5
                return 'deferred', 11.5
            return 'ok', 100

        task.fight_card = fake_fight
        self.assertTrue(task._hunt_loop())
        self.assertEqual(calls, [('神龙暗域#1', True), ('神龙暗域#2', True), ('神龙暗域#3', True),
                                 ('神龙暗域#1', False)])
        self.assertEqual(task._ledger.used('elite'), 3)

    def test_no_sweep_when_nothing_deferred(self):
        task = self._loop_task(lambda region: list(task.CARDS[:3]) if region == '神龙暗域' else [])
        task.config.update(all_modes("限时打满"))
        task.fight_card = lambda c, k, **kw: ('ok', 100)
        self.assertTrue(task._hunt_loop())
        # 首扫一圈 4 区（含书册进场），无延后 → 不再补扫（有延后会再切 4 次）
        self.assertEqual(len([c for c in task.calls if c[0] == 'enter']), 4)

    def test_ledger_done_skips_first_round(self):
        """重启续算：账本已标记一轮打完 → 直接进入「打满一轮后」阶段，不再重打一轮。"""
        task, fights = self._refight_task("回打达标")
        led = AbyssLedger()
        for key, dmg in (('神龙暗域#1', 300), ('神龙暗域#2', 100), ('神龙暗域#3', 400)):
            led.fought(key, 'elite', dmg * 10_000, reward=True)
        led.data['p1_done'] = True
        task._ledger_load = lambda: setattr(task, '_ledger', led)
        self.assertTrue(task._hunt_loop())
        self.assertEqual(fights, ['神龙暗域#3', '神龙暗域#1'] + ['神龙暗域#2'] * 4)

    def test_ledger_reopen_after_game_side_mismatch(self):
        """阶段二里怪物页「奖励剩余」与账本对不上（同实例换了号）→ 该类型名额按游戏侧
        重建、回头补一轮；重建后的战斗重新占名额并记账。"""
        task = self._loop_task()
        task.config.update({**all_modes("限时打满"), "After Round": "帮打"})
        led = AbyssLedger()
        led.fought('神龙暗域#1', 'elite', 100, reward=True)
        led.fought('神龙暗域#2', 'elite', 100, reward=True)
        led.data['p1_done'] = True
        task._ledger_load = lambda: setattr(task, '_ledger', led)
        game = {'used': 0}                      # 这个号其实一只都没打过
        task._alive_cards = lambda region: (task.CARDS[:2] if region == '神龙暗域'
                                            and game['used'] < 2 else [])
        fights = []

        def fake_fight(card, key, **kw):
            fights.append(key)
            # 怪物页在开打前读到游戏侧「奖励剩余 (6-已打)/6」
            AbyssShadowsTask._note_reward_left(task, 'elite', (6 - game['used'], 6))
            game['used'] += 1
            return 'ok', 100

        task.fight_card = fake_fight
        self.assertTrue(task._hunt_loop())
        # 第一场读到 6/6（账本记已用 2）→ 重建为 0 并要求补一轮；此后两场各占一个名额
        self.assertEqual(fights, ['神龙暗域#1', '神龙暗域#2'])
        self.assertEqual(task._ledger.used('elite'), 2)
        self.assertTrue(all(task._ledger.monsters[k]['rw'] for k in ('神龙暗域#1', '神龙暗域#2')))
        self.assertTrue(task._ledger.data['p1_done'])

    # ---- 活动级截止（「挑战结束」横幅 OCR 漏读的硬兜底）----
    def _endless_task(self):
        """怪永远打不完的帮打场景：每场 60 秒（假时钟），没有「挑战结束」横幅。"""
        import src.tasks.AbyssShadowsTask as ab
        task = self._loop_task(lambda region: [task.CARDS[0]] if region == '神龙暗域' else [])
        task.config.update({**all_modes("限时打满"), "After Round": "帮打"})
        clock = {'t': 1_000_000.0}

        class FakeTime:
            @staticmethod
            def time():
                return clock['t']

        def fake_fight(card, key, **kw):
            clock['t'] += 60          # 每场战斗推进 60 秒
            return 'ok', 100

        task.fight_card = fake_fight
        return task, ab, FakeTime, clock

    def test_deadline_stops_help_stage(self):
        """亲历集结结束 → 设 30 分钟截止；横幅从未出现时，截止前 FIGHT_RESERVE 起不再开新场
        （帮打不会再无限开新场），手头一场打完即收工。不为一场预留整场时间——挑战期在
        战斗中结束照常结算。"""
        task, ab, FakeTime, clock = self._endless_task()
        real = ab.time
        ab.time = FakeTime
        try:
            self.assertTrue(task._hunt_loop())
        finally:
            ab.time = real
        # 每场 60 秒：截止前 45 秒起不再开新场 → 共开 30 场，最后一场恰好打到截止时刻
        self.assertGreaterEqual(len([c for c in task.calls if c[0] == 'report']), 28)
        self.assertLessEqual(clock['t'] - 1_000_000.0, task.CHALLENGE_SECS)
        self.assertTrue(task._finish)

    def test_no_deadline_on_resume_path(self):
        """崩溃恢复路径不知道活动何时开场 → 不设截止（只靠「挑战结束」横幅）。"""
        task, ab, FakeTime, clock = self._endless_task()
        real = ab.time
        ab.time = FakeTime
        try:
            # 恢复路径没有截止：这里让第 5 场后横幅出现，验证收工靠的是横幅而非时间
            inner = task.fight_card
            n = {'i': 0}

            def fight_then_banner(card, key, **kw):
                n['i'] += 1
                if n['i'] >= 5:
                    task.texts = [(0.513, 0.105, '挑战结束 00:36')]
                return inner(card, key, **kw)

            task.fight_card = fight_then_banner
            self.assertTrue(task._hunt_loop(resume=('scene', '孔雀暗域')))
        finally:
            ab.time = real
        self.assertIsNone(task._deadline)
        self.assertEqual(n['i'], 5)
        self.assertTrue(task._finish)

    def test_late_entry_with_hidden_timer_uses_an_upper_bound(self):
        """迟到进场（到场时集结已结束）没法亲历开场 → 按「此刻=开场」给一个上界：
        真实截止只会更早（最多早一个迟到量），届时由横幅收工；兜底范围缩小但仍有上界。"""
        task, ab, FakeTime, clock = self._endless_task()
        real = ab.time
        ab.time = FakeTime
        try:
            self.assertTrue(task._hunt_loop())
        finally:
            ab.time = real
        self.assertEqual(task._deadline, 1_000_000.0 + task.CHALLENGE_SECS)

    def test_failed_entry_in_ending_window_finishes(self):
        """收尾窗口（截止前 FIGHT_RESERVE+ENDING_SLACK）内进场失败——多为跑图途中挑战期
        结束、点挑战无效——按活动结束收工（任务 True），且不反复进场。"""
        task, ab, FakeTime, clock = self._endless_task()
        real = ab.time
        ab.time = FakeTime
        try:
            window = 1_000_000.0 + task.CHALLENGE_SECS - task.FIGHT_RESERVE - task.ENDING_SLACK
            inner = task.fight_card
            failed = []

            def fail_inside_window(card, key, **kw):
                if clock['t'] > window:
                    failed.append(key)
                    return task._entry_timeout(), None
                return inner(card, key, **kw)

            task.fight_card = fail_inside_window
            self.assertTrue(task._hunt_loop())
        finally:
            ab.time = real
        self.assertEqual(len(failed), 1)            # 只失败这一次就收工
        self.assertTrue(task._finish)

    def test_failed_entry_outside_window_fails_task(self):
        """窗口之前的进场失败照旧判任务失败；崩溃恢复路径没设截止，同样不放宽。"""
        for resume in (None, ('scene', '孔雀暗域')):
            with self.subTest(resume=resume):
                task, ab, FakeTime, clock = self._endless_task()
                clock['t'] = 10_000_000.0       # 距开场很久：恢复路径下没有截止，不能据时间放宽
                real = ab.time
                ab.time = FakeTime
                try:
                    task.fight_card = lambda c, k, **kw: ('failed', None)
                    self.assertFalse(task._hunt_loop(resume=resume))
                    self.assertFalse(task._finish)
                finally:
                    ab.time = real


@_requires_ok
@unittest.skipUnless(os.path.isdir(_ASSET_LIB), "需要本地素材库（怪物页血条真实帧）")
class HpFillRatioTest(unittest.TestCase):
    """血量像素兜底：条上文字 OCR 失败时量血条红色填充占比。真实帧验证——五帧怪物页与
    条上文字读数一致（≤0.15 个百分点），非怪物页一律定位不到（None），重采样分辨率稳定。"""

    def test_fill_ratio_matches_bar_text(self):
        from src.tasks.abyss_vision import hp_fill_ratio
        for num, want in (('270', 100.0), ('271', 100.0), ('278', 81.35), ('279', 100.0), ('289', 11.5)):
            with self.subTest(frame=num):
                got = hp_fill_ratio(_asset_frame(num))
                self.assertIsNotNone(got)
                self.assertLessEqual(abs(got - want), 0.15)

    def test_resampled_resolutions(self):
        import cv2
        from src.tasks.abyss_vision import hp_fill_ratio
        for height, width in ((720, 1280), (1440, 2560)):
            for num, want in (('278', 81.35), ('289', 11.5)):
                with self.subTest(frame=num, res=height):
                    img = cv2.resize(_asset_frame(num), (width, height), interpolation=cv2.INTER_CUBIC)
                    got = hp_fill_ratio(img)
                    self.assertIsNotNone(got)
                    self.assertLessEqual(abs(got - want), 0.3)

    def test_non_monster_pages_return_none(self):
        import numpy as np
        from src.tasks.abyss_vision import hp_fill_ratio
        for num in ('274', '275', '276', '280', '281', '283', '284', '285', '287', '290', '292',
                    '261', '268', '272', '286'):
            with self.subTest(frame=num):
                self.assertIsNone(hp_fill_ratio(_asset_frame(num)))
        self.assertIsNone(hp_fill_ratio(np.zeros((1080, 1920, 3), np.uint8)))   # 测试桩假帧


_requires_report_frames = unittest.skipUnless(_ASSET_LIB.is_dir(), "需要本地战报素材")


@_requires_ok
class RegionStateFrameTest(unittest.TestCase):
    """用运行时模板验证战报左列的红蛋与封印，以及怪物卡片上的已击败印章。"""

    CLEARED = {'290': ('白藏主暗域', 'egg'), '291': ('白藏主暗域', 'sealed')}   # 帧 → (区, 状态)

    def setUp(self):
        from ok.feature.FeatureSet import FeatureSet
        assets = os.path.join(REPO_ROOT, 'assets')
        # 与运行时同参（src/config.py template_matching：方差 0.002、默认阈值 0.8）
        fs = FeatureSet(False, os.path.join(assets, 'coco_annotations.json'), 0.002, 0.002,
                        default_threshold=0.8, template_folder=os.path.join(assets, 'templates'))
        self.task = _vision_task(feature_set=fs)

    def test_stamp_over_red_portrait(self):
        import cv2
        import numpy as np

        crop = Path(__file__).with_name('fixtures') / 'abyss_elite_cards.png'
        portraits = cv2.imdecode(np.fromfile(crop, np.uint8), cv2.IMREAD_COLOR)
        report = np.zeros((1080, 1920, 3), dtype=np.uint8)
        report[610:750, 650:1150] = portraits
        for w, h in ((1920, 1080), (1280, 720), (2560, 1440)):
            with self.subTest(size=(w, h)):
                self.task.executor.method = SimpleNamespace(width=w, height=h)
                self.task.executor.frame = cv2.resize(report, (w, h), interpolation=cv2.INTER_CUBIC)
                self.assertFalse(self.task._card_sealed(self.task.CARDS[0]))
                self.assertTrue(self.task._card_sealed(self.task.CARDS[1]))

    @_requires_report_frames
    def test_states_on_real_frames(self):
        for size in ((1920, 1080), (2560, 1440), (1280, 720)):
            for num in ('284', '285', '287', '290', '291'):
                _set_vision_frame(self.task, num, size)
                for region in AbyssShadowsTask.BOOK_POINTS:
                    want = self.CLEARED.get(num)
                    want = want[1] if want and want[0] == region else None
                    with self.subTest(frame=num, region=region, size=size):
                        self.assertEqual(self.task.region_state(region), want)

    @_requires_report_frames
    def test_card_stamps_on_real_reports(self):
        # 卡位按 CARDS 排列，自下而上、同排从左到右。奖励弹窗盖住底层红章。
        defeated = {'284': {2}, '285': {0, 1, 2}, '287': {1, 2, 3, 4},
                    '290': {0, 1, 2, 3, 4, 5}, '291': set(), '281': set()}
        for size in ((1920, 1080), (2560, 1440), (1280, 720)):
            for num, expected in defeated.items():
                with self.subTest(frame=num, size=size):
                    _set_vision_frame(self.task, num, size)
                    hits = {card['idx'] for card in self.task.CARDS if self.task._card_sealed(card)}
                    self.assertEqual(hits, expected)

    @_requires_report_frames
    def test_selected_report_region(self):
        for size in ((1280, 720), (1600, 900), (1920, 1080), (2560, 1440)):
            for num, region in (('284', '孔雀暗域'), ('285', '神龙暗域'), ('287', '白藏主暗域'),
                                ('290', None), ('291', None)):
                with self.subTest(frame=num, size=size):
                    _set_vision_frame(self.task, num, size)
                    selected = [r for r in self.task.SIDE_POINTS if self.task._report_region_selected(r)]
                    self.assertEqual(selected, [region] if region else [])


def _ocr_replay_task():
    from ok.feature.FeatureSet import FeatureSet
    from tools.ocr_audit import _create_engine

    engine = _create_engine(None)
    assets = Path(REPO_ROOT) / 'assets'
    task = _vision_task(
        config={'ocr': {'default': {'lib': 'onnxocr'}}}, ocr_po_translation=None, text_fix={},
        debug=False, blocked_by_pause=lambda: False, ocr_lib=lambda lib: engine,
        # 准备鼓等模板识别在生产里走 feature_set，回放任务同样带上
        feature_set=FeatureSet(False, str(assets / 'coco_annotations.json'), 0.002, 0.002,
                               default_threshold=0.8, template_folder=str(assets / 'templates')),
    )

    def sleep(_seconds):
        # 回放帧画面不变但每次等待换新身份：任务的「连续 N 张新帧确认」按实况数帧，
        # 不必靠超时降级放行（取到 None 说明用例还没设帧，保持 None）
        frame = task.executor.frame
        task.executor.frame = None if frame is None else frame.copy()

    task.sleep = sleep
    return task


@_requires_ok
@unittest.skipUnless(find_spec('onnxocr'), "需要应用 OCR")
class ChallengeNoticeFrameTest(unittest.TestCase):
    def test_cropped_refusals_at_supported_sizes(self):
        import cv2
        import numpy as np

        task = _ocr_replay_task()
        crop = Path(__file__).with_name('fixtures') / 'abyss_challenge_notices.png'
        sheet = cv2.imdecode(np.fromfile(crop, dtype=np.uint8), cv2.IMREAD_COLOR)
        x, y, right, bottom = task.CHALLENGE_NOTICE_BOX
        for pixels, expected in zip(np.vsplit(sheet, 2), ('busy', 'finish'), strict=True):
            frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
            frame[int(1080 * y):int(1080 * bottom), int(1920 * x):int(1920 * right)] = pixels
            for w, h in ((1280, 720), (1600, 900), (1920, 1080), (2560, 1440)):
                with self.subTest(size=(w, h), expected=expected):
                    task.executor.method = SimpleNamespace(width=w, height=h)
                    task.executor.frame = cv2.resize(frame, (w, h), interpolation=cv2.INTER_CUBIC)
                    self.assertEqual(task._challenge_notice(), expected)


@_requires_ok
@unittest.skipUnless(os.path.isdir(_ASSET_LIB) and find_spec('onnxocr'), "需要本地截图和应用 OCR")
class AbyssOcrFrameTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.task = _ocr_replay_task()

    def test_open_activity_checks_difficulty_and_progress(self):
        from unittest.mock import patch

        task = self.task
        for width in (1280, 1600, 1920, 2560):
            size = (width, width * 9 // 16)
            for diff in ('难', '极'):
                with self.subTest(width=width, difficulty=diff):
                    _set_vision_frame(task, '261', size)
                    self.assertEqual(task.select_page_state(), 'closed')
                    clicks = []

                    def click_point(x, y, **_):
                        clicks.append((x, y))
                        frame = '262' if (x, y) == task.DIFF_ARROW_POINT else '261'
                        _set_vision_frame(task, frame, size)

                    def click_button(button, **_):
                        if isinstance(button, list):
                            button, = button
                        clicks.append(button.name)
                        frame = {'开启': '266', '确定': '267'}[button.name]
                        _set_vision_frame(task, frame, size)

                    with (patch.object(task, 'config', {'Difficulty': diff}),
                          patch.object(task, 'wait_until', side_effect=lambda condition, **_: condition()),
                          patch.object(task, 'click_relative', side_effect=click_point),
                          patch.object(task, 'click_box', side_effect=click_button),
                          patch.object(task, 'log_warning')):
                        matches = diff == '极'
                        self.assertEqual(task.open_activity(), matches)
                        expected = [task.DIFF_ARROW_POINT, task.DIFF_POINTS[diff], '开启']
                        self.assertEqual(clicks, expected + (['确定'] if matches else []))

    def test_select_page_requires_book_progress_or_open_button(self):
        for number, expected in (('260', None), ('261', 'closed'), ('265', 'closed'), ('267', 'open'), ('268', None)):
            with self.subTest(frame=number):
                _set_vision_frame(self.task, number)
                self.assertEqual(self.task.select_page_state(), expected)

    def test_resumed_exit_checks_prompt_on_the_frame_that_supplies_the_button(self):
        from unittest.mock import patch

        task = self.task
        for score, next_frame, expected_button in ((9, '276', '确定'), (0, '276', '取消'),
                                                   (9, '266', None), (0, '288', None), (9, '277', None)):
            with self.subTest(score=score, next_frame=next_frame):
                _set_vision_frame(task, '276')

                def poll(check, **_):
                    _set_vision_frame(task, next_frame)
                    return check()

                with (patch.object(task, 'wait_until', side_effect=poll),
                      patch.object(task, 'click_box') as click, patch.object(task, '_apply_abyss_controls') as controls,
                      patch.object(task, '_settle_click_through', return_value=(True, 71)) as settle,
                      patch.object(task, '_battle_watch', return_value=(True, 71)) as watch):
                    result = task._resume_battle({'key': '神龙暗域#1', 'target': 1, 'confirmed_score': score})
                self.assertEqual(bool(click.call_args), expected_button is not None)
                if expected_button:
                    self.assertEqual(click.call_args.args[0].name, expected_button)
                self.assertEqual(bool(controls.call_count), expected_button == '取消')
                self.assertEqual(bool(watch.call_count), expected_button is not None)
                self.assertEqual(bool(settle.call_count), next_frame == '277')
                self.assertEqual(result, (True, 71) if expected_button or next_frame == '277' else (False, None))

    def test_return_home_cancels_opening_and_accepts_exit(self):
        from unittest.mock import patch

        for number, expected in (('60', '确认'), ('61', '确定'), ('276', '确定'), ('266', '取消'),
                                 ('129a', '取消'), ('05', '取消'), ('288', '取消')):
            with self.subTest(frame=number):
                _set_vision_frame(self.task, number)
                with (patch.object(self.task, 'wait_until', side_effect=lambda condition, **_: condition()),
                      patch.object(self.task, 'click_box') as click):
                    self.assertTrue(self.task._dismiss_exit_confirm())
                    self.assertEqual(click.call_args.args[0].name, expected)

    def test_resume_closes_scene_overlays_without_claiming_rewards(self):
        from unittest.mock import patch

        from ok.feature.FeatureSet import FeatureSet

        assets = Path(REPO_ROOT) / 'assets'
        features = FeatureSet(False, str(assets / 'coco_annotations.json'), 0.002, 0.002,
                              default_threshold=0.8, template_folder=str(assets / 'templates'))
        task = self.task
        for width in (1280, 1600, 1920, 2560):
            size = (width, width * 9 // 16)
            for frame, expected in (('280', ['空白']), ('281', ['红叉']), ('282', ['卷轴', '红叉']),
                                    ('283', ['红叉']), ('284', []), ('292', ['空白']), ('268', [])):
                with self.subTest(width=width, frame=frame):
                    _set_vision_frame(task, frame, size)
                    self.assertEqual(task._resume_state()[0], 'scene')
                    clicks = []

                    def close_scroll(rect, **_):
                        self.assertEqual(rect, task.GAIN_TAP_RECT)
                        clicks.append('卷轴')
                        _set_vision_frame(task, '283', size)

                    def close_table(name, box, threshold, **_):
                        hit = task.find_one(name, box=box, threshold=threshold)
                        self.assertIsNotNone(hit)
                        self.assertAlmostEqual((hit.x + hit.width / 2) / width, 0.886, delta=0.005)
                        clicks.append('红叉')
                        _set_vision_frame(task, '268', size)
                        return hit

                    def close_by_tap(x, y, **_):
                        self.assertEqual((x, y), (0.50, 0.94))
                        clicks.append('空白')
                        _set_vision_frame(task, '268', size)

                    with (patch.object(task.executor, 'feature_set', features, create=True),
                          patch.object(task, 'wait_until', side_effect=lambda condition, **_: condition()),
                          patch.object(task, 'sleep', lambda *_: None),
                          patch.object(task, 'wait_click_feature', side_effect=close_table),
                          patch.object(task, 'click_rect_random', side_effect=close_scroll),
                          patch.object(task, 'click_relative', side_effect=close_by_tap)):
                        self.assertTrue(task._close_scene_overlay())
                        self.assertEqual(clicks, expected)

    def test_challenge_notice_ignores_monster_battle_and_popup_text(self):
        for number in ('270', '271', '274', '275', '276', '277', '278', '279', '286', '288', '289', '293'):
            with self.subTest(frame=number):
                _set_vision_frame(self.task, number)
                self.assertIsNone(self.task._challenge_notice())

    def test_monster_page(self):
        for num, expected in (
            ('270', (True, 100.0, (6, 6))),
            ('278', (True, 81.35, (4, 4))),
            ('279', (True, 100.0, (2, 2))),
            ('289', (True, 11.5, (1, 6))),
            ('269', (False, None, None)),
            ('281', (False, None, None)),
        ):
            with self.subTest(frame=num):
                _set_vision_frame(self.task, num)
                self.assertEqual((self.task._monster_page_open(), self.task._read_hp(),
                                  self.task._read_reward_left()), expected)

    def test_resume_state_uses_abyss_battle_signatures(self):
        for width in (1280, 1600, 1920, 2560):
            for num, expected in (
                ('76', None), ('211', None), ('274', ('battle', None)), ('275', ('battle', None)),
                ('276', ('battle', None)), ('277', ('settlement', None)), ('294', None), ('295', None),
            ):
                with self.subTest(width=width, frame=num):
                    _set_vision_frame(self.task, num, (width, width * 9 // 16))
                    self.assertEqual(self.task._resume_state(), expected)

    def test_switch_region_from_report_preview(self):
        from unittest.mock import patch

        task = self.task
        _set_vision_frame(task, '284')
        self.assertEqual(task._current_region_name(), '孔雀暗域')

        def select_tab(x, y, **_):
            self.assertEqual((x, y), task.SIDE_POINTS['神龙暗域'])
            _set_vision_frame(task, '285')

        with (patch.object(task, 'click_relative', side_effect=select_tab) as select,
              patch.object(task, 'region_state', return_value=None),
              patch.object(task, 'wait_click_ocr') as click_text):
            self.assertTrue(task._switch_region_via_report('孔雀暗域'))
            select.assert_not_called()
            self.assertTrue(task._switch_region_via_report('神龙暗域'))
            self.assertTrue(task._report_region_selected('神龙暗域'))
            self.assertEqual(task._current_region_name(), '孔雀暗域')
            select.assert_called_once()
            click_text.assert_not_called()

    def test_fight_card_rejects_a_different_monster_type(self):
        from unittest.mock import patch

        _set_vision_frame(self.task, '270')
        def read(match, box, **_):
            return self.task.ocr(match=match, box=box)

        with (patch.object(self.task, '_switch_region_via_report', return_value=True),
              patch.object(self.task, '_card_sealed', return_value=False),
              patch.object(self.task, 'click_relative'), patch.object(self.task, 'log_warning'),
              patch.object(self.task, 'wait_ocr', side_effect=read),
              patch.object(self.task, '_close_monster_page') as close):
            result = self.task.fight_card(self.task.CARDS[3], '神龙暗域#4')
            self.assertEqual(result, ('failed', None))
            close.assert_called_once_with()

    def test_deferred_remote_card_reselects_tab_after_return(self):
        from unittest.mock import patch

        task = self.task
        region = '神龙暗域'
        card = task.CARDS[3]
        _set_vision_frame(task, '284')
        clicks = []

        def click(x, y, **_):
            clicks.append((x, y))
            if (x, y) == task.SIDE_POINTS[region]:
                _set_vision_frame(task, '285')
            else:
                self.assertEqual((x, y), card['click'])
                self.assertTrue(task._report_region_selected(region))
                _set_vision_frame(task, '278')

        with (patch.object(task, '_ledger', AbyssLedger()),
              patch.object(task, 'config', dict(task.default_config, **{'General Low HP Skip': '90'})),
              patch.object(task, 'region_state', return_value=None),
              patch.object(task, 'click_relative', side_effect=click),
              patch.object(task, 'wait_ocr', side_effect=lambda match, box, **_: task.ocr(match=match, box=box)),
              patch.object(task, '_close_monster_page', side_effect=lambda: _set_vision_frame(task, '284') or True),
              patch.object(task, '_card_sealed', return_value=False),
              patch.object(task, 'plan_cards', return_value=([card], False)) as read_cards):
            self.assertEqual(task._fight_once(region, card, defer_hp=True), 'deferred')
            self.assertEqual(task._ledger.monsters['神龙暗域#4']['hp'], 81.35)
            self.assertNotIn('孔雀暗域#4', task._ledger.monsters)
            self.assertTrue(task._report_region_selected('孔雀暗域'))
            self.assertEqual(task._alive_cards(region), [card])
            self.assertTrue(task._report_region_selected(region))
            read_cards.assert_called_once()
            self.assertEqual(clicks, [task.SIDE_POINTS[region], card['click'], task.SIDE_POINTS[region]])

    def test_walk_only_accepts_unobscured_challenge(self):
        """走图等待只认没被遮挡的「挑战」；已是战斗（含悬着退出确认的）或结算就报对应状态；
        场景、怪物页（含被契灵弹窗盖住的）都不认。"""
        from unittest.mock import patch

        task = self.task
        with (patch.object(task, 'wait_until', side_effect=lambda cond, **kw: cond()),
              patch.object(task, 'log_warning'), patch.object(task, 'snapshot'),
              patch.object(task, '_enabled', True), patch.object(task, 'wait_click_ocr') as confirm):
            for frame, expected in (('269', None), ('270', None), ('271', 'ready'), ('273', None),
                                    ('276', 'battle'), ('277', 'settlement'), ('289', 'ready')):
                with self.subTest(frame=frame):
                    _set_vision_frame(task, frame)
                    entry, hit = task._await_challenge(task.CARDS[0], '神龙暗域#1')
                    if expected in ('battle', 'settlement'):
                        self.assertEqual((entry, hit), (expected, None))
                    else:
                        self.assertEqual(getattr(hit, 'name', None), '挑战' if expected else None)
            confirm.assert_not_called()

    def test_fight_underway_states_on_real_frames(self):
        """「挑战」已被点下后的画面认得出准备页、战斗（含左上悬着退出确认的）和结算；
        场景（集结中、走图到站而详情页没重开）和怪物页（含弹窗压着的）都不算。"""
        task = self.task
        for frame, expected in (('359', 'prepare'), ('362', 'battle'), ('274', 'battle'), ('275', 'battle'),
                                ('276', 'battle'), ('277', 'settlement'), ('363', None), ('268', None),
                                ('269', None), ('270', None), ('271', None), ('289', None), ('364', None)):
            with self.subTest(frame=frame):
                _set_vision_frame(task, frame)
                self.assertEqual(task._fight_underway(), expected)

    def test_go_reclick_leaves_the_arrived_challenge_button_alone(self):
        """实机取证回放：点「前往」后详情页收起走图，3 秒窗口将满时到站、按钮已是「挑战」。
        补点只能点还看得见的「前往」，这一下留给开战流程（它先记本场身份、再认应答）。"""
        from unittest.mock import patch

        task = self.task
        _set_vision_frame(task, '270')
        go, = task.ocr(match=re.compile('^前往$'), box=task.box_of_screen(*task.GO_BOX))
        clicks = []

        def click(hit, **_):
            clicks.append(hit.name)
            if hit.name == '前往':
                _set_vision_frame(task, '363')      # 详情页收起，角色走图

        with (patch.object(task, '_enabled', True), patch.object(task, 'click_box', side_effect=click),
              patch.object(task, 'wait_until', side_effect=lambda cond, **kw: cond()),
              _window_clock(task) as Clock):
            began, tick = Clock.t, task.sleep

            def sleep(seconds):
                tick(seconds)
                if Clock.t - began >= 3:
                    _set_vision_frame(task, '271')  # 到站：详情页重开，按钮变成「挑战」

            task.sleep = sleep
            entry, button = task._await_challenge(task.CARDS[0], '神龙暗域#1', go_button=go)
        self.assertEqual(clicks, ['前往'])
        self.assertEqual((entry, button.name), ('ready', '挑战'))

    def test_walk_into_a_running_battle_continues_the_fight(self):
        """取证帧回放：走图途中战斗已经开打（当前成绩已在跳）。等「挑战」的流程要认出来，
        记下本场身份后接着看护到结算，而不是 12 秒后判失败、回庭院把这场收掉。"""
        from unittest.mock import patch

        task = self.task
        card = next(c for c in task.CARDS if c['type'] == 'elite' and c['idx'] == 2)
        _set_vision_frame(task, '270')
        clicks = []

        def click(hit, **_):
            clicks.append(hit.name)
            if hit.name == '前往':
                _set_vision_frame(task, '362')

        def read(match, box, **_):
            return task.ocr(match=match, box=box)

        with (patch.object(task, 'wait_until', side_effect=lambda cond, **kw: cond()),
              patch.object(task, 'wait_ocr', side_effect=read),
              patch.object(task, 'click_box', side_effect=click),
              patch.object(task, '_ledger', AbyssLedger()), patch.object(task, '_ledger_save'),
              patch.object(task, 'change_auto'), patch.object(task, '_fight_target', return_value=None),
              patch.object(task, '_battle_watch', return_value=(True, 48_679)) as watch,
              patch.object(task, '_enabled', True)):
            self.assertEqual(task._fight_from_page(card, '黑豹暗域#3'), ('ok', 48_679))
            self.assertEqual(task._ledger.monsters['黑豹暗域#3']['type'], 'elite')
        self.assertEqual(clicks, ['前往'])
        watch.assert_called_once_with({}, '黑豹暗域#3', target=None)

    def test_cross_region_prompt_over_the_go_button_is_handled_as_a_prompt(self):
        """实机取证：跨区弹窗压在怪物页上，底下的「前往」仍读得到。这时只认弹窗——目的地读得出、
        确定只点一次，弹窗底下的按钮不算就位，也不会被再点。"""
        from unittest.mock import patch

        from src.tasks.AbyssShadowsTask import _GOTO_RE

        task = self.task
        card = next(c for c in task.CARDS if c['type'] == 'general')
        _set_vision_frame(task, '364')
        self.assertEqual(_GOTO_RE.search(task._popup_text()).group(1), '白藏主暗域')
        self.assertTrue(task.ocr(match=re.compile('^前往$'), box=task.box_of_screen(*task.GO_BOX)))
        clicks = []

        def click(hit, **_):
            clicks.append(hit.name)
            _set_vision_frame(task, '289')

        with (patch.object(task, '_enabled', True), patch.object(task, 'log_warning'),
              patch.object(task, 'snapshot'), patch.object(task, 'click_box', side_effect=click),
              patch.object(task, 'wait_until', side_effect=lambda cond, **kw: cond())):
            task._await_challenge(card, '白藏主暗域#1')
        self.assertEqual(clicks, ['确定'])

    def test_assembly_countdown_is_read_only_from_the_scene_banner(self):
        """顶栏「集结中 MM:SS」读出剩余秒数；进攻中的场景、怪物页（顶栏被系统广播盖住）和战斗页读不出。"""
        from src.tasks.AbyssShadowsTask import _assembly_seconds_left

        task = self.task
        for frame, left in (('268', 145), ('269', 132), ('363', None), ('270', None), ('271', None),
                            ('362', None)):
            with self.subTest(frame=frame):
                _set_vision_frame(task, frame)
                self.assertEqual(_assembly_seconds_left(task._read_event_status()), left)

    def test_wait_assembly_enters_during_the_last_seconds_of_the_countdown(self):
        """真实倒计时文本驱动放行：剩余不超过提前量就返回 ready，并记下集结结束的时刻。"""
        import time
        from unittest.mock import patch

        task = self.task
        _set_vision_frame(task, '268')
        with (patch.object(task, '_enabled', True), patch.object(task, 'sleep'), patch.object(task, 'ASSEMBLY_LEAD', 145)):
            self.assertEqual(task.wait_assembly(), 'ready')
            self.assertAlmostEqual(task._assembly_ends - time.time(), 145, delta=5)

    def test_a_walk_that_ends_in_the_target_scene_without_the_detail_page_is_told_from_a_lost_page(self):
        """走完没等到「挑战」：人在目标暗域的场景里、怪物页没了（取证帧，白藏主暗域）→ 到站后详情页
        没有重新弹出来，从战报再点开就能接着打。怪物页开着、战斗里、或人在别的暗域都不算。"""
        task = self.task
        for frame, destination, expected in (('363', '白藏主暗域', True), ('363', '神龙暗域', False),
                                             ('270', '神龙暗域', False), ('271', '神龙暗域', False),
                                             ('362', '黑豹暗域', False)):
            with self.subTest(frame=frame, destination=destination):
                _set_vision_frame(task, frame)
                self.assertEqual(task._arrived_without_page(destination), expected)

    def test_cross_region_prompt_must_match_requested_region(self):
        from unittest.mock import patch

        task = self.task
        for size in ((1280, 720), (1600, 900), (1920, 1080), (2560, 1440)):
            with self.subTest(size=size):
                _set_vision_frame(task, '288', size)
                self.assertEqual([b.name for b in task.ocr(box=task.box_of_screen(*task.TYPE_TAG_BOX))], ['精英'])
                clicked = []

                def click(hit, **_):
                    # 新口径走同帧派发 click_box：点「取消」后弹窗消失（切到无弹窗的怪物页）
                    clicked.append(hit.name)
                    _set_vision_frame(task, '289', size)

                with (patch.object(task, '_enabled', True), patch.object(task, 'log_warning'),
                      patch.object(task, 'wait_until', side_effect=lambda cond, **_: cond()),
                      patch.object(task, 'click_box', side_effect=click) as click_ok):
                    self.assertEqual(task._await_challenge(task.CARDS[0], '神龙暗域#1'), ('failed', None))
                    # 只点了「取消」一次；消失信号两帧确认生效，没有补点，更没碰「确定」
                    self.assertEqual(clicked, ['取消'])
                    self.assertTrue(all(c.args[0].name == '取消' for c in click_ok.call_args_list))

    def test_cross_region_walk_and_reward_confirmation(self):
        from unittest.mock import patch

        task = self.task
        _set_vision_frame(task, '270')
        clicks = []
        frames = iter(('288', '289', '286', '274'))
        def read(match, box, **_):
            return task.ocr(match=match, box=box)

        def click(hit, **_):
            clicks.append(hit.name)
            _set_vision_frame(task, next(frames))

        def click_text(match, box, **_):
            hits = read(match, box)
            if hits:
                click(hits[0])
            return bool(hits)

        with (patch.object(task, 'wait_until', side_effect=lambda cond, **kw: cond()),
              patch.object(task, 'wait_ocr', side_effect=read),
              patch.object(task, 'wait_click_ocr', side_effect=click_text),
              patch.object(task, 'click_box', side_effect=click),
              patch.object(task, 'click_relative') as remember, patch.object(task, '_close_type') as close_type,
              patch.object(task, '_ledger_save'),
              patch.object(task, 'change_auto'), patch.object(task, '_fight_target', return_value=None),
              patch.object(task, '_battle_watch', return_value=(True, None)), patch.object(task, '_enabled', True)):
            self.assertEqual(task._fight_from_page(task.CARDS[0], '白藏主暗域#1'), ('ok', None))
            self.assertEqual(clicks, ['前往', '确定', '挑战', '确定'])
            remember.assert_called_once_with(*task.NO_REMEMBER_POINT, after_sleep=0.6)
            close_type.assert_called_once_with('elite', '零奖励确认弹窗')

    def test_reward_only_round_cancels_prompt_with_unreadable_counter(self):
        from unittest.mock import patch

        task = self.task
        for frame_id, action in (('270', '前往'), ('289', '挑战')):
            with self.subTest(path=action):
                _set_vision_frame(task, frame_id)
                clicks = []

                def click_button(hit, **kwargs):
                    # 所有点击走同帧派发 click_box：进怪物页后出零奖励弹窗（286），
                    # 弹窗上点「取消」后回到无弹窗的怪物页
                    if isinstance(hit, list):
                        hit, = hit
                    clicks.append(hit.name)
                    _set_vision_frame(task, frame_id if hit.name == '取消' else '286')

                with (patch.object(task, '_enabled', True), patch.object(task, '_finish', False),
                      patch.object(task, '_deadline', None), patch.object(task, '_ledger', AbyssLedger()),
                      patch.object(task, 'config', dict(task.default_config)),
                      patch.object(task, '_type_exhausted', set()), patch.object(task, '_ledger_save'),
                      patch.object(task, '_switch_region_via_report', return_value=True),
                      patch.object(task, '_card_sealed', return_value=False),
                      patch.object(task, '_deploy_preset_and_lock', return_value=True),
                      patch.object(task, '_read_reward_left', return_value=None),
                      patch.object(task, '_close_monster_page', return_value=True),
                      patch.object(task, 'wait_ocr', side_effect=lambda match, box, **_: task.ocr(match=match, box=box)),
                      patch.object(task, 'wait_until', side_effect=lambda cond, **_: cond()),
                      patch.object(task, 'click_relative') as point, patch.object(task, 'click_box', side_effect=click_button)):
                    self.assertEqual(task.fight_card(task.CARDS[0], '神龙暗域#1', require_reward=True),
                                     ('no_reward', None))
                    self.assertEqual(clicks, [action, '取消'])
                    point.assert_called_once_with(*task.CARDS[0]['click'], after_sleep=1.2)
                    self.assertFalse(task._type_open('elite'))

    def test_battle_score_and_settlement_damage(self):
        for num, expected in (
            ('274', (0, None)), ('275', (3_083_419, None)), ('276', (40_127_132, None)),
            ('277', (None, 64_363_257)), ('281', (None, None)), ('294', (None, None)),
        ):
            with self.subTest(frame=num):
                _set_vision_frame(self.task, num)
                self.assertEqual((self.task._read_score(), self.task._read_settle_damage()), expected)

    def test_boss_hp_bar(self):
        from src.tasks.abyss_vision import bar_max_hp

        for num, expected in (
            ('274', 67_200_000), ('275', 67_200_000), ('276', 67_200_000),
            ('268', None), ('269', None), ('277', None),
        ):
            with self.subTest(frame=num):
                _set_vision_frame(self.task, num)
                box = self.task.box_of_screen(*self.task.BOSS_HP_BOX)
                texts = [hit.name for hit in self.task.ocr(box=box)]
                self.assertEqual(bar_max_hp(texts, 'elite'), expected)

    def test_finish_banner(self):
        for num, expected in (('268', False), ('284', False), ('293', True), ('277', False)):
            with self.subTest(frame=num):
                _set_vision_frame(self.task, num)
                self.task._finish = False
                self.task._deadline = None
                self.task._check_finish()
                self.assertEqual(self.task._finish, expected)

    def test_popup_text_distinguishes_entry_prompts(self):
        from src.tasks.AbyssShadowsTask import _GOTO_RE, _NO_REWARD_RE

        for num, expected in (
            ('286', (False, True)), ('288', (True, False)), ('266', (False, False)),
            ('273', (False, False)), ('276', (False, False)), ('289', (False, False)),
        ):
            with self.subTest(frame=num):
                _set_vision_frame(self.task, num)
                box = self.task.box_of_screen(*self.task.POPUP_TEXT_BOX)
                self.assertEqual(tuple(bool(self.task.ocr(box=box, match=pattern))
                                       for pattern in (_GOTO_RE, _NO_REWARD_RE)), expected)


if __name__ == '__main__':
    unittest.main()
