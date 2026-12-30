"""滚动条滑块识别、列表回顶 helper 与「今日已打完」toast 兜底单测。

不启动窗口、不连接游戏：滑块判定用合成帧复现实测几何
（式神录预设列表/御魂页面板/战斗准备面板的 strip/track 三态），
toast 用实测文案与槽位，断言：
- _scrollbar_thumb_ratio：滑块在轨道上/中/下的比例判定与阈值余量，无滑块 None；
- _detect_scrollbar_thumb：两帧差分自适应定位滑块（无标定几何通用），
  御魂页布局下滑块条当选、行尾图标列/行块淘汰；
- _swipe_list_to_top 三层 fallback：标定滚动条拖滑块一步回顶 → 自适应定位
  （list_box）拖滑块到列表顶（按列分不出滑块时按亮条特征找滑块条，拖动过之后
  再拖不动也算到顶）→ 文本判据连续两轮无变化（防滑动未生效
  单轮误判到顶）、stop() 途中命中；
- _swipe_list_to_bottom：滑块动过之后连滑两下都不再动就收工，不按比例判到界
  （深处未必真底）；没给标定滑块时拿滑动前后的帧差找滑块，找不到只看文字；
- auto_match toast 否决：命中专属措辞 → 快速失败置标记；未混入角标 Mixin 的
  任务（御魂等）自动跳过不误伤；
- 挑战次数口径：四任务描述锁定「超出上限游戏不允许进入，脚本会自动检测并停止」。
需 ok-script 框架环境运行（缺失时整模块跳过）：

    python -m unittest discover tests
"""
import os
import sys
import unittest

import cv2
import numpy as np

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from tests._support import OK_AVAILABLE, requires_ok as _requires_ok

if OK_AVAILABLE:
    from src.tasks.BaseBattleTask import BaseBattleTask
    from src.tasks.GoldYoukaiTask import GoldYoukaiTask
    from src.tasks.SoulZonesTask import SoulZonesTask
    from src.tasks.ExperienceYoukaiTask import ExperienceYoukaiTask
    from src.tasks.SekijiTask import SekijiTask
    from src.tasks.NianBeastTask import NianBeastTask

    from tests.test_team_entry_q1 import _make_task
    from tests.test_team_hub import FakeFrame, FakePrimitives

    # 式神录预设列表标定（单源：真帧夹具测试与合成帧测试共用，禁止再抄字面量）
    PRESET_SCROLLBAR = BaseBattleTask.SHIKIGAMI_PRESET_SCROLLBAR


def _frame_with_thumb(strip_x0, strip_x1, thumb_y0, thumb_y1):
    """合成帧：暗底面板 + strip 内粘贴六边形滑块模板（thumb_y0-thumb_y1 取中心落点）。
    式神录滑块走模板法（剖面法在该 strip 带必咬卡片金边/静态缘），合成帧也须贴真模板。"""
    frame = np.full((1080, 1920, 3), 18, dtype=np.uint8)
    tpl_path = os.path.join(REPO_ROOT, 'assets', 'templates',
                            'Shikigami_Preset_Thumb_1920x1080_1543_906.png')
    tpl = cv2.imread(tpl_path)
    assert tpl is not None, f'滑块模板缺失：{tpl_path}'
    th, tw = tpl.shape[:2]
    cx = int(round((strip_x0 + strip_x1) / 2 * 1920))
    cy = int(round((thumb_y0 + thumb_y1) / 2 * 1080))
    x0, y0 = cx - tw // 2, cy - th // 2
    frame[y0:y0 + th, x0:x0 + tw] = tpl
    return frame


LIST_BOX = (0.40, 0.20, 0.70, 0.85)      # 行区：右缘 0.70（滑块带 = 0.705~0.855）
THUMB_STRIP = (0.714, 0.734)             # 御魂页面板实测滑块条
ICON_COL = (0.74, 0.79)                  # 行尾图标列（多段亮块，应在检测中被淘汰）


def _panel_frame(thumb_y0, thumb_y1, rows_shift=0.0):
    """合成「列表面板」两帧之一：暗底 + 行区内移动行块（亮度 120）+ 行尾三图标
    （0.03 高亮块 ×3，随 rows_shift 平移）+ 滑块条内亮滑块。行块/图标只画在
    list_box 内，滑块条在右缘带内——复现御魂页 实测布局。"""
    frame = np.full((1080, 1920, 3), 18, dtype=np.uint8)
    rx0, rx1 = int(LIST_BOX[0] * 1920), int(0.68 * 1920)
    for i in range(4):   # 四行行块（高 0.12×1080=130px > 段高上限，且不在带内）
        ry = int((0.22 + i * 0.15 + rows_shift) * 1080)
        frame[ry:ry + int(0.12 * 1080), rx0:rx1] = (120, 120, 120)
    ix0, ix1 = int(ICON_COL[0] * 1920), int(ICON_COL[1] * 1920)
    for i in range(3):   # 三个行尾图标（0.03 高，带间隔 → 窗口内多段，淘汰）
        iy = int((0.26 + i * 0.17 + rows_shift) * 1080)
        frame[iy:iy + int(0.03 * 1080), ix0:ix1] = (200, 200, 200)
    tx0, tx1 = int(THUMB_STRIP[0] * 1920), int(THUMB_STRIP[1] * 1920)
    ty0, ty1 = int(thumb_y0 * 1080), int(thumb_y1 * 1080)
    frame[ty0:ty1, tx0:tx1] = (200, 200, 200)
    return frame


def _adjacent_panel_frame(thumb_y0, thumb_y1, rows_shift=0.0):
    """行区一直画到滑块条左边的面板（当期爬塔、阴界之门这类预设面板的版式），顶上再压一条
    两帧都不动的亮边线：差分时行区和滑块连成一片，按列分不开。"""
    frame = _panel_frame(thumb_y0, thumb_y1, rows_shift)
    for i in range(4):   # 行块补到滑块条左边
        ry = int((0.22 + i * 0.15 + rows_shift) * 1080)
        frame[ry:ry + int(0.12 * 1080), int(0.68 * 1920):int(0.714 * 1920)] = (120, 120, 120)
    frame[int(0.21 * 1080):int(0.218 * 1080), int(0.65 * 1920):int(0.80 * 1920)] = 150
    return frame


