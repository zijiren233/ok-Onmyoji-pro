"""一键多任务数据层单元测试：批次存取、顺序持久化与结构归一。"""
import os
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

# 与 test_smoke 同口径：框架缺失时整模块优雅跳过（路径探测命中 working/ok 后再导入）
from tests._support import OK_AVAILABLE, requires_ok as _requires_ok

if OK_AVAILABLE:

    from ok.util import config as ok_config


@_requires_ok
class BatchStoreTest(unittest.TestCase):
    """batch.json 存取：临时目录隔离，覆盖批次管理与项顺序语义。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_folder = ok_config.Config.config_folder
        ok_config.Config.config_folder = self._tmp.name

    def tearDown(self):
        ok_config.Config.config_folder = self._old_folder
        self._tmp.cleanup()

    def test_deleted_selection_does_not_run_or_copy_a_new_batch_with_same_name(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from src import batch_model as bm
        from src.task_profiles import BatchProfiles
        from src.tasks.BatchRunnerTask import BatchRunnerTask

        old = bm.add_batch('每日', [{'task': '日常-签到'}])
        bm.delete_batch(old['id'])
        bm.add_batch('每日', [{'task': '周常-秘闻竞速'}])
        task = BatchRunnerTask(SimpleNamespace(scene=None), None)
        task._enabled = True
        task.config = {'_batch_id': old['id'], '_batch': '每日'}
        task._run_item = Mock(return_value=(True, ''))
        task.log_warning = task.log_info = Mock()
        self.assertFalse(task.run())
        task._run_item.assert_not_called()
        with self.assertRaises(ValueError):
            BatchProfiles(self._tmp.name).save('副本', task.config)
        del task.config['_batch_id']
        self.assertTrue(task.run())
        task._run_item.assert_called_once()

    def test_default_and_isolation(self):
        from src import batch_model as bm
        data = bm.load_batches()
        self.assertEqual(len(data["batches"]), 1)
        self.assertEqual(data["batches"][0]["name"], "默认批次")
        first = bm.add_batch("日常批", items=[{"task": "日常-签到", "profile": ""},
                                             {"task": "战斗-八岐大蛇", "profile": "魂土-1小时"}])
        self.assertEqual(len(bm.load_batches()["batches"]), 2)
        batch = bm.get_batch(first["id"])
        # 顺序即执行顺序：按添加顺序持久化
        self.assertEqual([i["task"] for i in batch["items"]], ["日常-签到", "战斗-八岐大蛇"])
        self.assertEqual(batch["items"][1]["profile"], "魂土-1小时")

    def test_set_items_reorders(self):
        """拖拽排序 = 整体替换项列表，新顺序落盘。"""
        from src import batch_model as bm
        batch = bm.add_batch("周末批", items=[{"task": "日常-签到"}, {"task": "周常-秘闻竞速"}])
        bm.set_items(batch["id"], [batch["items"][1], batch["items"][0]])
        items = bm.get_batch(batch["id"])["items"]
        self.assertEqual([i["task"] for i in items], ["周常-秘闻竞速", "日常-签到"])
        # 空任务项被清洗掉
        bm.set_items(batch["id"], items + [{"task": "  ", "profile": ""}])
        self.assertEqual(len(bm.get_batch(batch["id"])["items"]), 2)

    def test_item_interval_field(self):
        """逐项任务间隔：写入即归一（0~3600 整数）、复制与整体替换保留、旧数据读出补 0。"""
        from src import batch_model as bm
        batch = bm.add_batch("间隔批", items=[
            {"task": "日常-签到", "profile": "", "interval": "120"},      # 字符串数字 → 120
            {"task": "战斗-八岐大蛇", "profile": "", "interval": 99999},  # 越界 → 夹到 3600
            {"task": "周常-秘闻竞速", "profile": "", "interval": "abc"},  # 非法 → 0
            {"task": "日常-委派", "profile": ""},                         # 缺省 → 0
        ])
        items = bm.get_batch(batch["id"])["items"]
        self.assertEqual([i["interval"] for i in items], [120, 3600, 0, 0])
        # 复制批次原样保留间隔
        dup = bm.copy_batch(batch["id"], "间隔批副本")
        self.assertEqual([i["interval"] for i in bm.get_batch(dup["id"])["items"]],
                         [120, 3600, 0, 0])
        # set_items 整体替换同样归一
        bm.set_items(batch["id"], items[:1] + [{"task": "日常-签到", "profile": "", "interval": 5}])
        self.assertEqual([i["interval"] for i in bm.get_batch(batch["id"])["items"]], [120, 5])
        # 旧批次项（无 interval 字段）读出自动补 0
        import json
        import os
        path = bm.batch_file()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"batches": [{"id": "bX", "name": "旧批",
                                    "items": [{"task": "日常-签到", "profile": ""}]}]}, f)
        old = bm.get_batch_by_name("旧批", bm.load_batches(use_cache=False))
        self.assertEqual(old["items"][0]["interval"], 0)

    def test_copy_rename_delete(self):
        from src import batch_model as bm
        batch = bm.add_batch("原批", items=[{"task": "日常-签到", "profile": "", "last_run": "x"}])
        dup = bm.copy_batch(batch["id"], "副本")
        self.assertIsNotNone(dup)
        data = bm.load_batches()
        self.assertEqual(len(data["batches"]), 3)              # 默认批次 + 原批 + 副本
        dup_batch = bm.get_batch(dup["id"], data)
        self.assertEqual([i["task"] for i in dup_batch["items"]], ["日常-签到"])
        self.assertNotIn("last_run", dup_batch["items"][0])    # 项结构只保留 task/profile
        self.assertNotEqual(dup["id"], batch["id"])
        bm.rename_batch(dup["id"], "改名")
        self.assertEqual(bm.get_batch(dup["id"])["name"], "改名")
        bm.delete_batch(batch["id"])
        self.assertEqual(len(bm.load_batches()["batches"]), 2)
        # 删光自动重建空默认批次
        for leftover in list(bm.load_batches()["batches"]):
            bm.delete_batch(leftover["id"])
        data = bm.load_batches()
        self.assertEqual(len(data["batches"]), 1)
        self.assertEqual(data["batches"][0]["name"], "默认批次")
        self.assertEqual(data["batches"][0]["items"], [])

    def test_get_batch_by_name_and_migration(self):
        """引擎按名取批次；旧任务名在读取时自动迁移。"""
        import json
        import os
        from src import batch_model as bm
        path = bm.batch_file()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"batches": [{"id": "bX", "name": "旧批",
                                    "items": [{"task": "战斗-魂土", "profile": ""}]}]}, f)
        batch = bm.get_batch_by_name("旧批")
        self.assertIsNotNone(batch)
        self.assertEqual(batch["items"][0]["task"], "战斗-八岐大蛇")   # 改名映射生效
        self.assertIsNone(bm.get_batch_by_name("不存在"))

    def test_corrupt_file_recovers(self):
        from src import batch_model as bm
        path = bm.batch_file()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write("{broken json")
        data = bm.load_batches(use_cache=False)
        self.assertEqual(len(data["batches"]), 1)
        self.assertEqual(data["batches"][0]["items"], [])


@_requires_ok
class FindBatchProblemsTest(unittest.TestCase):
    """启动前校验：任务存在 + 档案存在，失效项全部列出（档案被删防护）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_folder = ok_config.Config.config_folder
        ok_config.Config.config_folder = self._tmp.name

    def tearDown(self):
        ok_config.Config.config_folder = self._old_folder
        self._tmp.cleanup()

    def test_valid_items_pass(self):
        from src import batch_model as bm
        from src.task_profiles import ConfigProfiles
        ConfigProfiles("日常-签到", self._tmp.name).save("我的档案", {"x": 1})
        problems = bm.find_batch_problems(
            [{"task": "日常-签到", "profile": "我的档案"},
             {"task": "战斗-八岐大蛇", "profile": ""}], self._tmp.name)
        self.assertEqual(problems, [])

    def test_missing_task_and_profile_reported(self):
        from src import batch_model as bm
        from src.task_profiles import ConfigProfiles
        profiles = ConfigProfiles("日常-签到", self._tmp.name)
        profiles.save("临时档案", {"x": 1})
        problems = bm.find_batch_problems([
            {"task": "日常-签到", "profile": "已删除的档案"},   # 档案不存在
            {"task": "不存在的任务", "profile": ""},            # 不在任务表
            {"task": "  ", "profile": ""},                      # 空任务
            {"task": "日常-签到", "profile": "临时档案"},       # 有效项
        ], self._tmp.name)
        self.assertEqual(len(problems), 3)
        self.assertIn("已删除的档案", problems[0])
        self.assertIn("不在任务表里", problems[1])
        self.assertIn("空任务", problems[2])
        profiles.delete("临时档案")
        problems = bm.find_batch_problems(
            [{"task": "日常-签到", "profile": "临时档案"}], self._tmp.name)
        self.assertEqual(len(problems), 1)                     # 删除后立即判失效


