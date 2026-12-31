"""页面级「队伍预设」面板换队收编契约：几何常量声明齐全、无任务覆写共享入口。

框架缺失时整模块跳过（与 test_smoke 同门径）。
"""
import os
import re
import sys
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from tests._support import requires_ok as _requires_ok
from tests._vision_frames import VisionFrameTest


class PresetNameFrameTest(VisionFrameTest):
    def test_similar_name_is_skipped_and_numbered_name_is_accepted(self):
        from src.tasks.SoulZonesTask import SoulZonesTask

        task = self.task(SoulZonesTask)
        self.set_frame('245')
        # 第一页只有「雪长线」「雪长线单」；下一页 OCR 将序号连到了「石长线」前。
        visited = []
        def move_to_target(*args, stop, **kwargs):
            visited.append(True)
            self.set_frame('246')
            return stop()
        task._swipe_list_to_top = move_to_target
        task._swipe_list_to_bottom = lambda *args, **kwargs: None
        self.assertIsNone(task._find_in_scrolling_list('长线', task.PANEL_NAME_BOX))
        self.set_frame('245')
        self.assertEqual(task._find_in_scrolling_list('石长线', task.PANEL_NAME_BOX).name, '16石长线')
        self.assertEqual(len(visited), 2)


@_requires_ok
class PagePresetContractTest(unittest.TestCase):
    """switch_team_by_page_preset 收编进 BaseBattleTask：面板换队任务只声明
    _PRESET_* 几何常量（box 归一化合法），共享入口不得被覆写。"""

    def test_base_declares_shared_entry(self):
        from src.tasks.BaseBattleTask import BaseBattleTask
        self.assertIn("switch_team_by_page_preset", BaseBattleTask.__dict__,
                      "共享入口应在 BaseBattleTask 声明")
        self.assertIn("switch_team_by_page_panel", BaseBattleTask.__dict__)

    def test_preset_tasks_declare_geometry_and_never_override(self):
        from src import globals as g

        seen = []
        for name, cls in g.TASK_MAP.items():
            if getattr(cls, "_PRESET_ENTRY_BOX", None) is None:
                continue
            if cls in seen:
                continue
            seen.append(cls)
            with self.subTest(task=name):
                # 共享入口不得被任务覆写（几何差异全部走类常量表达）
                self.assertNotIn("switch_team_by_page_preset", cls.__dict__,
                                 f"{name} 覆写了共享入口，几何应改用 _PRESET_* 常量表达")
                # 面板四要素几何齐全且归一化合法
                for attr in ("_PRESET_ENTRY_BOX", "_PRESET_GROUP_BOX",
                             "_PRESET_NAME_BOX", "_PRESET_GO_BOX"):
                    box = getattr(cls, attr)
                    x0, y0, x1, y1 = box
                    self.assertTrue(0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1,
                                    (name, attr, box))