@_requires_ok
class ScrollbarThumbRatioTest(unittest.TestCase):
    """滑块比例判定：合成帧复现三面板实测几何。"""

    def _ratio(self, frame, geom):
        t = _make_task(GoldYoukaiTask)
        t.frame = frame
        return t._scrollbar_thumb_ratio(*geom)

    def test_shikigami_three_states(self):
        """式神录预设列表 strip(0.806,0.826) track(0.1824,0.8648)（滑块中心行程）：三态。
        旧 track_y1=0.5843 反推自误标素材，滑块游出旧窗口（真进度 ~60%）即恒读 ~0.98。"""
        geom = PRESET_SCROLLBAR
        top = self._ratio(_frame_with_thumb(geom[0], geom[1], 0.160, 0.194), geom)
        mid = self._ratio(_frame_with_thumb(geom[0], geom[1], 0.497, 0.531), geom)
        bot = self._ratio(_frame_with_thumb(geom[0], geom[1], 0.843, 0.876), geom)
        self.assertIsNotNone(top)
        self.assertLessEqual(top, 0.05)                 # at-top（行程标定顶部态≈0）
        self.assertGreater(mid, 0.05)
        self.assertLess(mid, 0.95)                      # middle
        self.assertGreaterEqual(bot, 0.95)              # at-bottom

    def test_battle_prep_panel_three_states(self):
        """战斗准备面板 strip(0.534,0.560) track(0.387,0.824)（滑块中心行程；顶上静态挂饰在 track 外）。"""
        geom = (0.534, 0.560, 0.387, 0.824)
        top = self._ratio(_frame_with_thumb(geom[0], geom[1], 0.370, 0.402), geom)
        bot = self._ratio(_frame_with_thumb(geom[0], geom[1], 0.807, 0.840), geom)
        self.assertLessEqual(top, 0.05)
        self.assertGreaterEqual(bot, 0.95)

    def test_faint_static_edge_ignored(self):
        """strip 里 5px 静态亮缘（Δ10-12，式神录 y≈0.58 实测）不得当选——旧 floor=8
        时它压线入选，滑块游出误标窗口后恒读 ~0.98 的直接元凶。"""
        frame = np.full((1080, 1920, 3), 27, dtype=np.uint8)
        frame[int(0.580 * 1080):int(0.586 * 1080), int(0.806 * 1920):int(0.826 * 1920)] = 40
        t = _make_task(GoldYoukaiTask)
        t.frame = frame
        self.assertIsNone(t._scrollbar_thumb_ratio(*PRESET_SCROLLBAR))

    def test_no_thumb_returns_none(self):
        """轨道内无亮段 → None（fail-open，调用方退回文本判据）。"""
        geom = PRESET_SCROLLBAR
        self.assertIsNone(self._ratio(np.full((1080, 1920, 3), 18, dtype=np.uint8), geom))

    def test_no_frame_returns_none(self):
        t = _make_task(GoldYoukaiTask)
        t.frame = None
        self.assertIsNone(t._scrollbar_thumb_ratio(*PRESET_SCROLLBAR))


@_requires_ok
class ScrollbarRealFrameTest(unittest.TestCase):
    """真实帧回归（tests/fixtures 窄条裁片，原帧存素材库不入仓库）：
    修正后轨道在真实帧三态上的读数与到界语义——mid 帧真进度 0.83，
    旧轨道曾把它读成 0.98（未到底即报「到界」，实机曾复现）。"""

    FIXTURES = os.path.join(REPO_ROOT, 'tests', 'fixtures')

    def _ratio(self, fixture, geom):
        path = os.path.join(self.FIXTURES, fixture)
        if not os.path.isfile(path):
            self.skipTest(f'缺夹具 {fixture}')
        import cv2
        t = _make_task(GoldYoukaiTask)
        t.frame = cv2.imread(path)
        return t._scrollbar_thumb_ratio(*geom)

    def test_preset_top_mid_bottom(self):
        top = self._ratio('scroll_preset_top.png', PRESET_SCROLLBAR)
        mid = self._ratio('scroll_preset_mid.png', PRESET_SCROLLBAR)
        bot = self._ratio('scroll_preset_bottom.png', PRESET_SCROLLBAR)
        self.assertIsNotNone(top)
        self.assertLessEqual(top, 0.05)
        self.assertIsNotNone(mid)
        self.assertGreaterEqual(mid, 0.75)              # 真帧进度 0.834
        self.assertLessEqual(mid, 0.90)
        self.assertLess(mid, 0.95)                      # 未到底：不得报「到界」
        self.assertIsNotNone(bot)
        self.assertGreaterEqual(bot, 0.95)

    def test_panel_top_mid_bottom(self):
        """御魂页面板轨道（0.725,0.737,0.265,0.618）：阈值收紧不伤已验证轨道。"""
        geom = (0.725, 0.737, 0.265, 0.618)
        top = self._ratio('scroll_panel_top.png', geom)
        mid = self._ratio('scroll_panel_mid.png', geom)
        bot = self._ratio('scroll_panel_bottom.png', geom)
        self.assertIsNotNone(top)
        self.assertLessEqual(top, 0.10)                 # 实机 0.025
        self.assertIsNotNone(mid)
        self.assertGreater(mid, 0.5)                    # 素材 0.615
        self.assertLess(mid, 0.75)
        self.assertIsNotNone(bot)
        self.assertGreaterEqual(bot, 0.95)


