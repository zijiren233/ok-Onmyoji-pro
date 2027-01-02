"""计划任务、批次、档案和配置文件的只读检查。"""
import json
import os
from src.tasks.BaseOmjTask import BaseOmjTask
from src.tasks.verify.mixin import VerifyMixin


def _read_raw_json_dict(path):
    """读取磁盘原件，区分尚未创建、格式错误和有效配置。"""
    if not os.path.exists(path):
        return True, None, ''
    try:
        with open(path, 'r', encoding='utf-8') as f:
            obj = json.load(f)
    except (OSError, ValueError) as e:
        return False, None, str(e)
    if not isinstance(obj, dict):
        return False, None, '文件内容不是 JSON 对象'
    return True, obj, ''


class VerifyScheduleConfig(VerifyMixin, BaseOmjTask):
    ICON, SECTION, TITLE = "🗓", "诊断", "计划任务配置自检（只读）"
    DESC = ("读取「计划任务」面板的全部调度方案，检查每行（含未启用）的任务、cron 与档案引用"
            "是否有效；调度行挂「一键多任务」时交叉校验其引用的批次（存在/非空/无重名/内部无失效项）。"
            "不操作游戏。")
    SNAPSHOT_CONFIG = False   # 纯读配置，不落截图

    def verify(self):
        # 延迟导入：src.config 启动阶段即导入验证模块，src.globals/scheduler_model 依赖
        # 完整任务表与框架路径（多开路径需框架初始化后才确定），留到运行期导入避免
        # 循环/过早导入与多开路径错位
        from src import batch_model as bm
        from src import scheduler_model as sm
        from src.globals import TASK_MAP
        from src.task_profiles import is_batch_profile_task, profile_store
        folder = getattr(self.executor, 'config_folder', None)
        if not folder:
            from ok.util.config import Config
            folder = Config.config_folder or "configs"

        # 1) 原始 JSON 诚实预检：损坏文件会被 load_schedule 吞成空表假通过，必须先看原文件
        healthy, raw, err = _read_raw_json_dict(sm.schedule_file(folder))
        if not healthy:
            self.check("schedule.json 文件可解析", False,
                       f"文件损坏（{err}），任何面板保存都会被拒写保护拦截；"
                       "请手工修复 JSON 语法，或在「配置备份」页导入最近备份")
            return self.passed
        if raw is None:
            self.log_info("  schedule.json 尚未创建：还没有排过任何计划任务")
            self.check("计划行全部有效", True, "未创建（无计划任务）")
            return self.passed
        data = sm._normalize(raw)

        # 2) 批次快照（只读原始 batch.json，供调度行挂批次的交叉校验；损坏交由批次自检项报告）
        b_healthy, b_raw, _ = _read_raw_json_dict(bm.batch_file(folder))
        batch_counts, batch_by_name = {}, {}
        if b_healthy and b_raw:
            for b in bm._normalize(b_raw)["batches"]:
                batch_counts[b["name"]] = batch_counts.get(b["name"], 0) + 1
                batch_by_name.setdefault(b["name"], b)

        bad = []
        profiles_cache = {}
        total = 0
        for plan in data.get("plans", []):
            rows = plan.get("rows", [])
            total += len(rows)
            plan_name = plan.get("name", "")
            active = plan.get("id") == data.get("active_id")
            alive = "（生效中）" if active else ""
            self.log_info(f"  方案「{plan_name}」{alive}共 {len(rows)} 行")
            for row in rows:
                name = row.get("task", "")
                cron = row.get("cron", "")
                marks = []
                shown = name or "（空任务）"

                def fail(text):
                    bad.append(f"[{plan_name}{alive}{'·未启用' if not row.get('enabled', True) else ''}] "
                               f"{shown}: {text}")
                    marks.append(text.split("（请")[0])

                if name not in TASK_MAP:
                    fail("不在任务表里")
                if sm.validate_cron(cron):
                    fail(f"cron 不合法（{cron}）")
                elif sm.cron_next(cron) is None:
                    fail(f"cron 永不触发（{cron}）")
                profile = str(row.get("profile") or "").strip()
                if name in TASK_MAP and is_batch_profile_task(name):
                    # 调度行挂「一键多任务」：profile=批次名，交叉校验批次健康
                    if not profile:
                        fail("未指定要运行的批次（请在「计划任务」面板给该行选择配置档案/批次）")
                    elif not b_healthy:
                        fail("batch.json 损坏，无法核对引用的批次")
                    elif profile not in batch_by_name:
                        fail(f"引用的批次「{profile}」不存在（请到「一键多任务」页重建或修改该行）")
                    else:
                        if batch_counts.get(profile, 0) > 1:
                            fail(f"引用的批次「{profile}」重名歧义（请到「一键多任务」页重命名区分）")
                        if not batch_by_name[profile].get("items"):
                            fail(f"引用的批次「{profile}」为空，触发时将失败")
                        else:
                            inner = bm.find_batch_problems(batch_by_name[profile]["items"],
                                                           config_folder=folder, batch_name=profile)
                            if inner:
                                fail(f"引用的批次「{profile}」内部存在失效项（请先跑「一键多任务批次自检」）："
                                     + "；".join(inner))
                elif name in TASK_MAP and profile:
                    if name not in profiles_cache:
                        profiles_cache[name] = profile_store(name, folder).list()
                    if profile not in profiles_cache[name]:
                        fail(f"配置档案「{profile}」不存在")
                    elif profile_store(name, folder).load(profile) is None:
                        fail(f"配置档案「{profile}」存在但文件损坏或名称不合法（运行期应用会失败）")
                mark_text = f"（{'；'.join(marks)}）" if marks else ""
                self.log_info(f"  {'✓' if not marks else '✗'} {shown}"
                              f"{'（' + row.get('remark', '') + '）' if row.get('remark') else ''}:"
                              f" {sm.cron_describe(cron)} 下次 {row.get('next_run') or '未排期'}{mark_text}")
        self.log_info(f"  共 {len(data.get('plans', []))} 套方案 {total} 行")
        self.check("计划行全部有效", not bad, "；".join(bad))
        return self.passed