@_requires_ok
class PrepPanelScrollbarThreadTest(unittest.TestCase):
    """妖气准备页滑块标定接线：prep_panel_swap 把 PREP_PANEL_SCROLLBAR 传给共享入口，
    共享入口再透传给回顶 helper（已在顶部零滑动/拖滑块一步回顶）；到底 helper 拿标定
    只判「滑块动过之后不再动」，不按比例判到界（深处未必真底，误判会早停漏扫）。"""

    def _task(self):
        from src.tasks.GoldYoukaiTask import GoldYoukaiTask
        from tests.test_team_entry_q1 import _make_task
        return _make_task(GoldYoukaiTask)

    def test_prep_panel_swap_passes_calibration(self):
        from src.tasks.BaseBattleTask import BaseBattleTask
        t = self._task()
        seen = {}
        t.switch_team_by_page_panel = lambda *a, **k: seen.update(k) or True
        self.assertTrue(t.prep_panel_swap("金币", "常用"))
        self.assertEqual(seen.get("scrollbar"), BaseBattleTask.PREP_PANEL_SCROLLBAR)
        self.assertEqual(seen.get("entry_text"), "预设")

    def test_late_open_panel_does_not_receive_a_second_entry_click(self):
        t = self._task()
        t.add_text(0.05, 0.94, "预设")
        def wait(condition, **_):
            result = condition()
            if not result:
                t.add_text(0.33, 0.92, "出战")
                t.add_text(0.25, 0.50, "金币")
            return result
        t.wait_until = wait
        def click(kind, name):
            if name == "出战":
                t.texts.clear()
        t.on_click = click
        self.assertTrue(t.prep_panel_swap("金币"))
        self.assertEqual(sum(kind == 'rel' for kind, _ in t.clicks), 1)

    def test_missing_team_card_is_not_clicked_again_at_its_old_position(self):
        t = self._task()
        t.add_text(.1, .9, '预设')
        t.add_text(.6, .5, '面板开')
        t.add_text(.35, .5, '金币')
        def click(kind, name):
            if name == '金币':
                t.texts[:] = [row for row in t.texts if row[2] != '金币']
                t.add_text(.35, .5, '另一队')
        t.on_click = click
        self.assertFalse(t.switch_team_by_page_panel(
            '金币', entry_text='预设', entry_box=(0, .8, .2, 1), group_box=(0, .4, .2, .6),
            name_box=(.2, .4, .5, .6), open_box=(.5, .4, .7, .6), open_re='面板开'))
        self.assertEqual(t.clicks.count(('box', '金币')), 1)
        self.assertNotIn(('box', '另一队'), t.clicks)
        self.assertNotIn(('box', '预设'), t.clicks)   # 失败后不再点入口收面板

    def test_a_failed_switch_leaves_the_panel_as_it_is(self):
        """换队失败不点入口收面板：面板开着时再点一下入口图标，它关了立刻又开（各玩法
        都一样），点了只是白等。面板原样留着，由回庭院时的退场识别去关。"""
        t = self._task()
        t.add_text(.05, .94, '预设')

        def click(kind, key):
            if kind == 'rel':                 # 点了入口，面板弹出
                t.add_text(.33, .92, '出战')
        t.on_click = click
        self.assertFalse(t.switch_team_by_page_panel(
            '金币', entry_text='预设', entry_box=(0, .8, .2, 1), entry_point=(.05, .9),
            group_box=(0, .4, .2, .6), name_box=(.2, .4, .5, .6), go_box=(.3, .85, .4, .97)))
        self.assertEqual(t.clicks, [('rel', (0.05, 0.9))])   # 只点了入口开面板

    def test_go_mode_stops_before_go_button_when_preset_unusable(self):
        t = self._task()
        t.add_text(.05, .94, '预设')
        t.add_text(.33, .92, '出战')
        t.add_text(.25, .50, '金币')
        def click(kind, name):
            if name == '金币':
                t.add_text(.6, .5, '才能出战')
        t.on_click = click
        warns = []
        t.log_warning = lambda *a, **k: warns.append((a, k))
        self.assertFalse(t.switch_team_by_page_panel(
            '金币', entry_text='预设', entry_box=(0, .8, .2, 1), group_box=(0, .4, .2, .6),
            name_box=(.2, .4, .5, .6), go_box=(.3, .85, .4, .97)))
        self.assertEqual(t.clicks[0], ('box', '金币'))
        self.assertNotIn(('ocr', '出战'), t.clicks)   # 未点出战
        self.assertNotIn(('box', '预设'), t.clicks)   # 也未点入口收面板
        self.assertTrue(any('才能出战' in a[0] and k.get('notify') for a, k in warns))

    def test_card_mode_stops_without_reclick_when_preset_unusable(self):
        t = self._task()
        t.add_text(.6, .5, '才能出战')
        t.add_text(.35, .5, '金币')
        self.assertFalse(t.switch_team_by_page_panel(
            '金币', entry_text='预设', entry_box=(0, .8, .2, 1), group_box=(0, .4, .2, .6),
            name_box=(.2, .4, .5, .6), open_box=(.5, .4, .7, .6), open_re='才能出战'))
        self.assertEqual(t.clicks.count(('box', '金币')), 1)
        self.assertNotIn(('box', '另一队'), t.clicks)

    def test_go_mode_reads_the_unusable_hint_as_an_open_panel(self):
        """面板刚打开时选中的队伍不满员，「出战」让位给一行提示：面板照样算开着，
        不在入口上再点一下（再点会把它收起来），照常去点目标队伍。"""
        t = self._task()
        t.add_text(.05, .94, '预设')
        t.add_text(.6, .5, '必须满5人才能出战')
        t.add_text(.35, .5, '金币')
        def click(kind, name):
            if name == '金币':                  # 换到满员的队伍：提示消失，「出战」回来
                t.texts[:] = [row for row in t.texts if '才能出战' not in row[2]]
                t.add_text(.33, .92, '出战')
            elif name == '出战':                # 出战后面板收起
                t.texts[:] = [row for row in t.texts if row[2] != '出战']
        t.on_click = click
        self.assertTrue(t.switch_team_by_page_panel(
            '金币', entry_text='预设', entry_box=(0, .8, .2, 1), group_box=(0, .4, .2, .6),
            name_box=(.2, .4, .5, .6), go_box=(.3, .85, .4, .97),
            open_re=re.compile('才能出战'), open_box=(.5, .4, .7, .6)))
        self.assertEqual(t.clicks, [('box', '金币'), ('ocr', '出战')])

    def test_the_unusable_hint_needs_its_text_and_box_together(self):
        """提示的文字和识别框只给一个就报错：面板开合的判据缺一半，不能带着去点。"""
        t = self._task()
        t.add_text(.05, .94, '预设')
        for extra in ({'open_re': '才能出战'}, {'open_box': (.5, .4, .7, .6)}):
            with self.subTest(**extra), self.assertRaises(ValueError):
                t.switch_team_by_page_panel(
                    '金币', entry_text='预设', entry_box=(0, .8, .2, 1), group_box=(0, .4, .2, .6),
                    name_box=(.2, .4, .5, .6), go_box=(.3, .85, .4, .97), **extra)
        self.assertEqual(t.clicks, [])

    def test_switch_panel_threads_scrollbar_and_skips_bottom_on_a_top_hit(self):
        from src.tasks.BaseBattleTask import BaseBattleTask
        t = self._task()
        t.add_text(0.05, 0.94, "预设")   # 入口（panel_open 直接由出战可见短路）
        t.add_text(0.33, 0.92, "出战")   # 面板开启判据 + go 钮
        calls = {"top_kwargs": None, "bottom": 0}

        def fake_top(*a, **k):
            calls["top_kwargs"] = k
            t.add_text(0.25, 0.50, "金币")   # 回顶后目标视口出现
            return k["stop"]()

        def fake_wait_click_ocr(*a, **k):
            # 出战点击生效=面板收起（出战消失）
            t.texts[:] = [tx for tx in t.texts if tx[2] != "出战"]
            return True

        t._swipe_list_to_top = fake_top
        t._swipe_list_to_bottom = lambda *a, **k: calls.__setitem__("bottom", calls["bottom"] + 1)
        t.wait_click_ocr = fake_wait_click_ocr
        t.click_box = lambda *a, **k: None
        t.click_relative = lambda *a, **k: None
        ok = t.switch_team_by_page_panel(
            "金币", entry_box=(0.015, 0.90, 0.085, 1.0), entry_point=(0.047, 0.95),
            group_box=BaseBattleTask.PREP_PANEL_GROUP_BOX,
            name_box=BaseBattleTask.PREP_PANEL_NAME_BOX,
            go_box=(0.27, 0.88, 0.40, 0.97), entry_text="预设",
            scrollbar=BaseBattleTask.PREP_PANEL_SCROLLBAR)
        self.assertTrue(ok)
        self.assertEqual(calls["top_kwargs"].get("scrollbar"), BaseBattleTask.PREP_PANEL_SCROLLBAR)
        self.assertEqual(calls["bottom"], 0)   # 目标在回顶后视口命中，不进下翻