@_requires_ok
class PresetScanLoopTest(unittest.TestCase):
    """预设列表扫描循环时序（翻页后读比例定版）：日志「第 N 轮翻页后」反映本轮
    翻完的位置（旧实现翻页前读，日志是上一轮的旧状态，误导排查，实机曾复现）；
    到界在下一轮开头消费，先补滑验证再决定继续或收工。"""

    def _task(self, ratios, pages):
        """pages: 逐页文本（列表，第 0 页为进循环时已在屏内容，先于循环植入 texts）；
        ratios: _scrollbar_thumb_ratio 依序返回的读数（耗尽后 None=不可读）。"""
        class FakeBattle(FakePrimitives, BaseBattleTask):
            frame = None

        task = FakeBattle()
        task.frame = FakeFrame()
        task.config = {"翻页上限": 15}
        task.features = [(0.31, 0.14, 'Home_Shikigami_Presets')]   # 预设页签点击生效
        task.add_text(0.31, 0.14, '预设')            # 页签文本让 wait_click_ocr 命中
        # 点页签后顶部出现「队伍预设」标题（预设页已开的确认锚），模拟页面切换
        task.on_click = lambda kind, key: task.add_text(0.60, 0.13, '队伍预设') if key == '预设' else None
        for cx, cy, name in pages[0]:
            task.add_text(cx, cy, name)
        task.infos = []
        task.log_info = lambda msg, **kw: task.infos.append(msg)
        task._swipe_list_to_top = lambda *a, **k: True   # 回顶 helper 另有专测，此处隔离
        order = []
        seq = iter(ratios)
        task._scrollbar_thumb_ratio = lambda *a, **k: order.append('read') or next(seq, None)
        rest = iter(pages[1:])

        def flip(*a, **k):
            order.append('flip')
            try:
                task.texts = list(next(rest))
            except StopIteration:
                pass
        task._swipe = flip
        return task, order

    def test_ratio_logged_after_each_flip(self):
        """每轮先翻页后读比例（日志=本轮翻完的位置）；0.99 到界在下一轮开头消费：
        先补滑一轮，文本无变化 → 判定到底收工（全程只读两次比例）。"""
        pages = [[(0.55, 0.30, '甲')], [(0.55, 0.30, '乙')], [(0.55, 0.30, '乙')],
                 [(0.55, 0.30, '乙')], [(0.55, 0.30, '乙')]]
        task, order = self._task([0.60, 0.99], pages)
        self.assertFalse(task._preset_tab_apply_souls('不存在'))
        self.assertEqual(order, ['flip', 'read', 'flip', 'read', 'flip', 'flip'])
        self.assertIn('预设列表第 1 轮翻页后（滑块比例 0.60）', task.infos)
        self.assertIn('预设列表第 2 轮翻页后（滑块比例 0.99）', task.infos)
        self.assertTrue(any('判定到底' in m for m in task.infos))

    def test_at_bottom_misreport_continues(self):
        """到界先补滑验证：文本仍变化=读数误报 → 顺势常规翻页并重读比例（不整轮跳过）。"""
        pages = [[(0.55, 0.30, '甲')], [(0.55, 0.30, '乙')], [(0.55, 0.30, '丙')],
                 [(0.55, 0.30, '丁')], [(0.55, 0.30, '戊')]]
        task, order = self._task([0.99], pages)
        self.assertFalse(task._preset_tab_apply_souls('不存在'))
        self.assertIn('上一轮翻页后滑块到界（比例 0.99），补滑验证是否真到底', task.infos)
        self.assertIn('滑块读数误报（补滑后文本仍变化），继续翻页', task.infos)
        # 页0 翻+读0.99；页1 到界补滑（flip）；误报后立即照常翻页+重读（序列耗尽=None）
        self.assertEqual(order[:4], ['flip', 'read', 'flip', 'flip'])
        self.assertIn('预设列表第 2 轮翻页后（滑块比例 不可读）', task.infos)

    def test_at_bottom_confirmed_stops(self):
        """到界且补滑后文本无变化：判定到底收工，不再翻页。"""
        pages = [[(0.55, 0.30, '甲')], [(0.55, 0.30, '乙')], [(0.55, 0.30, '乙')]]
        task, order = self._task([0.99], pages)
        self.assertFalse(task._preset_tab_apply_souls('不存在'))
        self.assertTrue(any('滑块到界且补滑后文本无变化，判定到底' in m for m in task.infos))
        self.assertEqual(order, ['flip', 'read', 'flip'])

    def test_last_swipe_is_searched(self):
        pages = [[(0.55, 0.30, str(number))] for number in range(6)]
        task, _ = self._task([], pages)
        task.config["翻页上限"] = 5
        self.assertTrue(task._preset_tab_apply_souls("5"))