class VerifyBatchConfig(VerifyMixin, BaseOmjTask):
    ICON, SECTION, TITLE = "🧩", "诊断", "一键多任务批次自检（只读）"
    DESC = ("只读检查 batch.json 文件完整性、批次命名（非空/合法/无重名）、批次项的任务与档案引用、"
            "空批次引用与批次互套死循环（含间接环 A→B→A）。不操作游戏。")
    SNAPSHOT_CONFIG = False   # 纯读配置，不落截图

    def verify(self):
        # 延迟导入原因同 VerifyScheduleConfig；引用校验口径与面板/引擎共用 find_batch_problems
        from src import batch_model as bm
        from src.globals import TASK_MAP
        from src.task_profiles import is_batch_profile_task, profile_store
        folder = getattr(self.executor, 'config_folder', None)
        if not folder:
            from ok.util.config import Config
            folder = Config.config_folder or "configs"

        # 1) 原始 JSON 诚实预检（损坏会被 load_batches 吞成默认表假通过）
        healthy, raw, err = _read_raw_json_dict(bm.batch_file(folder))
        if not healthy:
            self.check("batch.json 文件可解析", False,
                       f"文件损坏（{err}），任何面板保存都会被拒写保护拦截；"
                       "请手工修复 JSON 语法，或在「配置备份」页导入最近备份")
            return self.passed
        if raw is None:
            self.log_info("  batch.json 尚未创建：还没有使用过「一键多任务」")
            self.check("批次与任务项全部有效", True, "未创建（无批次）")
            return self.passed

        # 2) 归一前先检原始批次名（空名会被 _normalize 静默改写成「未命名批次」，需在源头暴露）
        problems = []
        raw_batches = raw.get("batches") if isinstance(raw.get("batches"), list) else []
        for idx, rb in enumerate(raw_batches, 1):
            raw_name = str(rb.get("name") or "").strip() if isinstance(rb, dict) else ""
            if not raw_name:
                problems.append(f"第{idx}个批次名称为空（请到「一键多任务」页重命名）")
            elif not bm.valid_batch_name(raw_name):
                problems.append(f"批次「{raw_name}」名称超过 40 字，请重命名")

        # 3) 归一后做重名 / 引用 / 空批次 / 互套环检查（仅内存归一，不写盘）
        data = bm._normalize(raw)
        batches = data["batches"]
        name_counts = {}
        for b in batches:
            name_counts[b["name"]] = name_counts.get(b["name"], 0) + 1
        for dup, cnt in name_counts.items():
            if cnt > 1:
                problems.append(f"存在 {cnt} 个同名批次「{dup}」（按名调用/调度/删除时仅命中首个，"
                                "请到「一键多任务」页重命名区分）")
        by_name = {}
        for b in batches:
            by_name.setdefault(b["name"], b)

        total = 0
        for b in batches:
            bname, items = b["name"], b["items"]
            total += len(items)
            self.log_info(f"  批次「{bname}」共 {len(items)} 项："
                          + " → ".join(str(i.get("task", "")) for i in items))
            problems += [f"批次「{bname}」{p}"
                         for p in bm.find_batch_problems(items, config_folder=folder, batch_name=bname)]
            for idx, item in enumerate(items, 1):
                tname = str(item.get("task") or "").strip()
                prof = str(item.get("profile") or "").strip()
                if not is_batch_profile_task(tname):
                    if prof and tname in TASK_MAP and profile_store(tname, folder).load(prof) is None:
                        problems.append(f"批次「{bname}」第{idx}项 {tname}：档案「{prof}」存在但文件损坏"
                                        "或名称不合法（运行期应用会失败）")
                    continue
                if not prof:
                    problems.append(f"批次「{bname}」第{idx}项 一键多任务：未选择要执行的子批次"
                                    "（档案留空运行期会失败或误跑上次批次）")
                elif prof in by_name and not by_name[prof].get("items"):
                    problems.append(f"批次「{bname}」第{idx}项 一键多任务：引用的子批次「{prof}」为空，"
                                    "运行期将失败")

        # 4) 静态有向图环检测：批次项挂「一键多任务」的引用边，捕获间接互套（A→B→A）
        graph = {}
        for b in batches:
            graph[b["name"]] = [str(i.get("profile") or "").strip() for i in b["items"]
                                if is_batch_profile_task(i.get("task"))
                                and str(i.get("profile") or "").strip() in by_name]
        WHITE, GRAY, BLACK = 0, 1, 2
        color = {n: WHITE for n in graph}

        def walk(node, path):
            color[node] = GRAY
            for nxt in graph.get(node, []):
                if color.get(nxt, BLACK) == GRAY:
                    cycle = path[path.index(nxt):] + [nxt]
                    if len(cycle) > 2:
                        problems.append("批次互套成环：" + " → ".join(cycle)
                                        + "（请移除环中任一项的批次引用）")
                elif color.get(nxt, BLACK) == WHITE:
                    walk(nxt, path + [nxt])
            color[node] = BLACK

        for n in graph:
            if color[n] == WHITE:
                walk(n, [n])

        for problem in problems:
            self.log_info(f"  ✗ {problem}")
        self.log_info(f"  共 {len(batches)} 个批次 {total} 项")
        self.check("批次与任务项全部有效", not problems, "；".join(problems))
        return self.passed


