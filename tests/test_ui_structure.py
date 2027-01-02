"""界面模块导入、流程页和辅助逻辑的回归测试。"""
import os
import sys
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from tests._support import requires_ok as _requires_ok


@_requires_ok
class DiagnosisOcrTest(unittest.TestCase):
    def test_diagnosis_recognizes_its_own_frame_without_game_actions(self):
        from concurrent.futures import Future
        from ok import BaseTask
        from src.ui.diagnosis_patch import _run_ocr_direct

        game_task = Mock()
        frame = object()
        capture = Mock()
        dm = SimpleNamespace(capture_method=capture)
        executor = SimpleNamespace(
            paused=False,
            exclusive_owner=None,
            get_all_tasks=lambda: [game_task],
            device_manager=dm,
        )
        app = SimpleNamespace(executor=executor, device_manager=dm)
        for image in (frame, None):
            with self.subTest(available=image is not None):
                capture.get_frame.return_value = image
                done = Future()
                page = Mock()
                page.executor = executor
                page.og = app
                page.ocr_done.emit.side_effect = lambda job, _: done.set_result(job.future.result())
                with patch.object(BaseTask, 'ocr', return_value=['标题']) as ocr:
                    _run_ocr_direct(page)
                    result = done.result(timeout=5)
                if image is None:
                    self.assertIn("无法获取当前窗口截图", result.error)
                    ocr.assert_not_called()
                else:
                    self.assertEqual(result.raw, ['标题'])
                    ocr.assert_called_once_with(game_task, frame=frame, log=True, screenshot=True)
                game_task.ocr.assert_not_called()


@_requires_ok
class ScheduleWidgetTest(unittest.TestCase):
    def test_profile_names_survive_placeholder_labels(self):
        from qfluentwidgets import ComboBox
        from src.ui.common import populate_profile_combo

        _flow_layout()
        combo = ComboBox()
        self.addCleanup(combo.close)
        names = ["不使用档案（当前配置）", "日常（已删除）", "日常（上午）"]
        with patch('src.ui.common.list_profile_names', return_value=names):
            for carry in [*names, '旧档案', '']:
                with self.subTest(carry=carry):
                    populate_profile_combo(combo, '任务', carry)
                    self.assertEqual(combo.currentData(), carry)
                    if carry in names:
                        self.assertGreater(combo.currentIndex(), 0)
                        self.assertEqual(combo.currentText(), carry)

    def test_weekday_headers_and_minutely_counts(self):
        from qfluentwidgets import CaptionLabel
        from src.ui.schedule_timeline import TimelineViewMixin

        _flow_layout()
        monday = datetime(2026, 12, 7).date()
        rows = [dict(id='work', task='检查', enabled=True, cron='* * * * 1')]
        view = TimelineViewMixin()
        week = view._build_week_columns(rows, monday)
        self.addCleanup(week.close)
        labels = [label.text() for label in week.findChildren(CaptionLabel)]
        for i, day in enumerate("一二三四五六日"):
            self.assertIn(f"周{day} 12.{7 + i}", labels)
        self.assertTrue(any('×1440' in text for text in labels))
        self.assertNotIn("本周没有排中的计划", labels)

        canvas = view._build_day_axis(rows, monday)
        self.addCleanup(canvas.close)
        self.assertTrue(any("当天 1440 次" in label.text() for label in canvas.findChildren(CaptionLabel)))


