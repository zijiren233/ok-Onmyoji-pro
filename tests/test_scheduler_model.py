"""计划任务数据层单元测试：cron 解析/推算/描述与 schedule.json 存取（含同任务多行）。"""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

# 与 test_smoke 同口径：框架缺失时整模块优雅跳过（路径探测命中 working/ok 后再导入）
from tests._support import OK_AVAILABLE, requires_ok as _requires_ok

if OK_AVAILABLE:

    from ok.util import config as ok_config

# 2026-12-03=周四、12-04=周五、12-11=周五、12-13=周日（isoweekday 4/5/5/7）


@_requires_ok
class CronTest(unittest.TestCase):

    def test_parse_and_validate(self):
        from src.scheduler_model import parse_cron, validate_cron
        for expr in ("0 8 * * *", "*/30 * * * *", "0 9 * * 1-5", "5 6 1,15 */2 *", "0 0 * * 0"):
            self.assertIsNone(validate_cron(expr), expr)
        for expr in ("60 8 * * *", "0 8 * *", "0 8 * * 9", "a b c d e", "*/0 * * * *"):
            self.assertIsNotNone(validate_cron(expr), expr)
        # 周日 0 与 7 等价
        self.assertEqual(parse_cron("0 0 * * 0"), parse_cron("0 0 * * 7"))

    def test_next_daily(self):
        from src.scheduler_model import cron_next
        self.assertEqual(cron_next("0 8 * * *", datetime(2026, 12, 3, 7, 30)),
                         datetime(2026, 12, 3, 8, 0))
        self.assertEqual(cron_next("0 8 * * *", datetime(2026, 12, 3, 9, 0)),
                         datetime(2026, 12, 4, 8, 0))
        # 严格晚于：恰好等于触发时刻 → 下一轮
        self.assertEqual(cron_next("0 8 * * *", datetime(2026, 12, 3, 8, 0)),
                         datetime(2026, 12, 4, 8, 0))

    def test_next_weekly(self):
        from src.scheduler_model import cron_next
        # 2026-12-03 周四 10:00：周五=12-04；周四 12:30 当天尚未过 → 就是今天
        self.assertEqual(cron_next("30 12 * * 5", datetime(2026, 12, 3, 10, 0)),
                         datetime(2026, 12, 4, 12, 30))
        self.assertEqual(cron_next("30 12 * * 4", datetime(2026, 12, 3, 10, 0)),
                         datetime(2026, 12, 3, 12, 30))
        self.assertEqual(cron_next("30 12 * * 4", datetime(2026, 12, 3, 13, 0)),
                         datetime(2026, 12, 10, 12, 30))

    def test_weekday_ranges_preserve_sunday_zero_and_step_offsets(self):
        from src.scheduler_model import cron_next, parse_cron, validate_cron

        for weekday, expected in (('0-2', [1, 2, 7]), ('0-6/2', [2, 4, 6, 7]), ('5-0', [5, 6, 7])):
            with self.subTest(weekday=weekday):
                self.assertEqual(parse_cron('0 8 * * ' + weekday)[4], expected)
        self.assertEqual(cron_next('0 8 * * 0-2', datetime(2026, 12, 5, 9)), datetime(2026, 12, 6, 8))
        self.assertIsNotNone(validate_cron('0 8 * * *-2'))

    def test_next_dom_dow_union(self):
        """POSIX 语义：「日」「周」同时受限取并集（任一命中即触发）。"""
        from src.scheduler_model import cron_next
        nxt = cron_next("0 8 13 * 5", datetime(2026, 12, 6, 0, 0))
        self.assertEqual(nxt, datetime(2026, 12, 11, 8, 0))     # 12-11 周五（早于 13 号）
        nxt = cron_next("0 8 13 * 5", datetime(2026, 12, 11, 9, 0))
        self.assertEqual(nxt, datetime(2026, 12, 13, 8, 0))     # 周五已过 → 13 号周日

    def test_next_step_minutes(self):
        from src.scheduler_model import cron_next
        self.assertEqual(cron_next("*/15 * * * *", datetime(2026, 12, 3, 8, 31)),
                         datetime(2026, 12, 3, 8, 45))

    def test_describe(self):
        from src.scheduler_model import cron_describe
        self.assertEqual(cron_describe("*/30 * * * *"), "每 30 分钟")
        self.assertEqual(cron_describe("0 * * * *"), "每小时第 0 分")
        self.assertEqual(cron_describe("30 8 * * *"), "每天 08:30")
        self.assertEqual(cron_describe("30 12 * * 1,5"), "每周周一、周五 12:30")
        self.assertEqual(cron_describe("0 9 1 * *"), "每月 1 日 09:00")
        self.assertEqual(cron_describe("30 8 1,15 * *"), "每月 1,15 日 08:30")
        # 日/周同时受限 → 无自然语言形态
        self.assertTrue(cron_describe("30 8 1,15 * 1,5").startswith("自定义"))

    def test_preview(self):
        from src.scheduler_model import cron_preview
        times = cron_preview("0 8 * * *", 3, datetime(2026, 12, 3, 9, 0))
        self.assertEqual(len(times), 3)
        self.assertEqual(times[0], datetime(2026, 12, 4, 8, 0))
        self.assertEqual(times[2], datetime(2026, 12, 6, 8, 0))