class VerifyProfilesIntegrity(VerifyMixin, BaseOmjTask):
    ICON, SECTION, TITLE = "🗂", "诊断", "配置档案体系自检（只读）"
    DESC = ("扫描 configs/task_profiles/ 目录与批次档案体系的一致性：检查「一键多任务」孤儿档案目录、"
            "已改名/移除任务的遗留目录、非法或损坏的档案文件及批次名合法性。不操作游戏。")
    SNAPSHOT_CONFIG = False   # 纯读文件，不落截图

    def verify(self):
        # 延迟导入原因同 VerifyScheduleConfig
        from src.globals import _REMOVED_TASK_NAMES, _TASK_NAME_RENAMES, ALL_TASK_NAMES, TASK_MAP
        from src.task_profiles import (
            is_batch_profile_task, profiles_root, task_profiles_dir, valid_profile_name)

        folder = getattr(self.executor, 'config_folder', None)
        if not folder:
            from ok.util.config import Config
            folder = Config.config_folder or "configs"
        root = profiles_root(folder)
        # 批次名清单（只读原始 batch.json；损坏交由批次自检项报告，这里尽量取到名字做冲突提示）
        batch_names = set()
        from src import batch_model as bm
        b_healthy, b_raw, _ = _read_raw_json_dict(bm.batch_file(folder))
        if b_healthy and b_raw:
            for b in bm._normalize(b_raw)["batches"]:
                batch_names.add(b["name"])

        problems = []
        # 1) 批次型任务不得再有键值档案目录（批次档案已统一迁到 batch.json）
        batch_tasks = [n for n in TASK_MAP if is_batch_profile_task(n)]
        for task_name in batch_tasks:
            orphan = task_profiles_dir(task_name, folder)
            if not os.path.isdir(orphan):
                continue
            files = [f for f in os.listdir(orphan) if f.endswith(".json")]
            if not files:
                self.log_info(f"  ℹ 存在空的遗留目录 {orphan}（可删除）")
                continue
            stems = [f[:-5] for f in files]
            conflicts = [s for s in stems if s in batch_names]
            problems.append(
                f"发现「{task_name}」旧版键值档案目录（{orphan}，含 {len(stems)} 份文件"
                + (f"，其中 {'、'.join(conflicts)} 与现有批次重名" if conflicts else "")
                + "）：现已统一由批次管理，请删除该旧目录")
        # 已知目录名 → 规范任务名。只能用 ALL_TASK_NAMES：TASK_MAP 还含旧名别名
        # （旧键兼容 setdefault 进表），用它会漏报改名遗留目录
        known = {os.path.basename(task_profiles_dir(n, folder)): n for n in ALL_TASK_NAMES}
        renamed_dirs = {os.path.basename(task_profiles_dir(old, folder)): new
                        for old, new in _TASK_NAME_RENAMES.items()}
        removed_dirs = {os.path.basename(task_profiles_dir(old, folder))
                        for old in _REMOVED_TASK_NAMES}
        # 2) 遍历档案根目录：遗留目录 / 非法档案名 / 损坏 JSON
        if os.path.isdir(root):
            for subdir_name in sorted(os.listdir(root)):
                subdir = os.path.join(root, subdir_name)
                if not os.path.isdir(subdir):
                    continue
                if subdir_name not in known:
                    if subdir_name in renamed_dirs:
                        problems.append(f"发现已更名任务「{subdir_name}」的旧档案目录：若仍需旧档案，"
                                        f"请将目录内 .json 移至「{renamed_dirs[subdir_name]}」对应目录，否则删除")
                    elif subdir_name in removed_dirs:
                        problems.append(f"发现已移除任务「{subdir_name}」的遗留档案目录：请删除该目录")
                for fn in sorted(os.listdir(subdir)):
                    if not fn.endswith(".json"):
                        continue
                    stem = fn[:-5]
                    if not valid_profile_name(stem):
                        problems.append(f"「{subdir_name}/{fn}」档案名不合法"
                                        "（仅允许中文/字母/数字/空格/_-() 且 ≤40 字）："
                                        "请重命名该文件或删除后在任务页重新保存")
                        continue
                    ok, obj, err = _read_raw_json_dict(os.path.join(subdir, fn))
                    if not ok:
                        problems.append(f"「{subdir_name}/{fn}」JSON 损坏（{err}）："
                                        "请删除该文件后在任务页重新保存配置档案")
        for bname in sorted(batch_names):
            if not bm.valid_batch_name(bname):
                problems.append(f"批次「{bname}」名称须为 1 至 40 字，请在「一键多任务」页重命名")
        for p in problems:
            self.log_info(f"  ✗ {p}")
        self.check("配置档案体系一致且可读", not problems, "；".join(problems))
        return self.passed