@_requires_ok
class UiImportSmokeTest(unittest.TestCase):
    """src/ui 下每个模块都必须可导入（offscreen 平台，不弹窗口）。"""

    def test_all_ui_modules_import(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        import importlib
        ui_dir = os.path.join(REPO_ROOT, "src", "ui")
        names = [f[:-3] for f in os.listdir(ui_dir) if f.endswith(".py") and f != "__init__.py"]
        self.assertTrue(names)
        for name in sorted(names):
            with self.subTest(module=f"src.ui.{name}"):
                importlib.import_module(f"src.ui.{name}")


@_requires_ok
class FlowTabTest(unittest.TestCase):
    def test_flow_page_is_built_on_first_open(self):
        from ok.ui.qt.tasks.tasks_page import TaskDetail
        from src.ui.flow_patch import install_flow_patch

        class TaskWithGuide(SimpleNamespace):
            README = "## 说明"

        _flow_layout()
        task = TaskWithGuide(name="测试", config={}, default_config={}, config_description={},
                             config_type={}, enabled=False, info={})
        with patch.object(TaskDetail, "_flow_patched", False, create=True), \
                patch.object(TaskDetail, "show_task", TaskDetail.show_task), \
                patch.object(TaskDetail, "_show_tab", TaskDetail._show_tab):
            install_flow_patch()
            detail = TaskDetail()
            self.addCleanup(detail.close)
            detail.show_task(task, is_trigger=True)
            self.assertFalse(detail.tabs.item("flow").isHidden())
            self.assertEqual(detail.pages.count(), 2)

            detail.tabs.set_current("flow")
            guide = detail.pages.currentWidget()
            self.assertIs(guide, detail.flow_page)
            self.assertEqual(detail.pages.count(), 3)
            detail.tabs.set_current("settings")
            detail.tabs.set_current("flow")
            self.assertIs(detail.pages.currentWidget(), guide)

            detail.show_task(SimpleNamespace(**vars(task)), is_trigger=True)
            self.assertTrue(detail.tabs.item("flow").isHidden())
            self.assertEqual(detail.pages.count(), 2)
            self.assertEqual(detail.tabs.current_key(), "settings")

class FlowDslNormalizeTest(unittest.TestCase):
    """流程 DSL 归一化：合法图通过；空文本/空分支标签/未知节点当场抛错（写错立刻可见）。"""

    def test_valid_chart_passes(self):
        from src.ui.flow_dsl import normalize
        nodes = normalize([("start", "开始"),
                           ("dec", "打完?", [("是", [("end", "结束")]), ("否", [])])])
        self.assertEqual(nodes[0]['kind'], 'start')
        self.assertEqual([b['label'] for b in nodes[1]['branches']], ['是', '否'])

    def test_blank_text_and_labels_are_rejected(self):
        from src.ui.flow_dsl import normalize
        for bad in ([("step", "  ")], [("note", "")], [("loop", " ", [])],
                    [("dec", "  ", [("是", [])])], [("dec", "?", [("", [])])],
                    [("nope", "x")]):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    normalize(bad)


class _FakeSpin:
    def __init__(self, v):
        self._v = v

    def value(self):
        return self._v


class _FakeQTime:
    def __init__(self, h, m):
        self._h, self._m = h, m

    def hour(self):
        return self._h

    def minute(self):
        return self._m


class _FakeTimeEdit:
    def __init__(self, h, m):
        self._t = _FakeQTime(h, m)

    def time(self):
        return self._t


class _FakeCb:
    def __init__(self, on):
        self._on = on

    def isChecked(self):
        return self._on


class _FakeFM:
    """等宽假字体度量：每字符宽 1（CJK 也按 1），换行行为只取决于字符数。"""

    def horizontalAdvance(self, s):
        return len(str(s))


@_requires_ok
class ScheduleFormatTest(unittest.TestCase):
    """cron 可视化模式生成与反推步长、人性化时间文案。"""

    def test_cron_from_mode(self):
        from src.ui.schedule_format import _cron_from_mode

        w = {"step_min": _FakeSpin(30), "step_hour": _FakeSpin(3),
             "hour_minute": _FakeSpin(15), "daily_time": _FakeTimeEdit(8, 5),
             "dom": _FakeSpin(7), "weekdays": [_FakeCb(True), _FakeCb(False),
                                               _FakeCb(True), _FakeCb(False),
                                               _FakeCb(False), _FakeCb(False),
                                               _FakeCb(False)]}
        self.assertEqual(_cron_from_mode("每 N 分钟", w), "*/30 * * * *")
        self.assertEqual(_cron_from_mode("每 N 小时", w), "15 */3 * * *")
        self.assertEqual(_cron_from_mode("每天", w), "5 8 * * *")
        self.assertEqual(_cron_from_mode("每周", w), "5 8 * * 1,3")
        self.assertEqual(_cron_from_mode("每月", w), "5 8 7 * *")
        self.assertIsNone(_cron_from_mode("自定义", w))

    def test_single_step(self):
        from src.ui.schedule_format import _single_step

        self.assertEqual(_single_step([0, 30]), 30)
        self.assertEqual(_single_step([0, 15, 30]), 15)
        self.assertEqual(_single_step([0, 30, 45]), 0)   # 步长不一致
        self.assertEqual(_single_step([30, 0]), 0)       # 递减
        self.assertEqual(_single_step([5]), 0)           # 单元素
        self.assertEqual(_single_step([]), 0)

    def test_when_words(self):
        from src.ui.schedule_format import _when_words

        now = datetime(2026, 12, 4, 10, 0)
        self.assertEqual(_when_words(datetime(2026, 12, 4, 12, 30), now), "今天 12:30")
        self.assertEqual(_when_words(datetime(2026, 12, 5, 8, 0), now), "明天 08:00")
        # 2026-12-07 是周一，间隔 3 天落在「周内」→ 周X 文案
        self.assertEqual(_when_words(datetime(2026, 12, 7, 9, 0), now), "周一 09:00")
        # 更远退回完整日期（sm.fmt_time 的游戏口径格式）
        self.assertEqual(_when_words(datetime(2027, 1, 1, 9, 0), now), "2027.1.1 9:00")

    def test_in_words(self):
        from src.ui.schedule_format import _in_words

        now = datetime(2026, 12, 4, 10, 0)
        self.assertEqual(_in_words(datetime(2026, 12, 4, 10, 0, 30), now), "即将运行")
        self.assertEqual(_in_words(datetime(2026, 12, 4, 10, 1), now), "1 分钟后")
        self.assertEqual(_in_words(datetime(2026, 12, 4, 11, 10), now), "1 小时 10 分后")
        self.assertEqual(_in_words(datetime(2026, 12, 4, 13, 0), now), "3 小时后")
        self.assertEqual(_in_words(datetime(2026, 12, 6, 10, 0), now), "2 天后")


@_requires_ok
class FavoritesStoreTest(unittest.TestCase):
    """收藏存取：落盘格式、mtime 缓存失效、toggle 往返、验证任务排除。"""

    def setUp(self):
        import tempfile
        from ok.util import config as ok_config
        self._tmp = tempfile.TemporaryDirectory()
        self._ok_config = ok_config
        self._old_folder = ok_config.Config.config_folder
        ok_config.Config.config_folder = self._tmp.name

    def tearDown(self):
        self._ok_config.Config.config_folder = self._old_folder
        self._tmp.cleanup()

    def _load_store(self):
        import importlib
        import src.ui.favorites_store as store
        importlib.reload(store)          # 清空模块级 mtime 缓存，目录切换后不串
        return store

    def test_roundtrip_and_cache(self):
        store = self._load_store()
        import json

        class _Task:
            name = "日常-签到"

        self.assertEqual(store.load_favorites(), frozenset())
        self.assertTrue(store.toggle_favorite(_Task()))
        self.assertEqual(store.load_favorites(), frozenset({"日常-签到"}))
        with open(os.path.join(self._tmp.name, "task_favorites.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"favorites": ["日常-签到"]})
        self.assertTrue(store.is_favorite(_Task()))
        self.assertFalse(store.toggle_favorite(_Task()))
        self.assertEqual(store.load_favorites(), frozenset())

    def test_malformed_favorites_do_not_break_task_list(self):
        import json

        for names, expected in [(None, set()), ("签到", set()), (["签到", {}], {"签到"})]:
            with self.subTest(names=names):
                store = self._load_store()
                with open(store._favorites_path(), "w", encoding="utf-8") as f:
                    json.dump({"favorites": names}, f)
                self.assertEqual(store.load_favorites(), expected)

    def test_countable_excludes_verify_group(self):
        store = self._load_store()

        class _Task:
            name = "验证-签到"
            group_name = "验证"

        class _Normal:
            name = "日常-签到"
            group_name = "日常"

        self.assertFalse(store._countable(_Task()))                  # 验证组永不可收藏
        self.assertFalse(store._countable(_Normal()))                # 未收藏
        store.save_favorites({"日常-签到"})
        self.assertTrue(store._countable(_Normal()))
        self.assertFalse(store._countable(None))

    def test_filter_moves_only_favorite_rows_and_keeps_layout_order(self):
        from PySide6.QtWidgets import QVBoxLayout, QWidget
        from src.ui.favorite_patch import _reorder_rows

        _flow_layout()
        section = QWidget()
        self.addCleanup(section.close)
        section.rows_layout = QVBoxLayout(section)
        section.rows = []
        for name in ("签到", "秘闻", "邮件", "悬赏"):
            row = QWidget()
            row.task = SimpleNamespace(name=name)
            section.rows.append(row)
            section.rows_layout.addWidget(row)
        section.rows_layout.addStretch()
        section.rows[1].hide()
        favorites = {"秘闻", "悬赏"}
        _reorder_rows(section, favorites)
        self.assertEqual([r.task.name for r in section.rows], ["秘闻", "悬赏", "签到", "邮件"])
        self.assertEqual([section.rows_layout.itemAt(i).widget() for i in range(4)], section.rows)
        self.assertTrue(section.rows[0].isHidden())
        self.assertIsNotNone(section.rows_layout.itemAt(4).spacerItem())
        with patch.object(section.rows_layout, "insertWidget") as insert:
            _reorder_rows(section, favorites)
            insert.assert_not_called()


@_requires_ok
class FlowTextTest(unittest.TestCase):
    """流程图文本层：粗体切分、CJK 判定、按宽换行（假度量）。"""

    def test_split_runs(self):
        from src.ui.flow_text import _split_runs

        self.assertEqual(_split_runs("a**b**c"), [("a", False), ("b", True), ("c", False)])
        self.assertEqual(_split_runs("plain"), [("plain", False)])
        self.assertEqual(_split_runs(""), [("", False)])

    def test_has_cjk(self):
        from src.ui.flow_text import _has_cjk

        self.assertTrue(_has_cjk("签到"))
        self.assertTrue(_has_cjk("a，b"))
        self.assertFalse(_has_cjk("plain ascii"))

    def test_wrap_by_width(self):
        from src.ui.flow_text import _wrap

        fm = _FakeFM()
        # 纯拉丁按词换行
        self.assertEqual(_wrap("aa bb cc", fm, 5), ["aa bb", "cc"])
        # 中文逐字填行
        self.assertEqual(_wrap("一二三四五", fm, 3), ["一二三", "四五"])
        # 单 token 超宽逐字下切
        self.assertEqual(_wrap("abcdef", fm, 4), ["abcd", "ef"])
        # 空段落保留空行
        self.assertEqual(_wrap("x\n\ny", fm, 10), ["x", "", "y"])

    def test_readme_layout_blocks(self):
        from src.ui.flow_text import _readme_layout

        fm = _FakeFM()
        blocks = _readme_layout("## 标题\n- 列表项\n段落", fm, fm, 100)
        self.assertEqual([b[0] for b in blocks], ["head", "item", "para"])


def _flow_layout():
    """流程图度量器（真实字体度量，offscreen 平台）。"""
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtGui import QFont
    from tests._support import offscreen_app
    from src.ui.flowchart import Layout
    offscreen_app()
    return Layout(QFont())


@_requires_ok
class FlowTableTest(unittest.TestCase):
    """「流程」页签的参考数据表：度量（Layout.table）与整页排布（屏幕/导出同路径）。"""

    def _layout(self):
        return _flow_layout()

    def test_table_layout_fits_content(self):
        L = self._layout()
        spec = {'title': '档位表', 'columns': ['档位', '伤害（万）', '金币'],
                'rows': [['精英'], ['1档', '1–437', '2000'], ['2档', '437–1748', '4000']],
                'note': '说明文字'}
        h = L.table(spec, 800)
        self.assertAlmostEqual(h, spec['_title_h'] + spec['_grid_h'] + 8 + spec['_note_h'])
        self.assertEqual((len(spec['_cols']), spec['_doc_w']), (3, 800))
        self.assertEqual(spec['_w'], sum(spec['_cols']))
        self.assertLess(spec['_w'], 800)                      # 自然宽靠左，不拉伸
        for i, head in enumerate(spec['columns']):            # 每列容得下表头与本列最宽单元格
            need = max([L.fmb.horizontalAdvance(head)]
                       + [L.fm.horizontalAdvance(r[i]) for r in spec['rows'] if len(r) > 1])
            self.assertGreaterEqual(spec['_cols'][i], need)
        self.assertEqual(spec['_grid_h'], 4 * spec['_row_h'])  # 表头行 + 分组带与数据行同高
        bare = {'columns': ['A'], 'rows': [['x']]}
        L.table(bare, 800)
        self.assertEqual((bare['_title'], bare['_note'], bare['_h']), ([], [], 2 * bare['_row_h']))

    def test_table_too_wide_is_squeezed_to_page(self):
        L = self._layout()
        spec = {'columns': ['一', '二'], 'rows': [['甲' * 120, '乙' * 120]]}
        L.table(spec, 800)
        self.assertLessEqual(spec['_w'], 800 + 1e-6)
        self.assertGreater(spec['_w'], 700)

    def test_canvas_stacks_readme_table_flow(self):
        """整页高度=说明+表+流程图；结构不合规的表被忽略而不是让页签打不开；屏幕绘制与
        导出都能画出带表的整页，导出高度同口径。"""
        import tempfile
        from src.ui.flowchart import CANVAS_PAD, FlowCanvas, render_flow_png
        from src.ui.flow_paint import TABLE_GAP
        self._layout()
        items = [("start", "开始"), ("end", "结束")]
        spec = {'title': '表', 'columns': ['A', 'B'], 'rows': [['1', '2']], 'note': '注'}
        plain = FlowCanvas(items, '## 说明')
        page = FlowCanvas(items, '## 说明', [spec, {'title': '没有行'}, None, 'bad'])
        self.assertEqual(len(page.tables), 1)
        self.assertEqual((plain.tables_h, plain.canvas_w), (0, page.canvas_w))
        self.assertAlmostEqual(page.doc_h_total,
                               plain.readme_h + spec['_h'] + TABLE_GAP + plain.doc_h + CANVAS_PAD)
        self.assertFalse(page.grab().isNull())               # paintEvent 路径
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(page.export_png(os.path.join(d, 'page.png'), 1.0))
            ok1, h1 = render_flow_png(items, os.path.join(d, 'a.png'), readme='## 说明', scale=0.5)
            ok2, h2 = render_flow_png(items, os.path.join(d, 'b.png'), readme='## 说明', scale=0.5,
                                      tables=[spec])
        self.assertTrue(ok1 and ok2)
        self.assertAlmostEqual(h2 - h1, spec['_h'] + TABLE_GAP)


@_requires_ok
class FlowBranchLayoutTest(unittest.TestCase):
    """分支布局：纵向分支的标签列放得下最长标签；横向分列的各列不小于自己的最小宽。"""

    def test_label_column_fits_longest_branch_label(self):
        from src.ui.flow_paint import COMPACT_GUTTER, LABEL_PAD, LABEL_W, MARGIN_X
        L = _flow_layout()
        long_label = '回打达标之后继续帮寮把怪清完'
        labels = ["退出", "回打达标", "帮打", long_label]           # 四分支：横排放不下，走纵向布局
        nodes, _height, _width = L.doc([("dec", "「打满一轮后」配置?", [(s, []) for s in labels])], 360)
        n = nodes[0]
        self.assertTrue(n['_compact'])
        need = L.fmb.horizontalAdvance(long_label)
        self.assertGreater(need, LABEL_W)                 # 该标签确实超出了旧的固定宽
        self.assertAlmostEqual(n['_label_w'], need + LABEL_PAD)
        body_w = n['branches'][0]['_body_w']
        self.assertAlmostEqual(n['_w'], MARGIN_X + n['_label_w'] + 6 + body_w + COMPACT_GUTTER + MARGIN_X)
        short = ("dec", "配置?", [("是", []), ("否", []), ("是", []), ("否", [])])
        self.assertEqual(L.doc([short], 360)[0][0]['_label_w'], LABEL_W)   # 短标签仍取最小宽

    def test_horizontal_columns_keep_their_min_width(self):
        """横向分列：嵌套深的列至少拿到自己的最小宽、不出节点右缘（等宽切分会溢出被裁）。"""
        from src.ui.flow_paint import BRANCH_GAP, MIN_COL_W
        L = _flow_layout()
        inner = ("dec", "内层?", [("是", [("step", "开")]), ("否", [])])
        outer = ("dec", "外层?", [("是", [("step", "收工")]), ("否", [inner])])
        nodes, _height, _width = L.doc([outer], 720)
        n = nodes[0]
        self.assertFalse(n['_compact'])
        mins = [max(L._minw_stack(b['nodes']), MIN_COL_W) for b in n['branches']]
        self.assertGreater(mins[1], mins[0])             # 右列嵌套更深，需要的宽更大
        for b, m in zip(n['branches'], mins, strict=True):
            self.assertGreaterEqual(b['_w'], m)
        left, right = n['branches']
        self.assertAlmostEqual(right['_x'], left['_w'] + BRANCH_GAP)
        self.assertAlmostEqual(right['_x'] + right['_w'], n['_w'])
        self.assertGreater(left['_w'], mins[0])          # 余量均分：窄列也分到了一杯


if __name__ == "__main__":
    unittest.main()