@_requires_ok
class ExpandTest(unittest.TestCase):
    """时间线展开：按天/按周、禁用行排除、高频截断与「每天固定」判定。"""

    def _rows(self):
        return [
            {"id": "a", "task": "任务A", "enabled": True, "cron": "0 8 * * *"},
            {"id": "b", "task": "任务B", "enabled": True, "cron": "0 12 * * 5"},
            {"id": "c", "task": "任务C", "enabled": False, "cron": "0 6 * * *"},
            {"id": "d", "task": "任务D", "enabled": True, "cron": "*/30 * * * *"},
        ]

    def test_expand_day(self):
        from src import scheduler_model as sm
        rows = self._rows()
        monday = datetime(2026, 12, 7).date()                     # 周一
        fires = sm.expand_day(rows, monday)
        # d 每天触发 48 次 + a 1 次；b 仅周五、c 禁用
        self.assertEqual(len(fires), 49)
        self.assertEqual(fires[0][0].hour, 0)                     # d 的首个触发在 00:00
        self.assertEqual(sum(1 for _dt, r in fires if r["id"] == "a"), 1)
        friday = datetime(2026, 12, 11).date()
        fri = sm.expand_day(rows, friday)
        self.assertEqual(len(fri), 50)                            # 48 + a + b
        self.assertTrue(any(dt.hour == 12 for dt, r in fri if r["id"] == "b"))

    def test_expand_day_truncates_high_frequency(self):
        from src import scheduler_model as sm
        fires = sm.expand_day(self._rows(), datetime(2026, 12, 7).date(), max_per_row=10)
        self.assertEqual(len(fires), 11)                          # d 截断为 10 + a

    def test_daily_rows(self):
        from src import scheduler_model as sm
        rows = self._rows()
        monday = datetime(2026, 12, 7).date()
        week = [monday + timedelta(days=i) for i in range(7)]
        self.assertEqual([r["id"] for r in sm.daily_rows(rows, week)], ["a", "d"])

    def test_daily_rows_matches_expansion_across_month_boundary(self):
        from src import scheduler_model as sm
        rows = self._rows() + [
            {"task": "高频", "enabled": True, "cron": "* * * * *"},
            {"task": "日与星期并集", "enabled": True, "cron": "0 1 1,2 * 1-5"},
            {"task": "十二月", "enabled": True, "cron": "0 1 * 12 *"},
            {"task": "无效计划", "enabled": True, "cron": "999 1 * * *"},
            {"task": "", "enabled": True, "cron": "0 1 * * *"},
            None,
        ]
        start = datetime(2026, 12, 28).date()
        week = [start + timedelta(days=i) for i in range(7)]
        for days in (week, week[:5], week[4:6], week[5:]):
            with self.subTest(days=days):
                expected = [row for row in rows if all(sm.expand_day([row], day) for day in days)]
                self.assertEqual(sm.daily_rows(rows, days), expected)
        self.assertEqual(sm.daily_rows(rows, []), [])