class VerifyConfigsHealth(VerifyMixin, BaseOmjTask):
    ICON, SECTION, TITLE = "💾", "诊断", "配置文件完整性自检（只读）"
    DESC = ("只读扫描当前实例配置目录（schedule.json / batch.json / 各任务配置 JSON 等）"
            "是否存在损坏 JSON 或残留原子写临时文件，提前发现会触发拒写保护的坏文件。不操作游戏。")
    SNAPSHOT_CONFIG = False   # 纯读文件，不落截图

    def verify(self):
        folder = getattr(self.executor, 'config_folder', None)
        if not folder:
            from ok.util.config import Config
            folder = Config.config_folder or "configs"
        if not os.path.isdir(folder):
            self.log_info(f"  配置目录 {folder} 尚未创建")
            self.check("核心配置文件均完整可读", True, "尚未初始化")
            return self.passed
        bad, notes = [], []
        # 1) 重点文件显式优先：损坏会触发 mutate 拒写保护（面板无法保存任何改动）
        for fname in ("schedule.json", "batch.json"):
            p = os.path.join(folder, fname)
            ok, _, err = _read_raw_json_dict(p)
            if not ok:
                bad.append(f"{fname} 损坏（保存操作将被拒写保护拦截）：{err}；"
                           "请先手工备份该文件，修正 JSON 语法或在「配置备份」页导入最近备份")
        # 2) 其余一级 JSON（各任务配置、BatchTab.json 等）
        for fn in sorted(os.listdir(folder)):
            p = os.path.join(folder, fn)
            if not os.path.isfile(p):
                continue
            if fn.endswith(".json"):
                if fn in ("schedule.json", "batch.json"):
                    continue
                ok, _, err = _read_raw_json_dict(p)
                if not ok:
                    bad.append(f"{fn} JSON 损坏：{err}；请修复或删除该文件让对应模块恢复默认配置")
            elif fn.endswith(".tmp") and (fn.startswith("schedule.") or fn.startswith("batch.")):
                notes.append(f"残留原子写临时文件 {fn}（上次写入可能异常中断，确认主文件正常后可删除）")
        for n in notes:
            self.log_info(f"  ℹ 提示：{n}")
        for p in bad:
            self.log_info(f"  ✗ {p}")
        self.check("核心配置文件均完整可读", not bad, "；".join(bad))
        return self.passed