@_requires_ok
class SwipeListToTopTest(unittest.TestCase):
    """回顶 helper：滚动条验收 / 文本判据 stale-2 / stop 途中命中。"""

    def _task(self):
        t = _make_task(GoldYoukaiTask)
        return t

    def test_scrollbar_mode_verified_top(self):
        """初始停在列表中部：第一步拖滑块到顶（0.6 慢拖）→ 复核 ≤0.05 → True。"""
        t = self._task()
        geom = PRESET_SCROLLBAR
        states = iter([(0.497, 0.531), (0.160, 0.194)])
        t.frame = _frame_with_thumb(geom[0], geom[1], *next(states))
        gestures = []

        def drag(x, y, to_x, to_y, *, duration):
            gestures.append((x, y, to_x, to_y, duration))
            try:
                t.frame = _frame_with_thumb(geom[0], geom[1], *next(states))
            except StopIteration:
                pass

        t.swipe = drag
        t.infos = []
        t.log_info = lambda msg, **kw: t.infos.append(msg)
        self.assertTrue(t._swipe_list_to_top(0.59, 0.30, 0.74, scrollbar=geom))
        self.assertEqual(len(gestures), 1)
        # 拖滑块回顶时日志带当前滑块百分比
        self.assertTrue(any('拖动滑块回顶：当前滑块 ' in m and '%' in m for m in t.infos),
                        t.infos)
        x, y, to_x, to_y, duration = gestures[0]
        self.assertAlmostEqual(x / 1920, (geom[0] + geom[1]) / 2, delta=0.002)
        self.assertAlmostEqual(y / 1080, (0.497 + 0.531) / 2, delta=0.002)
        self.assertEqual(x, to_x)
        self.assertLess(to_y / 1080, geom[2])
        self.assertEqual(duration, 0.6)

    def test_drag_fails_falls_back_to_swipes(self):
        """拖 2 次滑块仍不动（拖偏）：退回逐屏滑动，滑到顶后 True。"""
        t = self._task()
        geom = PRESET_SCROLLBAR
        t.frame = _frame_with_thumb(geom[0], geom[1], 0.497, 0.531)   # 拖不动：帧恒中部
        gestures = []

        def on_swipe(*a, **k):
            gestures.append(k.get('duration', a[-1]))
            if len(gestures) > 2 and gestures[-1] == 0.8:
                # 逐屏滑动第三次生效：滑块到顶
                t.frame = _frame_with_thumb(geom[0], geom[1], 0.160, 0.194)

        t._swipe = on_swipe
        t.swipe = on_swipe
        self.assertTrue(t._swipe_list_to_top(0.59, 0.30, 0.74, scrollbar=geom))
        self.assertEqual(gestures[:2], [0.6, 0.6])   # 先拖 2 次
        self.assertIn(0.8, gestures[2:])             # 之后退回逐屏滑动

    def test_text_mode_requires_two_stale_rounds(self):
        """文本判据：单轮无变化不算到顶（滑动未生效），连续两轮无变化才返回 True。"""
        t = self._task()
        pages = iter([('a',), ('a',), ('a',)])   # 三轮取文本：滑1→a、滑2→a（连续两轮无变化）
        t.page_texts = lambda: next(pages)
        swipes = []
        t._swipe = lambda *a, **k: swipes.append(1)
        self.assertTrue(t._swipe_list_to_top(0.59, 0.30, 0.74, page_texts=t.page_texts,
                                             max_rounds=4))
        self.assertEqual(len(swipes), 2)         # 第二轮就判到顶（stale-2），不滑满预算

    def test_text_mode_single_stale_continues(self):
        """第一轮文本无变化但第二轮又变化（滑动迟滞生效）：不算到顶，继续滑。"""
        t = self._task()
        pages = iter([('a',), ('a',), ('b',), ('b',), ('b',)])
        t.page_texts = lambda: next(pages)
        swipes = []
        t._swipe = lambda *a, **k: swipes.append(1)
        self.assertTrue(t._swipe_list_to_top(0.59, 0.30, 0.74, page_texts=t.page_texts,
                                             max_rounds=6))
        self.assertGreaterEqual(len(swipes), 3)  # 迟滞页被继续滑过，没有提前误判

    def test_stop_short_circuits(self):
        """stop() 命中（如途中扫到目标）→ 立即返回 True。"""
        t = self._task()
        swipes = []
        t._swipe = lambda *a, **k: swipes.append(1)
        hits = iter([False, True])
        self.assertTrue(t._swipe_list_to_top(0.59, 0.30, 0.74,
                                             stop=lambda: next(hits), max_rounds=5))
        self.assertEqual(len(swipes), 2)


@_requires_ok
class ScanRoundsConfigTest(unittest.TestCase):
    """全局「翻页上限」配置（默认 15）：_scan_rounds 读取与钳位、
    helper 默认预算跟随配置（文本恒变化时不触 stale，翻满配置轮数）。"""

    def test_scan_rounds_read_and_clamp(self):
        t = _make_task(GoldYoukaiTask)
        self.assertEqual(t._scan_rounds(), 15)      # default_config 注入默认 15
        t.config["翻页上限"] = 7
        self.assertEqual(t._scan_rounds(), 7)
        t.config["翻页上限"] = 99
        self.assertEqual(t._scan_rounds(), 30)      # 钳上限
        t.config["翻页上限"] = 0
        self.assertEqual(t._scan_rounds(), 5)       # 钳下限
        t.config["翻页上限"] = "abc"
        self.assertEqual(t._scan_rounds(), 15)      # 非法回落

    def test_helper_default_follows_config(self):
        """未传 max_rounds 时预算读全局配置：文本每轮都变化（不触 stale）→
        翻满配置轮数后 False。"""
        t = _make_task(GoldYoukaiTask)
        t.config["翻页上限"] = 7
        swipes = []
        t._swipe = lambda *a, **k: swipes.append(1)
        counter = iter(range(20))

        def pages():
            return ('p%d', next(counter))   # 每轮都变化

        self.assertFalse(t._swipe_list_to_top(0.59, 0.30, 0.74, page_texts=pages))
        self.assertEqual(len(swipes), 7)            # 翻满全局配置的 7 轮