@_requires_ok
class BatchProfilesTest(unittest.TestCase):
    """批次即「一键多任务」的配置档案：BatchProfiles 与 ConfigProfiles 同接口同语义。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_folder = ok_config.Config.config_folder
        ok_config.Config.config_folder = self._tmp.name

    def tearDown(self):
        ok_config.Config.config_folder = self._old_folder
        self._tmp.cleanup()

    def test_list_apply_save_roundtrip(self):
        from src import batch_model as bm
        from src.task_profiles import BatchProfiles
        bm.add_batch("日常批", items=[{"task": "日常-签到", "profile": ""}])
        weekend = bm.add_batch("周末批", items=[{"task": "周常-秘闻竞速", "profile": ""}])
        store = BatchProfiles(self._tmp.name)
        self.assertEqual(store.list(), ["默认批次", "日常批", "周末批"])
        # apply = 选中该批次：写运行选择键（引擎按 _batch_id 解析）
        config = {"_batch_id": "", "_batch": ""}
        applied, skipped = store.apply("周末批", config, {"_batch_id": "", "_batch": ""})
        self.assertEqual(len(applied), 2)
        self.assertEqual(skipped, [])
        self.assertEqual(config["_batch"], "周末批")
        self.assertEqual(bm.get_batch(config["_batch_id"])["name"], "周末批")
        self.assertEqual(store.apply("不存在", config), ([], []))
        # save = 把当前选中的批次复制为新档案（同名=新建同名批次）
        store.save("周末批-改", config)
        copied = bm.get_batch_by_name("周末批-改")
        self.assertEqual([i["task"] for i in copied["items"]], ["周常-秘闻竞速"])
        # 未选批次时 save 明确报错，不静默造出空批次
        with self.assertRaises(ValueError):
            store.save("空档案", {"_batch_id": "", "_batch": ""})
        # load 供「复制档案」流程读取
        self.assertEqual(store.load("周末批")["items"][0]["task"], "周常-秘闻竞速")
        self.assertIsNone(store.load("不存在"))
        # rename / delete 与 ConfigProfiles 同语义
        self.assertTrue(store.rename("周末批-改", "改名批"))
        self.assertIsNone(bm.get_batch_by_name("周末批-改"))
        self.assertIsNotNone(bm.get_batch_by_name("改名批"))
        self.assertTrue(store.delete("改名批"))
        self.assertFalse(store.delete("改名批"))
        self.assertEqual(bm.get_batch(weekend["id"])["name"], "周末批")

    def test_save_overwrites_same_name_batch(self):
        from src import batch_model as bm
        from src.task_profiles import BatchProfiles
        bm.add_batch("日常批", items=[{"task": "日常-签到", "profile": ""}])
        bm.add_batch("副本批", items=[])
        store = BatchProfiles(self._tmp.name)
        store.save("副本批", {"_batch_id": "", "_batch": "日常批"})
        data = bm.load_batches()
        self.assertEqual(len(data["batches"]), 3)              # 不新增批次
        merged = bm.get_batch_by_name("副本批", data)
        self.assertEqual([i["task"] for i in merged["items"]], ["日常-签到"])

    def test_find_batch_problems_self_reference(self):
        """批次项套「一键多任务」合法，但引用所在批次自身要被拦截（防无限套娃）。"""
        from src import batch_model as bm
        bm.add_batch("日常批", items=[])
        bm.add_batch("其他批", items=[])
        problems = bm.find_batch_problems(
            [{"task": "一键多任务", "profile": "日常批"}], self._tmp.name, batch_name="日常批")
        self.assertEqual(len(problems), 1)
        self.assertIn("自身", problems[0])
        # 档案指向别的批次 = 合法；不传 batch_name（如旧调用方）不做自引用检查
        self.assertEqual(bm.find_batch_problems(
            [{"task": "一键多任务", "profile": "其他批"}], self._tmp.name, batch_name="日常批"), [])
        self.assertEqual(bm.find_batch_problems(
            [{"task": "一键多任务", "profile": "日常批"}], self._tmp.name), [])


@_requires_ok
class BatchGuardsTest(unittest.TestCase):
    """数据层防呆：重名拒绝、批次项类型校验、空白名不误报、只读不落盘。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_folder = ok_config.Config.config_folder
        ok_config.Config.config_folder = self._tmp.name

    def tearDown(self):
        ok_config.Config.config_folder = self._old_folder
        self._tmp.cleanup()

    def test_add_and_rename_duplicate_rejected(self):
        """批次名=档案名必须唯一：add/rename 撞名都抛 ValueError，不产生重名批次。"""
        from src import batch_model as bm
        bm.add_batch("日常批", items=[{"task": "日常-签到", "profile": ""}])
        with self.assertRaises(ValueError):
            bm.add_batch("日常批")
        other = bm.add_batch("其他批")
        with self.assertRaises(ValueError):
            bm.rename_batch(other["id"], "日常批")
        with self.assertRaises(ValueError):
            bm.copy_batch(other["id"], "日常批")
        data = bm.load_batches()
        names = [b["name"] for b in data["batches"]]
        self.assertEqual(names.count("日常批"), 1)

    def test_save_rejects_non_dict_items(self):
        """批次项必须是对象列表：含非 dict 元素的 items 在 save 入口被拒（B-P1）。"""
        from src.task_profiles import BatchProfiles
        store = BatchProfiles(self._tmp.name)
        with self.assertRaises(ValueError):
            store.save("坏批", {"items": [{"task": "日常-签到"}, "not-a-dict"]})
        # 合法 items 直接落地
        store.save("好批", {"items": [{"task": "日常-签到", "profile": ""}]})
        loaded = store.load("好批")
        self.assertEqual(loaded["items"][0]["task"], "日常-签到")

    def test_blank_batch_name_no_false_self_reference(self):
        """batch_name 为空白时不做自引用判定：空 profile 不再被误报「引用自身」。"""
        from src import batch_model as bm
        problems = bm.find_batch_problems(
            [{"task": "一键多任务", "profile": ""}], self._tmp.name, batch_name="   ")
        self.assertEqual(problems, [])

    def test_bootstrap_false_reads_without_creating(self):
        """纯读路径（备份导出/依赖校验）：目标目录无文件时返回默认结构但不落盘。"""
        from src import batch_model as bm
        from src import scheduler_model as sm
        fresh = os.path.join(self._tmp.name, "fresh")
        os.makedirs(fresh, exist_ok=True)
        data = bm.load_batches(use_cache=False, config_folder=fresh, bootstrap=False)
        self.assertEqual(len(data["batches"]), 1)
        self.assertEqual(data["batches"][0]["name"], "默认批次")
        self.assertFalse(os.path.exists(os.path.join(fresh, "batch.json")))
        sched = sm.load_schedule(use_cache=False, config_folder=fresh, bootstrap=False)
        self.assertIn("plans", sched)
        self.assertFalse(os.path.exists(os.path.join(fresh, "schedule.json")))
        # 默认 bootstrap=True 的常规路径才落盘
        bm.load_batches(use_cache=False, config_folder=fresh)
        self.assertTrue(os.path.exists(os.path.join(fresh, "batch.json")))


if __name__ == "__main__":
    unittest.main()