class DungeonPanelScrollbarThreadTest(unittest.TestCase):
    """觉醒/御魂选层面板滑块标定接线：_apply_alone_page_preset 把 PANEL_SCROLLBAR
    透传给共享面板入口（在顶部零滑动/一步拖滑块回顶）；开关关=不触碰面板。
    到底 helper 拿标定只判「滑块动过之后不再动」，不按比例判到界（同准备页口径：
    深处未必真底）。"""

    def _task(self):
        from src.tasks.AwakeTask import AwakeTask
        from tests.test_team_entry_q1 import _make_task
        return _make_task(AwakeTask)

    def test_apply_alone_preset_passes_calibration(self):
        from src.tasks.BaseTeamDungeonTask import BaseTeamDungeonTask
        t = self._task()
        seen = {}
        t.switch_team_by_page_panel = lambda *a, **k: seen.update(k) or True
        t.config["Preset Enable"] = True
        t.config["Team Name"] = "觉醒队"
        self.assertTrue(t._apply_alone_page_preset())
        self.assertEqual(seen.get("scrollbar"), BaseTeamDungeonTask.PANEL_SCROLLBAR)

    def test_gate_off_skips_panel(self):
        t = self._task()
        calls = []
        t.switch_team_by_page_panel = lambda *a, **k: calls.append(a) or True
        t.config["Preset Enable"] = False
        t.config["Team Name"] = "觉醒队"
        self.assertTrue(t._apply_alone_page_preset())
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