@_requires_ok
class AutoScrollbarDetectTest(unittest.TestCase):
    """自适应滑块定位（「其余列表通用滑块方式，不每页要截图」）：
    两帧差分在列表右缘带内找「双帧唯一紧凑亮段」的细条，行尾图标列/行块淘汰。"""

    def _detect(self, prev, cur, list_box=LIST_BOX):
        t = _make_task(GoldYoukaiTask)
        t.frame = cur
        return t._detect_scrollbar_thumb(list_box, prev)

    def test_soul_zone_geometry_finds_thumb(self):
        """御魂页实测布局（滑块 0.714-0.734，行尾图标列 0.74-0.79 干扰）：
        滑块中位 → 顶部，定位返回滑块条与滑动后滑块中心。"""
        prev = _panel_frame(0.30, 0.33, rows_shift=0.0)
        cur = _panel_frame(0.22, 0.25, rows_shift=0.04)
        hit = self._detect(prev, cur)
        self.assertIsNotNone(hit)
        sx0, sx1, cy = hit
        # 带左扩（跨骑）后窗口量化漂移 ~0.014：容差 0.02 仍覆盖真实窄滑块
        self.assertAlmostEqual((sx0 + sx1) / 2, sum(THUMB_STRIP) / 2, delta=0.02)
        self.assertAlmostEqual(cy, 0.235, delta=0.02)

    def test_row_icons_not_mistaken_for_thumb(self):
        """行尾图标列（三段亮块）双帧都多段 → 不得当选；选中的必须是滑块条。"""
        prev = _panel_frame(0.30, 0.33)
        cur = _panel_frame(0.44, 0.47, rows_shift=0.02)
        hit = self._detect(prev, cur)
        self.assertIsNotNone(hit)
        self.assertLess(hit[1], ICON_COL[0])   # strip 右缘在图标列左缘之前

    def test_no_thumb_band_returns_none(self):
        """带内只有移动行块（无滑块条）→ None（fail-open，调用方退回文本判据）。"""
        prev = np.full((1080, 1920, 3), 18, dtype=np.uint8)
        cur = np.full((1080, 1920, 3), 18, dtype=np.uint8)
        cur[int(0.3 * 1080):int(0.5 * 1080), int(0.72 * 1920):int(0.80 * 1920)] = 120
        self.assertIsNone(self._detect(prev, cur))

    def test_bad_frame_returns_none(self):
        """帧缺失/形状不一致 → None。"""
        cur = _panel_frame(0.22, 0.25)
        self.assertIsNone(self._detect(None, cur))
        t = _make_task(GoldYoukaiTask)
        t.frame = cur
        self.assertIsNone(t._detect_scrollbar_thumb(LIST_BOX, cur[:-1]))


@_requires_ok
class SwipeListToTopAutoModeTest(unittest.TestCase):
    """回顶三层 fallback：自适应定位拖滑块一步回顶；定位失败退文本 stale-2。"""

    def test_auto_drag_to_top_verified(self):
        """无标定几何：探测滑（0.8 慢速步进）→ 差分定位滑块 → 拖动（0.6）→ 滑块贴列表顶
        （中心 ≤ 列表顶+0.06）→ True。全程两手势，无逐屏滑动。"""
        t = _make_task(GoldYoukaiTask)
        states = iter([(0.30, 0.33, 0.0), (0.50, 0.53, 0.04), (0.22, 0.25, 0.0)])
        t.frame = _panel_frame(*next(states))
        gestures = []

        def on_swipe(*a, **k):
            gestures.append(k.get('duration', a[-1]))
            try:
                thumb = next(states)
                t.frame = _panel_frame(thumb[0], thumb[1], thumb[2])
            except StopIteration:
                pass

        t._swipe = on_swipe
        t.swipe = on_swipe
        self.assertTrue(t._swipe_list_to_top(0.55, 0.30, 0.74, list_box=LIST_BOX))
        self.assertEqual(gestures, [0.8, 0.6])   # 探测滑 1 次 + 拖滑块 1 次即到顶

    def test_auto_detect_fail_falls_back_to_text(self):
        """带内无滑块可定位 → 退回文本判据：auto 探测滑 1 次 + 循环 2 轮 stale-2。"""
        t = _make_task(GoldYoukaiTask)
        flat = np.full((1080, 1920, 3), 18, dtype=np.uint8)
        t.frame = flat
        t.page_texts = lambda: ('a',)
        swipes = []
        t._swipe = lambda *a, **k: swipes.append(1)
        self.assertTrue(t._swipe_list_to_top(0.55, 0.30, 0.74, list_box=LIST_BOX,
                                             page_texts=t.page_texts, max_rounds=4))
        self.assertEqual(len(swipes), 3)   # 1 探测滑 + 2 轮文本兜底

    def test_drag_missed_thumb_falls_back_after_two_drags(self):
        """定位到滑块但拖不动（拖后帧不变）：拖 2 次（0.6）后退回文本 stale-2
        （循环 2 轮各 1 次滑动）。"""
        t = _make_task(GoldYoukaiTask)
        t.frame = _panel_frame(0.30, 0.33)   # 初始滑块中上
        t.page_texts = lambda: ('a',)
        gestures = []

        def on_swipe(*a, **k):
            gestures.append(k.get('duration', a[-1]))
            if len(gestures) == 1:
                # 探测滑生效：滑块滑到中低位（两帧差分有位移）；之后拖不动（帧不再变）
                t.frame = _panel_frame(0.50, 0.53, rows_shift=0.04)

        t._swipe = on_swipe
        t.swipe = on_swipe
        self.assertTrue(t._swipe_list_to_top(0.55, 0.30, 0.74, list_box=LIST_BOX,
                                             page_texts=t.page_texts, max_rounds=4))
        self.assertEqual(gestures, [0.8, 0.6, 0.6, 0.8, 0.8])   # 探测 + 2 拖 + 2 兜底

    def test_static_decoration_not_detected(self):
        """静态装饰亮段（两帧零位移）不得当选——页面B/C/地域鬼王右缘带伪命中教训。"""
        t = _make_task(GoldYoukaiTask)
        f = _panel_frame(0.30, 0.33)          # 前后同帧：滑块也没动
        t.frame = f
        self.assertIsNone(t._detect_scrollbar_thumb(LIST_BOX, f))

    def test_riding_band_finds_hex_thumb(self):
        """跨骑带：六边形滑块紧贴/跨骑行区右缘（地域鬼王页 0.883-0.897 vs 右缘
        0.90，实测）——带左扩 0.05 后命中；行区文字列（全高超限段）淘汰。"""
        t = _make_task(GoldYoukaiTask)
        box = (0.55, 0.22, 0.90, 0.84)        # 地域鬼王行区右缘 0.90

        def riding_frame(ty0, ty1):
            f = np.full((1080, 1920, 3), 30, dtype=np.uint8)
            f[int(0.24 * 1080):int(0.80 * 1080), int(0.55 * 1920):int(0.88 * 1920)] = 70
            f[int(ty0 * 1080):int(ty1 * 1080), int(0.883 * 1920):int(0.897 * 1920)] = 200
            return f

        t.frame = riding_frame(0.30, 0.33)
        hit = t._detect_scrollbar_thumb(box, riding_frame(0.50, 0.53))
        self.assertIsNotNone(hit)
        self.assertAlmostEqual((hit[0] + hit[1]) / 2, 0.890, delta=0.015)

    def test_edge_screen_narrow_window_finds_thumb(self):
        """贴屏窄窗：分组列滑块 0.982-0.995（list_box 右缘 0.98 贴屏）——0.01 窗
        让窄滑块占满窗口（p75 落到亮列），带内收 (右缘-0.05, 右缘+0.02)。"""
        t = _make_task(GoldYoukaiTask)
        box = (0.85, 0.10, 0.98, 0.90)

        def group_col_frame(ty0, ty1):
            # 分组列场景：滑块窄条 0.982-0.995 + 槽底微亮，行区文字在 0.86-0.93
            f = np.full((1080, 1920, 3), 30, dtype=np.uint8)
            f[int(0.15 * 1080):int(0.85 * 1080), int(0.86 * 1920):int(0.93 * 1920)] = 60
            f[int(ty0 * 1080):int(ty1 * 1080), int(0.982 * 1920):int(0.995 * 1920)] = 200
            return f

        t.frame = group_col_frame(0.55, 0.58)
        hit = t._detect_scrollbar_thumb(box, group_col_frame(0.30, 0.33))
        self.assertIsNotNone(hit)
        self.assertGreater((hit[0] + hit[1]) / 2, 0.975)

    def test_box_object_normalized_not_crash(self):
        """误传 ok Box 对象（绝对像素、无下标）→ 防御归一化为 tuple，不崩任务
        （：self.B() 返回值传入 list_box 曾 TypeError）。"""
        t = _make_task(GoldYoukaiTask)

        class FakeBox(object):
            x = int(0.43 * 1920)
            y = int(0.16 * 1080)
            width = int(0.26 * 1920)
            height = int(0.74 * 1080)

        prev = _panel_frame(0.30, 0.33)
        t.frame = _panel_frame(0.50, 0.53, rows_shift=0.04)
        hit = t._detect_scrollbar_thumb(FakeBox(), prev)   # 不抛 TypeError
        self.assertIsNotNone(hit)
        self.assertAlmostEqual((hit[0] + hit[1]) / 2, sum(THUMB_STRIP) / 2, delta=0.02)

    def test_explicit_scrollbar_suppresses_auto(self):
        """scrollbar+list_box 双参且标定可读 → 自适应层不跑（无 0.4 探测滑）。"""
        t = _make_task(GoldYoukaiTask)
        geom = PRESET_SCROLLBAR
        t.frame = _frame_with_thumb(geom[0], geom[1], 0.497, 0.531)
        gestures = []

        def on_swipe(*a, **k):
            gestures.append(k.get('duration', a[-1]))
            t.frame = _frame_with_thumb(geom[0], geom[1], 0.160, 0.194)   # 拖后到顶

        t._swipe = on_swipe
        t.swipe = on_swipe
        self.assertTrue(t._swipe_list_to_top(0.59, 0.30, 0.74, scrollbar=geom,
                                             list_box=(0.43, 0.16, 0.69, 0.90)))
        self.assertEqual(gestures, [0.6])   # 只拖标定滑块，无自适应探测滑