@_requires_ok
class StoreTest(unittest.TestCase):
    def test_panel_reloads_edited_fields_after_restore_with_same_row_id(self):
        from qfluentwidgets import SubtitleLabel
        from src import scheduler_model as sm
        from src.ui.ScheduleTab import ScheduleTab
        from tests._support import offscreen_app

        offscreen_app()
        row = sm.add_row({'task': '日常-签到', 'remark': '旧计划', 'enabled': True})
        panel = ScheduleTab()
        self.addCleanup(panel.close)
        panel.show()
        replacement = sm.load_schedule(use_cache=False)
        restored = sm.plan_rows(replacement)[0]
        restored.update(remark='导入计划', enabled=False, cron='5 7 * * *')
        sm.save_schedule(replacement)
        panel._refresh()
        card = panel._row_cards[row['id']]
        self.assertFalse(card['switch'].isChecked())
        self.assertEqual(card['desc'].text(), sm.cron_describe(restored['cron']))
        self.assertEqual(panel._rows_layout.itemAt(0).widget().findChild(SubtitleLabel).text(), '导入计划')

    """schedule.json 存取（v2 多方案）：临时目录隔离，含行操作与方案切换语义。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_folder = ok_config.Config.config_folder
        ok_config.Config.config_folder = self._tmp.name

    def tearDown(self):
        ok_config.Config.config_folder = self._old_folder
        self._tmp.cleanup()

    def test_default_plan_and_duplicate_task_rows(self):
        from src import scheduler_model as sm
        data = sm.load_schedule()
        self.assertEqual(len(data["plans"]), 1)
        self.assertEqual(data["plans"][0]["name"], "默认方案")
        self.assertEqual(data["active_id"], data["plans"][0]["id"])
        sm.add_row({"task": "战斗-八岐大蛇", "remark": "上午 1 小时",
                    "cron": "0 9 * * *", "enabled": True})
        sm.add_row({"task": "战斗-八岐大蛇", "remark": "下午 100 次",
                    "cron": "0 14 * * *", "enabled": True})
        rows = sm.plan_rows()
        self.assertEqual(len(rows), 2)
        self.assertEqual([r["remark"] for r in rows], ["上午 1 小时", "下午 100 次"])

    def test_v1_migration(self):
        """旧 v1 单 rows 列表 → 自动包成单个「默认方案」并保持生效。"""
        import json
        import os
        from src import scheduler_model as sm
        row = {"id": "rX", "task": "日常-签到", "enabled": True, "cron": "0 8 * * *",
               "priority": 20, "profile": "", "last_run": "", "next_run": "",
               "last_status": "", "last_message": ""}
        path = sm.schedule_file()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "rows": [row]}, f)
        data = sm.load_schedule(use_cache=False)
        self.assertEqual(len(data["plans"]), 1)
        self.assertEqual(data["plans"][0]["name"], "默认方案")
        self.assertEqual([r["id"] for r in data["plans"][0]["rows"]], ["rX"])

    def test_update_and_delete(self):
        from src import scheduler_model as sm
        row = sm.add_row({"task": "日常-签到", "enabled": True})
        self.assertTrue(sm.update_row(row["id"], {"priority": 5, "last_status": "ok"}))
        rows = sm.plan_rows()
        self.assertEqual(rows[0]["priority"], 5)
        self.assertEqual(rows[0]["last_status"], "ok")
        self.assertFalse(sm.update_row("missing", {"priority": 1}))
        sm.delete_row(row["id"])
        self.assertEqual(sm.plan_rows(), [])

    def test_run_now(self):
        from src import scheduler_model as sm
        sm.add_row({"task": "日常-签到", "enabled": True})
        sm.add_row({"task": "日常-式神委派", "enabled": False})
        sm.run_now()
        rows = sm.plan_rows()
        self.assertNotEqual(rows[0]["next_run"], "")
        self.assertEqual(rows[1]["next_run"], "")   # 未启用行不被拨快

    def test_plan_isolation_and_switch(self):
        """行按方案隔离；切换生效方案时启用行 next_run 从现在重算。"""
        from src import scheduler_model as sm
        sm.add_row({"task": "日常-签到", "enabled": True, "cron": "0 8 * * *"})
        first = sm.active_plan()["id"]
        second = sm.add_plan("周末爆肝")
        # 新方案不自动生效
        self.assertEqual(len(sm.load_schedule()["plans"]), 2)
        self.assertEqual(sm.load_schedule()["active_id"], first)
        sm.set_active_plan(second["id"])
        data = sm.load_schedule()
        self.assertEqual(data["active_id"], second["id"])
        self.assertEqual(sm.plan_rows(data), [])           # 新方案是空的
        sm.add_row({"task": "战斗-八岐大蛇", "enabled": True, "cron": "0 9 * * *"})
        self.assertEqual([r["task"] for r in sm.plan_rows()], ["战斗-八岐大蛇"])
        # 切回第一套：行隔离 + 陈旧/空白排期被重算为未来时刻
        sm.set_active_plan(first)
        rows = sm.plan_rows()
        self.assertEqual([r["task"] for r in rows], ["日常-签到"])
        nxt = sm.parse_time(rows[0]["next_run"])
        self.assertIsNotNone(nxt)
        self.assertGreater(nxt, datetime.now())

    def test_copy_rename_delete_plan(self):
        from src import scheduler_model as sm
        sm.add_row({"task": "日常-签到", "enabled": True, "cron": "0 8 * * *",
                    "next_run": "2020.1.1 08:00"})
        dup = sm.copy_plan(sm.active_plan()["id"], "副本")
        self.assertIsNotNone(dup)
        data = sm.load_schedule()
        self.assertEqual(len(data["plans"]), 2)
        dup_plan = next(p for p in data["plans"] if p["id"] == dup["id"])
        self.assertEqual(len(dup_plan["rows"]), 1)
        self.assertEqual(dup_plan["rows"][0]["next_run"], "")   # 运行状态清零
        self.assertNotEqual(dup_plan["rows"][0]["id"],
                            sm.plan_rows()[0]["id"])            # 行 id 重新生成
        sm.rename_plan(dup["id"], "改名")
        self.assertEqual(next(p for p in sm.load_schedule()["plans"]
                              if p["id"] == dup["id"])["name"], "改名")
        sm.delete_plan(dup["id"])
        self.assertEqual(len(sm.load_schedule()["plans"]), 1)
        # 删生效方案且没有别的方案 → 自动重建空的「默认方案」
        sm.delete_plan(sm.load_schedule()["active_id"])
        data = sm.load_schedule()
        self.assertEqual(len(data["plans"]), 1)
        self.assertEqual(data["plans"][0]["name"], "默认方案")
        self.assertEqual(data["plans"][0]["rows"], [])
        self.assertEqual(data["active_id"], data["plans"][0]["id"])

    def test_delete_plan_recomputes_fallback_active(self):
        """删掉生效方案顺延激活旧方案时，启用行 next_run 必须从现在重算。"""
        from src import scheduler_model as sm
        sm.add_row({"task": "日常-签到", "enabled": True, "cron": "0 8 * * *"})
        first = sm.active_plan()["id"]     # 首次落盘后快照（空文件态的临时 id 不稳定）
        second = sm.add_plan("另一套")
        sm.set_active_plan(second["id"])
        sm.add_row({"task": "战斗-八岐大蛇", "enabled": True, "cron": "0 9 * * *"})
        # first 里那行的 next_run 随时间过期；删掉 second 顺延回 first 不得补跑风暴
        sm.delete_plan(second["id"])
        data = sm.load_schedule()
        self.assertEqual(data["active_id"], first)
        for row in sm.plan_rows(data):
            if row.get("enabled"):
                nxt = sm.parse_time(row.get("next_run", ""))
                self.assertIsNotNone(nxt)
                self.assertGreater(nxt, datetime.now() - timedelta(seconds=5))

    def test_plan_switch_leaves_impossible_cron_unscheduled(self):
        from src import scheduler_model as sm
        plan = sm.add_plan("测试方案", [{"task": "日常-签到", "enabled": True,
                                       "cron": "0 8 31 2 *", "next_run": "2020.1.1 08:00"}])
        sm.set_active_plan(plan["id"])
        self.assertEqual(sm.active_plan()["id"], plan["id"])
        self.assertEqual(sm.plan_rows()[0]["next_run"], "")

    def test_normalize_repairs_duplicate_and_missing_row_ids(self):
        """重复/缺失的行 id 会被归一修复（否则面板 _rebuild↔_refresh 互调死循环）。"""
        import json
        import os
        from src import scheduler_model as sm
        path = sm.schedule_file()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        row = {"task": "日常-签到", "enabled": False, "cron": "0 8 * * *"}
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"plans": [{"id": "p1", "name": "X", "rows": [dict(row), dict(row)]},
                                 {"id": "p2", "name": "Y", "rows": [dict(row)]}],
                       "active_id": "p1"}, f)
        data = sm.load_schedule(use_cache=False)
        ids = [r["id"] for p in data["plans"] for r in p["rows"]]
        self.assertEqual(len(ids), 3)
        self.assertEqual(len(set(ids)), 3)                # 全库唯一

    def test_mutate_refuses_to_overwrite_corrupt_file(self):
        """schedule.json 损坏时 mutate 必须抛错拒绝写回，绝不能用空表覆盖用户数据。"""
        import os
        from src import scheduler_model as sm
        path = sm.schedule_file()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        sm.add_row({"task": "日常-签到", "enabled": False})
        with open(path, "w", encoding="utf-8") as f:
            f.write("{broken json")                       # 模拟并发半写/损坏
        with self.assertRaises(RuntimeError):
            sm.add_row({"task": "战斗-八岐大蛇", "enabled": False})
        with open(path, "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), "{broken json")    # 原文件原样保留

    def test_update_row_in_plan_targets_specific_plan(self):
        """按 (方案 id, 行 id) 更新：切走生效方案后引擎仍能把结果写回原方案。"""
        from src import scheduler_model as sm
        row = sm.add_row({"task": "日常-签到", "enabled": True, "cron": "0 8 * * *"})
        first = sm.active_plan()["id"]
        second = sm.add_plan("另一套")
        sm.set_active_plan(second["id"])
        sm.update_row_in_plan(first, row["id"],
                              {"last_status": "ok", "last_message": "done"})
        target = next(p for p in sm.load_schedule()["plans"] if p["id"] == first)
        updated = next(r for r in target["rows"] if r["id"] == row["id"])
        self.assertEqual(updated["last_status"], "ok")
        self.assertEqual(updated["last_message"], "done")


if __name__ == "__main__":
    unittest.main()
