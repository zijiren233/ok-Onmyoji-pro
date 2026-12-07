"""配置存储回归测试：原子写入、旧数据 ID 与最小历史结构。"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from tests._support import requires_ok


class AtomicStoreTest(unittest.TestCase):
    def test_serialization_failure_keeps_original_file(self):
        from src.config_store import write_json_atomic

        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "config.json")
            with open(path, "w", encoding="utf-8") as stream:
                stream.write('{"keep": true}')

            with self.assertRaises(TypeError):
                write_json_atomic(path, {"bad": object()})

            with open(path, "r", encoding="utf-8") as stream:
                self.assertEqual(stream.read(), '{"keep": true}')

    def test_repair_ids_is_stable_and_unique(self):
        from src.config_store import repair_ids

        records = [{}, {"id": "keep"}, {"id": "keep"}, {"id": []}, {"id": " r-legacy-1 "}, {"id": 41}]
        repair_ids(records, "r")
        first = [record["id"] for record in records]
        repair_ids(records, "r")
        self.assertEqual(first, [record["id"] for record in records])
        self.assertEqual(len(first), len(set(first)))
        self.assertEqual(first[-2:], ["r-legacy-1", "41"])


@requires_ok
class HistoricalConfigShapeTest(unittest.TestCase):
    def test_startup_only_migrates_and_cleans_the_locked_instance(self):
        import json
        from unittest.mock import patch
        from ok.util.config import Config
        from src import bootstrap
        from src.config_store import write_json_atomic

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            other = root / "instance_2"
            for folder in (root, other):
                write_json_atomic(folder / "DailyTask.json", {"Humanize": "1,5,8"})
                write_json_atomic(folder / "角色信息.json", {"角色": ""})
                write_json_atomic(folder / "task_profiles/日常-签到/平日.json", {"Humanize": "1,5,8"})
            for folder, untouched in ((root, other), (other, root)):
                with self.subTest(instance=folder.name):
                    before = {p: p.read_bytes() for p in (untouched / "DailyTask.json",
                                                           untouched / "task_profiles/日常-签到/平日.json")}
                    retired_exists = (untouched / "角色信息.json").exists()
                    with patch.object(Config, "config_folder", str(root)), patch.dict(
                            bootstrap.config, config_folder=str(folder)):
                        bootstrap.install_config_migration()
                    self.assertTrue(json.loads((folder / "DailyTask.json").read_text("utf8"))["Humanize Enable"])
                    self.assertTrue(json.loads((folder / "task_profiles/日常-签到/平日.json").read_text("utf8"))["Humanize Enable"])
                    self.assertFalse((folder / "角色信息.json").exists())
                    self.assertEqual({p: p.read_bytes() for p in before}, before)
                    self.assertEqual((untouched / "角色信息.json").exists(), retired_exists)

    def test_import_rejects_bad_nested_tables_before_merging_any_user_data(self):
        from src import config_backup as cb
        from src.config_store import write_json_atomic

        tables = ({"schedule": {"plans": [None]}}, {"schedule": {"plans": [{"rows": "lost"}]}},
                  {"schedule": {"rows": ["invalid"]}}, {"batches": {"batches": [{"items": [3]}]}})
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, 'DailyTask.json')
            write_json_atomic(path, {'次数': 3})
            original = path.read_bytes()
            for section in tables:
                with self.subTest(section=section):
                    with self.assertRaises(ValueError):
                        cb.import_bundle({'kind': 'global', 'tasks': {'DailyTask': {'次数': 9}}, **section}, folder)
                    self.assertEqual(path.read_bytes(), original)

    def test_bondling_summon_preserves_old_switch_combinations_and_explicit_new_values(self):
        from src.config_store import migrate_bondling_summon

        for old, expected in (
            ({"Stone Enable": True, "Search Enable": True}, "优先召唤再探查"),
            ({"Stone Enable": True, "Search Enable": False}, "鸣契石召唤"),
            ({"Stone Enable": False, "Search Enable": True}, "探查"),
            ({"Stone Enable": False, "Search Enable": False}, "直接结束"),
            ({"Stone Enable": True}, "优先召唤再探查"),
            ({"Search Enable": False}, "直接结束"),
        ):
            with self.subTest(old=old):
                settings = {**old, "_enabled": True}
                self.assertTrue(migrate_bondling_summon(settings))
                self.assertEqual(settings, {"Summon Mode": expected, "Buy Summon Stone": False, "_enabled": True})
                self.assertFalse(migrate_bondling_summon(settings))
        current = {"Summon Mode": "直接结束", "Buy Summon Stone": True}
        mixed = {**current, "Stone Enable": True}
        migrate_bondling_summon(mixed)
        self.assertEqual(mixed, current)

    def test_bondling_migration_covers_instance_files_and_named_profiles(self):
        import json
        from src.config_store import BONDLING_TASK_NAME, write_json_atomic
        from src.globals import migrate_packed_task_configs
        from src.task_profiles import profile_store

        old = {"Search Enable": False, "Stone Enable": True}
        expected = {"Summon Mode": "鸣契石召唤", "Buy Summon Stone": False}
        with tempfile.TemporaryDirectory() as folder:
            for root in (Path(folder), Path(folder, "instance_2")):
                write_json_atomic(root / "BondlingTask.json", old)
                write_json_atomic(root / "task_profiles" / BONDLING_TASK_NAME / "周末.json", old)
            other = Path(folder, "task_profiles", "其他任务", "BondlingTask.json")
            write_json_atomic(other, old)
            self.assertEqual(migrate_packed_task_configs(folder), 4)
            self.assertEqual(migrate_packed_task_configs(folder), 0)
            self.assertEqual(json.loads(other.read_text(encoding="utf-8")), old)
            for root in (Path(folder), Path(folder, "instance_2")):
                self.assertEqual(json.loads((root / "BondlingTask.json").read_text(encoding="utf-8")), expected)
                store = profile_store(BONDLING_TASK_NAME, root)
                live = {"Buy Summon Stone": True}
                applied, skipped = store.apply("周末", live, expected)
                self.assertEqual((set(applied), skipped, live), (set(expected), [], expected))

    def test_old_bondling_backups_restore_live_and_referenced_profiles(self):
        from types import SimpleNamespace
        from src import batch_model, config_backup, scheduler_model
        from src.config_store import BONDLING_TASK_NAME as name
        from src.task_profiles import profile_store

        old = {"Stone Enable": False, "Search Enable": False}
        expected = {"Summon Mode": "直接结束", "Buy Summon Stone": False}
        bundle = {"kind": "task", "task": name, "task_names": {"BondlingTask": name},
                  "tasks": {"BondlingTask": old}, "profiles": {name: {"旧档案": {"Stone Enable": True}}}}
        with tempfile.TemporaryDirectory() as folder:
            live = SimpleNamespace(default_config=expected, config={"Buy Summon Stone": True})
            config_backup.import_task_bundle(bundle, name, live, folder)
            self.assertEqual(live.config, expected)
            ref = {"task": name, "profile": "旧档案"}
            global_bundle = {**bundle, "kind": "global", "schedule": {"plans": [{"name": "晚间", "rows": [ref]}]},
                             "batches": {"batches": [{"name": "晚间", "items": [ref]}]}}
            _summary, problems = config_backup.import_bundle(global_bundle, folder)
            self.assertEqual(problems, [])
            self.assertEqual(config_backup.read_task_user_config("BondlingTask", folder), expected)
            rows = scheduler_model.load_schedule(use_cache=False, config_folder=folder)["plans"][0]["rows"]
            items = batch_model.load_batches(use_cache=False, config_folder=folder)["batches"][0]["items"]
            for record in (rows[0], items[0]):
                subscribed = profile_store(record["task"], folder)
                self.assertEqual(subscribed.load(record["profile"]),
                                 {"Summon Mode": "优先召唤再探查", "Buy Summon Stone": False})

    def test_invalid_backup_sections_leave_existing_config_intact(self):
        from src.config_backup import import_bundle, read_bundle_file, write_bundle_file

        bundle = {"app": "ok-Onmyoji", "version": 1, "kind": "global", "tasks": {"DailyTask": {"次数": 2}}}
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder, "DailyTask.json")
            config.write_text('{"keep": 1}', encoding="utf-8")
            path = Path(folder, "backup.json")
            for key, value in (("profiles", []), ("task_names", []), ("schedule", {"plans": {}}),
                               ("batches", {"batches": None})):
                with self.subTest(key=key):
                    invalid = {**bundle, key: value}
                    write_bundle_file(path, invalid)
                    self.assertIsNone(read_bundle_file(path))
                    with self.assertRaises(ValueError):
                        import_bundle(invalid, folder)
                    self.assertEqual(config.read_text(encoding="utf-8"), '{"keep": 1}')

    def test_export_fails_when_a_stored_plan_cannot_be_read(self):
        from src.config_backup import build_global_bundle

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "schedule.json")
            for content in ("{", '{"plans":null}'):
                path.write_text(content, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "schedule.json"):
                    build_global_bundle(folder, task_index={})

    def test_invalid_task_profile_directories_are_skipped(self):
        from src.config_backup import _write_profiles
        from src.task_profiles import ConfigProfiles

        with tempfile.TemporaryDirectory() as folder:
            bad_names = ("", ".", "..", "CON")
            for name in bad_names:
                with self.assertRaises(ValueError):
                    ConfigProfiles(name, folder)
            entries = dict.fromkeys((*bad_names, "日常-签到"), {"默认": {"次数": 2}})
            self.assertEqual(_write_profiles(entries, folder), 1)
            self.assertEqual(ConfigProfiles("日常-签到", folder).load("默认"), {"次数": 2})

    def test_startup_migration_preserves_explicit_new_settings(self):
        from src.globals import _migrate_task_config

        data = {"Humanize": "0,10,20", "Humanize Min": 15, "ApTickets": "3,2,1", "Ap Tickets": [4] * 6}
        self.assertTrue(_migrate_task_config(data, "UberBossTask.json"))
        self.assertEqual(data, {"Humanize Enable": False, "Humanize Min": 15,
                                "Humanize Max": 20, "Ap Tickets": [4] * 6})

    def test_scheduler_rows_receive_missing_defaults(self):
        from src import scheduler_model as sm

        data = sm._normalize({
            "plans": [{"id": "p1", "name": "旧方案", "rows": [{"task": "日常-签到", "priority": "5"}]}],
            "active_id": "p1",
        })
        row = data["plans"][0]["rows"][0]
        self.assertFalse(row["enabled"])
        self.assertEqual(row["profile"], "")
        self.assertEqual(row["last_status"], "")
        self.assertEqual(row["priority"], 5)
        self.assertTrue(row["id"])

    def test_scheduler_and_batch_normalizers_reject_malformed_field_types(self):
        from src import batch_model as bm
        from src import scheduler_model as sm

        schedule = sm._normalize({
            "plans": [{"id": "p1", "name": "旧方案", "rows": [{
                "id": "r1", "task": {"invalid": True}, "enabled": "false",
                "priority": "urgent", "cron": ["bad"],
            }]}],
            "active_id": "p1",
        })
        row = schedule["plans"][0]["rows"][0]
        self.assertEqual(row["task"], "")
        self.assertFalse(row["enabled"])
        self.assertEqual(row["priority"], 20)
        self.assertEqual(row["cron"], "")

        batches = bm._normalize({"batches": [{"id": "b1", "name": "旧批次", "items": [
            {"task": {"invalid": True}, "profile": "", "interval": 0},
        ]}]})
        self.assertEqual(batches["batches"][0]["items"][0]["task"], "")

    def test_reserved_profile_names_and_non_string_inputs_are_rejected(self):
        from src.task_profiles import ConfigProfiles, valid_profile_name

        self.assertFalse(valid_profile_name("CON"))
        self.assertFalse(valid_profile_name("NUL"))
        with tempfile.TemporaryDirectory() as folder:
            profiles = ConfigProfiles("日常-签到", folder)
            self.assertIsNone(profiles.load(None))
            self.assertFalse(profiles.delete(None))
            self.assertFalse(profiles.rename(None, "新档案"))

    def test_profile_and_live_import_allow_legacy_numbers_and_reject_boolean_mismatch(self):
        from types import SimpleNamespace
        from src.config_backup import import_task_bundle
        from src.task_profiles import ConfigProfiles

        defaults = {"次数": 3, "开启": False, "时限": 0}
        settings = {"次数": True, "开启": True, "时限": "90"}
        with tempfile.TemporaryDirectory() as folder:
            profiles = ConfigProfiles("日常-签到", folder)
            profiles.save("类型检查", settings)
            config = defaults.copy()
            applied, skipped = profiles.apply("类型检查", config, defaults)
            task = SimpleNamespace(config=defaults.copy(), default_config=defaults)
            bundle = {"kind": "task", "task": "日常-签到", "task_names": {"DailyTask": "日常-签到"},
                      "tasks": {"DailyTask": settings}}
            import_task_bundle(bundle, "日常-签到", task, folder)

        self.assertEqual(applied, ["开启", "时限"])
        self.assertEqual(skipped, ["次数"])
        self.assertEqual(config, {"次数": 3, "开启": True, "时限": "90"})
        self.assertEqual(task.config, config)

    def test_profile_and_backup_preserve_tickets_by_star_level(self):
        from types import SimpleNamespace
        from src.config_backup import build_task_bundle, import_task_bundle
        from src.task_profiles import ConfigProfiles
        from src.tasks.UberBossTask import UberBossTask
        from src.config_store import write_json_atomic

        tickets = [0, 0, 3, 3, 4, 0]
        settings = {"Ap Tickets": tickets}
        task = SimpleNamespace(config={}, default_config={"Ap Tickets": [0] * 6})
        with tempfile.TemporaryDirectory() as folder:
            task_name = "活动-战斗-超鬼王"
            profiles = ConfigProfiles(task_name, folder)
            profiles.save("默认", settings)
            profiles.apply("默认", task.config, task.default_config)
            self.assertEqual(task.config, settings)
            write_json_atomic(os.path.join(folder, "UberBossTask.json"), settings)
            bundle = build_task_bundle(task_name, folder, UberBossTask)
            task.config.clear()
            import_task_bundle(bundle, task_name, task, folder)
            self.assertEqual(task.config, settings)

    def test_legacy_batch_and_schedule_ids_are_stable_and_unique(self):
        from src import batch_model as bm
        from src import scheduler_model as sm

        with tempfile.TemporaryDirectory() as folder:
            with open(bm.batch_file(folder), "w", encoding="utf-8") as stream:
                stream.write('{"batches": [{"id": "b1", "name": "A"}, '
                             '{"id": "b1", "name": "B"}, {"name": "C"}]}')
            batches1 = bm.load_batches(use_cache=False, config_folder=folder, bootstrap=False)
            batches2 = bm.load_batches(use_cache=False, config_folder=folder, bootstrap=False)
            batch_ids = [batch["id"] for batch in batches1["batches"]]
            self.assertEqual(batch_ids, [batch["id"] for batch in batches2["batches"]])
            self.assertEqual(len(batch_ids), len(set(batch_ids)))

            with open(sm.schedule_file(folder), "w", encoding="utf-8") as stream:
                stream.write('{"plans": [{"id": "p1", "name": "A", "rows": '
                             '[{"id": "r1", "task": "日常-签到"}, '
                             '{"id": "r1", "task": "日常-委派"}]}, '
                             '{"id": "p1", "name": "B", "rows": '
                             '[{"task": "日常-邮件"}]}], "active_id": "p1"}')
            schedule1 = sm.load_schedule(use_cache=False, config_folder=folder, bootstrap=False)
            schedule2 = sm.load_schedule(use_cache=False, config_folder=folder, bootstrap=False)
            plan_ids = [plan["id"] for plan in schedule1["plans"]]
            row_ids = [row["id"] for plan in schedule1["plans"] for row in plan["rows"]]
            self.assertEqual(plan_ids, [plan["id"] for plan in schedule2["plans"]])
            self.assertEqual(row_ids, [row["id"] for plan in schedule2["plans"]
                                       for row in plan["rows"]])
            self.assertEqual(len(plan_ids), len(set(plan_ids)))
            self.assertEqual(len(row_ids), len(set(row_ids)))


if __name__ == "__main__":
    unittest.main()