@_requires_ok
class FindTemplateTest(unittest.TestCase):
    """共享的原始模板匹配：在一块按 1920x1080 归一化的屏幕区域里找不经过标注的模板图，
    帧不是这个尺寸时先缩放；取几张模板里最像的一处。"""

    PATCH = (200, 120, 40)                  # 模板中间的花纹

    def _template(self, patch=PATCH):
        template = np.full((56, 56, 3), 18, dtype=np.uint8)
        template[10:46, 10:46] = patch
        return template

    def _task(self, frame, templates):
        t = _make_task(GoldYoukaiTask)
        t.frame = frame
        t._load_template = lambda name: templates.get(name)
        return t

    def test_finds_the_paste_spot_on_a_scaled_frame(self):
        template = self._template()
        big = np.full((1080, 1920, 3), 18, dtype=np.uint8)
        big[500:556, 900:956] = template
        small = cv2.resize(big, (1280, 720), interpolation=cv2.INTER_AREA)
        score, center = self._task(small, {'icon': template})._find_template(('icon',), (0.4, 0.4, 0.6, 0.6))
        self.assertGreater(score, 0.9)
        self.assertAlmostEqual(center[0], 928 / 1920, delta=0.005)
        self.assertAlmostEqual(center[1], 528 / 1080, delta=0.005)

    def test_the_best_of_several_templates_wins(self):
        template = self._template()
        frame = np.full((1080, 1920, 3), 18, dtype=np.uint8)
        frame[500:556, 900:956] = template
        t = self._task(frame, {'other': self._template((40, 120, 200)), 'icon': template})
        score, center = t._find_template(('other', 'icon'), (0.4, 0.4, 0.6, 0.6))
        self.assertGreater(score, 0.9)
        self.assertAlmostEqual(center[0], 928 / 1920, delta=0.001)

    def test_nothing_to_match_with_scores_zero(self):
        """没有可用的模板、没有帧、区域放不下模板：得分 0、没有位置。"""
        template = self._template()
        frame = np.full((1080, 1920, 3), 18, dtype=np.uint8)
        box = (0.4, 0.4, 0.6, 0.6)
        self.assertEqual(self._task(frame, {})._find_template(('missing',), box), (0.0, None))
        self.assertEqual(self._task(None, {'icon': template})._find_template(('icon',), box), (0.0, None))
        self.assertEqual(self._task(frame, {'icon': template})._find_template(('icon',), (0.4, 0.4, 0.41, 0.42)),
                         (0.0, None))

    def _adjacent_task(self, after_drag):
        """行区画到滑块旁边的面板：探测滑把列表往顶上挪一屏，之后每拖一下换到 after_drag
        里的下一帧（耗尽后不动）。按列分不出滑块（_detect_scrollbar_thumb 在实帧上就是 None）。"""
        t = _make_task(GoldYoukaiTask)
        t.frame = _adjacent_panel_frame(0.50, 0.53)
        gestures = []
        states = iter(after_drag)

        def on_swipe(*a, **k):
            gestures.append(k.get('duration', a[-1]))
            if gestures[-1] == 0.8:
                t.frame = _adjacent_panel_frame(0.36, 0.39, rows_shift=0.04)
            else:
                thumb = next(states, None)
                if thumb is not None:
                    t.frame = _adjacent_panel_frame(*thumb)
        t._swipe = on_swipe
        t.swipe = on_swipe
        t._detect_scrollbar_thumb = lambda *a, **k: None
        return t, gestures

    def test_adjacent_rows_thumb_followed_and_dragged_to_top(self):
        """按列分不出滑块的版式：探测滑之后按亮条特征找到滑块条，拖一下读数到顶 → True。
        全程探测滑 + 1 拖，不进逐屏滑动。"""
        t, gestures = self._adjacent_task([(0.22, 0.25, 0.0)])
        self.assertTrue(t._swipe_list_to_top(0.55, 0.30, 0.74, list_box=LIST_BOX))
        self.assertEqual(gestures, [0.8, 0.6])

    def test_adjacent_rows_thumb_dragged_until_it_stops(self):
        """滑块顶上的位置离行区顶还有一截、读数到不了「到顶」阈值：拖动过之后再拖一下
        不再动也算到顶（探测滑 + 2 拖）。"""
        t, gestures = self._adjacent_task([(0.26, 0.29, 0.0)])
        self.assertTrue(t._swipe_list_to_top(0.55, 0.30, 0.74, list_box=LIST_BOX))
        self.assertEqual(gestures, [0.8, 0.6, 0.6])

    def test_adjacent_rows_thumb_never_dragged_falls_back_to_text(self):
        """找到滑块条但拖不动（没拖动过就不算到顶）：退回文字判据，两轮不变后收工。"""
        t, gestures = self._adjacent_task([])
        t.page_texts = lambda: ('a',)
        self.assertTrue(t._swipe_list_to_top(0.55, 0.30, 0.74, list_box=LIST_BOX,
                                             page_texts=t.page_texts))
        self.assertEqual(gestures, [0.8, 0.6, 0.6, 0.8, 0.8])


@_requires_ok
class SwipeListToBottomTest(unittest.TestCase):
    """到底 helper：滑块动过之后连滑两下都不再动就收工（到底后的回弹让 OCR 文字每轮略有
    出入，光看文字会白滑满预算）；没给标定滑块时拿滑动前后的帧差自己找滑块；
    找不到、滑块从没动过或读数封顶时只看文字。"""

    TRACK = (THUMB_STRIP[0], THUMB_STRIP[1], 0.22, 0.80)   # 合成面板里滑块的行程

    def _task(self, states, texts):
        """states: 进面板时和每滑一下之后的 (滑块上缘, 下缘, 行块偏移)，耗尽后停在最后一帧；
        texts: 每轮读到的文字，耗尽后停在最后一条。"""
        t = _make_task(GoldYoukaiTask)
        t.frame = _panel_frame(*states[0])
        rest = iter(states[1:])
        moves = []

        def on_swipe(*a, **k):
            moves.append(1)
            t.frame = _panel_frame(*next(rest, states[-1]))
        t._swipe = on_swipe
        t.infos = []
        t.log_info = lambda msg, **kw: t.infos.append(msg)
        reads = iter(texts)
        return t, moves, lambda: next(reads, texts[-1])

    def test_scrollbar_that_stopped_ends_the_scan(self):
        """标定滑块：滑到一半→到底→再滑两下都不动，第三下后收工；文字每轮都在变
        （回弹抖动），文字判据一次都没触发。"""
        t, moves, pages = self._task(
            [(0.50, 0.53, 0.0), (0.77, 0.80, 0.2), (0.77, 0.80, 0.2), (0.77, 0.80, 0.2)],
            [('a',), ('b',), ('a',), ('b',), ('a',)])
        self.assertTrue(t._swipe_list_to_bottom(0.55, 0.26, 0.77, pages, lambda: False,
                                                scrollbar=self.TRACK))
        self.assertEqual(len(moves), 3)
        self.assertEqual(len(t.infos), 3)
        self.assertTrue(all('滑块' in m for m in t.infos), t.infos)

    def test_thumb_that_never_moved_leaves_it_to_the_texts(self):
        """滑块一下都没动过（滑动不生效）：不算到底，照旧看文字——文字一直在变就滑满
        预算，连续两轮不变才收工。"""
        t, moves, pages = self._task([(0.50, 0.53, 0.0)], [('a',), ('b',), ('a',), ('b',)])
        self.assertFalse(t._swipe_list_to_bottom(0.55, 0.26, 0.77, pages, lambda: False,
                                                 max_rounds=4, scrollbar=self.TRACK))
        self.assertEqual(len(moves), 4)
        t, moves, pages = self._task([(0.50, 0.53, 0.0)], [('a',), ('a',)])
        self.assertTrue(t._swipe_list_to_bottom(0.55, 0.26, 0.77, pages, lambda: False,
                                                max_rounds=4, scrollbar=self.TRACK))
        self.assertEqual(len(moves), 2)

    def test_reading_capped_at_the_end_is_not_a_stop(self):
        """读数封顶在 1.0（轨道量短了）：分不清真底，不拿它判停，滑满预算后 False。"""
        t = _make_task(GoldYoukaiTask)
        readings = iter([0.5, 1.0])
        t._scrollbar_thumb_ratio = lambda *a, **k: next(readings, 1.0)
        moves = []
        t._swipe = lambda *a, **k: moves.append(1)
        counter = iter(range(10))
        self.assertFalse(t._swipe_list_to_bottom(
            0.55, 0.26, 0.77, lambda: ('p', next(counter)), lambda: False,
            max_rounds=4, scrollbar=(0.714, 0.734, 0.22, 0.80, 'tpl')))
        self.assertEqual(len(moves), 4)

    def test_without_a_calibration_the_thumb_is_followed_by_frame_difference(self):
        """没给标定滑块：第一下滑动前后做帧差找到滑块条，之后按它的位置判停——
        滑到到底再滑两下不动，第三下后收工。"""
        t, moves, pages = self._task(
            [(0.50, 0.53, 0.0), (0.77, 0.80, 0.2), (0.77, 0.80, 0.2), (0.77, 0.80, 0.2)],
            [('a',), ('b',), ('a',), ('b',), ('a',)])
        self.assertTrue(t._swipe_list_to_bottom(0.55, 0.26, 0.77, pages, lambda: False,
                                                list_box=LIST_BOX))
        self.assertEqual(len(moves), 3)
        self.assertTrue(all('滑块' in m for m in t.infos), t.infos)

    def test_rows_drawn_up_to_the_thumb_still_yield_the_thumb(self):
        """行区一直画到滑块旁边、顶上还有一条两帧都亮的边线：差分连成一片，
        按亮条特征仍分得出滑块，轨道从边线下面起算。"""
        t = _make_task(GoldYoukaiTask)
        before = _adjacent_panel_frame(0.30, 0.33, 0.0)
        t.frame = _adjacent_panel_frame(0.50, 0.53, 0.04)
        strip = t._follow_thumb(LIST_BOX, before)
        self.assertIsNotNone(strip)
        self.assertAlmostEqual((strip[0] + strip[1]) / 2, sum(THUMB_STRIP) / 2, delta=0.02)
        self.assertTrue(LIST_BOX[1] < strip[2] <= 0.22, strip)
        self.assertEqual(strip[3], LIST_BOX[3])
        self.assertIsNotNone(t._scrollbar_thumb_ratio(*strip))
        self.assertIsNotNone(t._scrollbar_thumb_ratio(*strip, frame=before))

    def test_no_thumb_to_follow_falls_back_to_the_texts(self):
        """带内没有可定位的滑块：只看文字，两轮不变后收工。"""
        t = _make_task(GoldYoukaiTask)
        t.frame = np.full((1080, 1920, 3), 18, dtype=np.uint8)
        moves = []
        t._swipe = lambda *a, **k: moves.append(1)
        self.assertTrue(t._swipe_list_to_bottom(0.55, 0.26, 0.77, lambda: ('a',), lambda: False,
                                                max_rounds=5, list_box=LIST_BOX))
        self.assertEqual(len(moves), 2)

    def test_find_in_list_hands_the_row_box_to_the_bottom_phase(self):
        """_find_in_scrolling_list 没给滑块时，到底阶段也带着行区（去帧差找滑块）。"""
        t = _make_task(GoldYoukaiTask)
        seen = {}
        t._swipe_list_to_top = lambda *a, **k: True
        t._swipe_list_to_bottom = lambda *a, **k: seen.update(k)
        self.assertIsNone(t._find_in_scrolling_list('不在列表里', LIST_BOX))
        self.assertEqual(seen.get('list_box'), LIST_BOX)
        self.assertIsNone(seen.get('scrollbar'))


@_requires_ok
class AttemptsToastVetoTest(unittest.TestCase):
    """「今日已打完」toast 兜底（实测）：auto_match 快速失败 + 御魂任务不误伤。"""

    def _gold_with_toast(self):
        t = _make_task(GoldYoukaiTask, UserStatus='自动匹配')
        t.open_hub = lambda: True
        t.select_target = lambda item, sub=None: True
        t.add_text(0.617, 0.869, '自动匹配')                       # 匹配按钮在位
        t.add_text(0.501, 0.331, '你还需要9小时12分钟才可以再次进入')  # 实测
        return t

    def test_toast_veto_fast_fails_match(self):
        t = self._gold_with_toast()
        self.assertFalse(t.auto_match('金币妖怪', None, wait=30))
        self.assertTrue(t._attempts_exhausted)                     # 循环消费后按完成收工
        self.assertIn(('ocr', '自动匹配'), t.clicks)               # 已点过匹配才被 toast 拦下

    def test_no_toast_proceeds_to_banner_wait_fail(self):
        """无 toast（次数可用页面异常）→ 走既有横幅超时路径，不误否决。"""
        t = _make_task(GoldYoukaiTask, UserStatus='自动匹配')
        t.BANNER_APPEAR_WAIT = 0.4   # 桩环境缩短横幅出现窗口（真实 time.time 忙等有界）
        t.ready_drum_button = lambda: None
        t.open_hub = lambda: True
        t.select_target = lambda item, sub=None: True
        t.add_text(0.617, 0.869, '自动匹配')
        self.assertFalse(t.auto_match('金币妖怪', None, wait=0.3))
        self.assertFalse(getattr(t, '_attempts_exhausted', False))

    def test_soul_zones_without_mixin_unaffected(self):
        """御魂等未混入 YoukaiCardMixin 的任务：toast 检查自动跳过（getattr 守卫）。"""
        stub = type('StubExecutor', (), {'scene': None})()
        t = SoulZonesTask(stub, None)
        t.config = dict(t.default_config)
        self.assertIsNone(getattr(t, '_attempts_toast_veto', None))


@_requires_ok
class AttemptsWordingLockTest(unittest.TestCase):
    """设置说明应区分任务目标和游戏剩余挑战次数。"""

    def test_daily_cap_wording(self):
        for cls in (GoldYoukaiTask, ExperienceYoukaiTask, SekijiTask, NianBeastTask):
            t = _make_task(cls) if cls not in (SekijiTask, NianBeastTask) else None
            if t is None:
                stub = type('StubExecutor', (), {'scene': None})()
                t = cls(stub, None)
            desc = t.config_description['AttackNumber']
            for term in ('不限场数', '恢复', '次数用完时停止'):
                self.assertIn(term, desc, cls.__name__)


if __name__ == '__main__':
    unittest.main()
