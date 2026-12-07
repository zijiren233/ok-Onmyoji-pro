"""当前窗口的单任务和全局 JSON 备份。

tasks 按任务类名存用户配置，profiles 按任务显示名存命名档案。恢复配置时只合并用户键，
同名档案覆盖。单任务导入可以直接更新任务页持有的配置，全局导入在重启后生效。
全局备份还可包含完整的 schedule 和 batches。恢复计划后重新排期，并检查任务和档案引用。
"""

import datetime
import json
import os
from pathlib import PureWindowsPath

from ok import Logger
from ok.util.config import Config
from ok.util.file import read_json_file

from src.config_store import migrate_bondling_summon, write_json_atomic
from src.tasks import abyss_order

logger = Logger.get_logger(__name__)

BUNDLE_VERSION = 2


def _folder(config_folder=None):
    return config_folder or Config.config_folder or "configs"


def _task_config_path(cls_name, folder):
    # 类名必须是合法 Python 标识符（框架按 [模块, 类名] 加载），顺带杜绝路径穿越
    if not str(cls_name).isidentifier() or PureWindowsPath(f"{cls_name}.json").is_reserved():
        raise ValueError(f"备份里的任务类名不合法：{cls_name!r}")
    return os.path.join(folder, f"{cls_name}.json")


def _read_user_config(path):
    """读取任务的用户设置。文件缺失或损坏时返回 None。"""
    try:
        data = read_json_file(path)
    except (UnicodeError, OSError):
        return None
    if not isinstance(data, dict):
        return None
    if os.path.basename(path) == "AbyssShadowsTask.json":
        abyss_order.migrate_orders(data)
    elif os.path.basename(path) == "BondlingTask.json":
        migrate_bondling_summon(data)
    return {k: v for k, v in data.items() if not str(k).startswith("_")}


def _restore_task_config(cls_name, folder, cfg):
    """只覆盖备份中的用户设置，保留本机启用状态和新版新增的设置。"""
    path = _task_config_path(cls_name, folder)
    current = read_json_file(path)
    data = current if isinstance(current, dict) else {}
    if cls_name == "AbyssShadowsTask":
        abyss_order.migrate_orders(data)
    elif cls_name == "BondlingTask":
        migrate_bondling_summon(data)
    data.update({k: v for k, v in cfg.items() if not k.startswith("_")})
    write_json_atomic(path, data)


def read_task_user_config(cls_name, config_folder=None):
    """读某任务配置文件的用户键快照（剥离 "_" 运行时键）；缺失/损坏返回 None。"""
    return _read_user_config(_task_config_path(str(cls_name), _folder(config_folder)))


def _read_task_profiles(task_name, folder):
    """某任务的全部文件档案 {档案名: data}；目录不存在返回 {}。

    仅被 build_global_bundle 扫描 configs/task_profiles 目录时调用（全局包另由
    batches 键独立打包 batch.json）——直连 ConfigProfiles 是有意为之，不涉及
    批次任务（批次档案经 profile_store 在 build_task_bundle 多态读取）。
    """
    from src.task_profiles import ConfigProfiles
    profiles = ConfigProfiles(task_name, folder)
    out = {}
    for name in profiles.list():
        data = profiles.load(name)
        if isinstance(data, dict):
            out[name] = data
    return out


def _default_task_index():
    """可备份任务索引 {显示名: 类}——默认取规范任务表（别名不参与，防止旧名覆盖新名）。"""
    from src.globals import ALL_TASK_NAMES, TASK_MAP
    return {name: TASK_MAP[name] for name in ALL_TASK_NAMES if name in TASK_MAP}


def _check_table(table, keys):
    key = next((k for k in keys if isinstance(table, dict) and isinstance(table.get(k), list)), None)
    if key is None:
        raise ValueError(f"缺少有效的配置列表（{' / '.join(keys)}）")
    nested_key = {"plans": "rows", "batches": "items"}.get(key)
    for record in table[key]:
        if not isinstance(record, dict):
            raise ValueError(f"备份中的 {key} 包含无效记录")
        if nested_key and nested_key in record:
            children = record[nested_key]
            if not isinstance(children, list) or any(not isinstance(item, dict) for item in children):
                raise ValueError(f"备份中的 {key} 含有无效的 {nested_key} 列表")


def _export_table(path, keys, normalize):
    """导出时读取磁盘原件，避免把损坏的文件备份成空方案。"""
    try:
        with open(path, encoding="utf-8") as stream:
            data = json.load(stream)
        _check_table(data, keys)
    except FileNotFoundError:
        return None
    except ValueError as e:
        raise ValueError(f"{os.path.basename(path)} 无法备份：{e}") from e
    return normalize(data)


def _check_bundle_sections(bundle):
    """在写入任何配置前检查备份各部分的结构，兼容省略的可选字段。"""
    for key in ("tasks", "task_names", "profiles"):
        if key in bundle and not isinstance(bundle[key], dict):
            raise ValueError(f"备份中的 {key} 必须是 JSON 对象")
    if bundle.get("kind") == "task" and (not isinstance(bundle.get("task"), str)
                                         or not bundle["task"].strip()):
        raise ValueError("任务备份缺少任务名称")
    if bundle.get("schedule") is not None:
        _check_table(bundle["schedule"], ("plans", "rows"))
    if bundle.get("batches") is not None:
        _check_table(bundle["batches"], ("batches",))


def _upgrade_task_settings(bundle):
    """在应用或写入备份前迁移契灵设置和旧版暗域顺序。"""
    tasks = dict(bundle.get("tasks") or {})
    profiles = dict(bundle.get("profiles") or {})

    def upgrade(config):
        if not isinstance(config, dict) or not config:
            return config
        converted = dict(config)
        if bundle.get("version", 1) == 1:
            abyss_order.migrate_orders(converted)
            converted.pop(abyss_order.ORDER_VERSION, None)
        abyss_order.repair_order_types(converted, logger.warning)
        return converted

    if "AbyssShadowsTask" in tasks:
        tasks["AbyssShadowsTask"] = upgrade(tasks["AbyssShadowsTask"])
    if isinstance(tasks.get("BondlingTask"), dict):
        config = dict(tasks["BondlingTask"])
        migrate_bondling_summon(config)
        tasks["BondlingTask"] = config
    named = profiles.get(abyss_order.TASK_NAME)
    if isinstance(named, dict):
        profiles[abyss_order.TASK_NAME] = {name: upgrade(cfg) for name, cfg in named.items()}
    return {**bundle, "tasks": tasks, "profiles": profiles}


def _export_version(tasks, profiles):
    settings = [tasks.get("AbyssShadowsTask"), *profiles.get(abyss_order.TASK_NAME, {}).values()]
    if any(isinstance(cfg, dict) and ("Challenge Order" in cfg or "Region Order" in cfg) for cfg in settings):
        return BUNDLE_VERSION
    return 1


def build_task_bundle(task_name, config_folder=None, task_cls=None):
    """任务级导出：该任务配置 + 全部档案（经 profile_store 多态读取——批次任务的
    "档案"= 全部批次 ``{批次名: {'items': [...]}}``，普通任务= 键值档案文件）。

    task_name 不在默认任务索引时可显式传 task_cls（如任务页运行实例的类）。
    """
    folder = _folder(config_folder)
    cls = task_cls or _default_task_index().get(task_name)
    if cls is None:
        return None
    from src.task_profiles import profile_store
    store = profile_store(task_name, folder, bootstrap=False)   # 纯读导出：不引导落盘
    profiles = {}
    for name in store.list():
        data = store.load(name)
        if data is not None:
            profiles[name] = data          # 损坏档案 load 返回 None，跳过不进包
    tasks = {cls.__name__: _read_user_config(_task_config_path(cls.__name__, folder)) or {}}
    profiles = {task_name: profiles}
    return {
        "version": _export_version(tasks, profiles),
        "app": "ok-Onmyoji",
        "kind": "task",
        "created": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "task": task_name,
        "task_names": {cls.__name__: task_name},
        "tasks": tasks,
        "profiles": profiles,
        "schedule": None,
        "batches": None,
    }


def build_global_bundle(config_folder=None, task_index=None):
    """全局导出：全部任务配置 + 全部档案 + 调度方案 + 批次（对应文件不存在则不带该键）。

    task_index: {显示名: 任务类}，缺省用规范任务表；任务页可传运行实例的完整索引，
    让不在调度表里的可配置任务（如周常-斗技）也进备份。
    """
    from src import batch_model as bm
    from src import scheduler_model as sm
    from src.task_profiles import profiles_root
    folder = _folder(config_folder)
    index = task_index if task_index is not None else _default_task_index()
    tasks, task_names = {}, {}
    for name, cls in index.items():
        cfg = _read_user_config(_task_config_path(cls.__name__, folder))
        if cfg:
            tasks[cls.__name__] = cfg
            task_names[cls.__name__] = name
    profiles = {}
    root = profiles_root(folder)
    if os.path.isdir(root):
        for task in os.listdir(root):
            subdir = os.path.join(root, task)
            if os.path.isdir(subdir):
                data = _read_task_profiles(task, folder)
                if data:
                    profiles[task] = data
    return {
        "version": _export_version(tasks, profiles),
        "app": "ok-Onmyoji",
        "kind": "global",
        "created": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "task_names": task_names,
        "tasks": tasks,
        "profiles": profiles,
        "schedule": _export_table(sm.schedule_file(folder), ("plans", "rows"), sm._normalize),
        "batches": _export_table(bm.batch_file(folder), ("batches",), bm._normalize),
    }


def read_bundle_file(path):
    """读备份文件；缺失/损坏/应用不符/版本不支持/kind 未知一律返回 None。"""
    try:
        data = read_json_file(path)
    except (OSError, UnicodeError):
        return None
    if not isinstance(data, dict) or data.get("app") != "ok-Onmyoji":
        return None
    version = data.get("version")
    if type(version) is not int or not 1 <= version <= BUNDLE_VERSION:
        return None
    if data.get("kind") not in ("task", "global"):
        return None
    try:
        _check_bundle_sections(data)
    except ValueError:
        return None
    return data


def write_bundle_file(path, bundle):
    write_json_atomic(path, bundle)


def _apply_live(task, cfg):
    """把用户配置就地写进运行中任务实例（键过滤/旧名迁移/回读验证与档案应用同口径）。"""
    from src.globals import migrate_legacy_task_names
    default_config = getattr(task, "default_config", None) or {}
    applied = 0
    for key, value in (cfg or {}).items():
        if str(key).startswith("_") or key not in default_config:
            continue
        value = migrate_legacy_task_names(value)
        default = default_config[key]
        if (value is None and default is not None) or isinstance(default, bool) != isinstance(value, bool):
            continue
        try:
            task.config[key] = value
            # 框架 __setitem__ 对 validator 拒绝的键静默不写：回读比对，真生效才计数
            if task.config.get(key) == value:
                applied += 1
            else:
                logger.warning(f"就地应用配置键被 validator 拒绝：{getattr(task, 'name', task)} 的一个配置项")
        except Exception as e:
            logger.warning(f"就地应用配置键失败：{getattr(task, 'name', task)} 的一个配置项：{e}")
    return applied


def _write_profiles(profiles, folder):
    """合并导入档案：同名覆盖、其余保留。返回写入份数。

    经 profile_store 多态落地——批次任务的"档案"按批次写（同名覆盖 items、
    其余新建），普通任务写 configs/task_profiles 目录文件；无效条目跳过不阻断。
    """
    from src.task_profiles import profile_store
    count = 0
    for task_name, profs in (profiles or {}).items():
        if not isinstance(profs, dict):
            continue
        try:
            store = profile_store(task_name, folder)
        except ValueError as e:
            logger.warning(f"跳过无效档案目录：{task_name}：{e}")
            continue
        for pname, data in profs.items():
            pname = str(pname).strip()
            try:
                if not (pname and isinstance(data, dict)):
                    raise ValueError("无效条目")
                store.save(pname, data)
                count += 1
            except ValueError as e:
                logger.warning(f"跳过备份里无效的档案条目：{task_name} / {pname}: {e}")
    return count


def _restore_schedule(bundle_schedule, config_folder=None):
    """整体替换调度数据；清残留「运行中」标记 + 生效方案启用行排期从现在重算。"""
    from src import scheduler_model as sm
    data = sm._normalize(bundle_schedule)
    for plan in data["plans"]:
        for row in plan["rows"]:
            if row.get("last_status") == "running":
                row["last_status"] = ""
                row["last_message"] = "导入备份：中断标记已清除"
    sm._recompute_active_rows(data, datetime.datetime.now())
    sm.save_schedule(data, config_folder)
    return len(data["plans"])


def import_bundle(bundle, config_folder=None, live_tasks=None):
    """导入 bundle 到 configs，返回 (summary_lines, problems)。

    live_tasks: {任务名: 运行中任务实例}——任务级导入传单任务实例做就地应用；
    全局导入只写盘（引擎下次触发即用新配置，任务页重启后显示新值）。
    """
    from src import batch_model as bm
    _check_bundle_sections(bundle)
    bundle = _upgrade_task_settings(bundle)
    folder = _folder(config_folder)
    summary = []
    restored_tasks = 0
    bundle_tasks = bundle.get("tasks") if isinstance(bundle.get("tasks"), dict) else {}
    for cls_name, cfg in bundle_tasks.items():
        if isinstance(cfg, dict) and cfg and str(cls_name).strip():
            try:
                _restore_task_config(str(cls_name), folder, cfg)
                restored_tasks += 1
            except ValueError as e:      # 类名不合法（防穿越白名单拦截）
                logger.warning(f"跳过备份中的非法任务配置项：{e}")
    if restored_tasks:
        summary.append(f"恢复 {restored_tasks} 个任务配置")
    restored_profiles = _write_profiles(bundle.get("profiles") or {}, folder)
    if restored_profiles:
        summary.append(f"恢复 {restored_profiles} 份配置档案")
    # 任务级就地应用（全局导入只写盘，实例配置等下次触发/重启生效）
    task_name = bundle.get("task")
    if task_name and isinstance(live_tasks, dict):
        inst = live_tasks.get(task_name)
        cls_name = next((c for c, n in (bundle.get("task_names") or {}).items() if n == task_name), "")
        cfg = bundle_tasks.get(cls_name, {})
        if inst is not None and isinstance(cfg, dict) and cfg:
            applied = _apply_live(inst, cfg)
            summary.append(f"已就地应用 {applied} 项到运行中的任务")
    if isinstance(bundle.get("schedule"), dict):
        plans = _restore_schedule(bundle["schedule"], folder)
        summary.append(f"恢复调度方案（{plans} 套）")
    if isinstance(bundle.get("batches"), dict):
        data = bm.save_batches(bundle["batches"], folder)
        summary.append(f"恢复一键多任务批次（{len(data.get('batches', []))} 个）")
    problems = validate_schedule_dependencies(folder)
    return summary, problems


def import_task_bundle(bundle, task_name, task=None, config_folder=None):
    """任务级导入：只应用 bundle 里属于该任务的部分；返回 (summary_lines, problems)。"""
    folder = _folder(config_folder)
    if bundle.get("kind") != "task" or bundle.get("task") != task_name:
        return None, [f"备份文件不属于任务「{task_name}」"]
    _check_bundle_sections(bundle)
    bundle = _upgrade_task_settings(bundle)
    summary = []
    cls_name = next((c for c, n in (bundle.get("task_names") or {}).items() if n == task_name), "")
    cfg = (bundle.get("tasks") or {}).get(cls_name or "", {})
    if isinstance(cfg, dict) and cfg:
        if task is not None:
            applied = _apply_live(task, cfg)          # Config.__setitem__ 自动落盘
            summary.append(f"已应用 {applied} 项配置")
        else:
            _restore_task_config(cls_name, folder, cfg)
            summary.append("已写入任务配置文件")
    restored = _write_profiles({task_name: (bundle.get("profiles") or {}).get(task_name, {})}, folder)
    if restored:
        summary.append(f"导入 {restored} 份配置档案（同名覆盖）")
    problems = validate_schedule_dependencies(folder)
    return summary, problems


def validate_schedule_dependencies(config_folder=None):
    """扫描当前调度方案与批次项的依赖：任务必须在任务表、引用的档案必须存在。

    供导入后告知用户问题所在（档案被删/换机迁移后引用悬空）；返回问题列表，空 = 全部满足。
    存在性经 task_profiles.profile_store 解析（任务=一键多任务的行/项，档案=批次名）。
    """
    from src import batch_model as bm
    from src import scheduler_model as sm
    from src.globals import TASK_MAP
    from src.task_profiles import profile_store
    folder = _folder(config_folder)
    problems = []
    profiles_cache = {}

    def _has_profile(task, profile):
        names = profiles_cache.get(task)
        if names is None:
            names = profiles_cache[task] = profile_store(task, folder, bootstrap=False).list()
        return profile in names

    data = sm.load_schedule(use_cache=False, config_folder=folder, bootstrap=False)
    for plan in data.get("plans", []):
        for index, row in enumerate(plan.get("rows", []), start=1):
            task = str(row.get("task", "") or "").strip()
            profile = str(row.get("profile") or "").strip()
            label = f"方案「{plan.get('name', '')}」第{index}行 {task or '（空任务）'}"
            if task not in TASK_MAP:
                problems.append(f"{label}：任务不在任务表里（可能已改名或移除）")
            elif profile and not _has_profile(task, profile):
                problems.append(f"{label}：档案「{profile}」不存在（包内与本机都没有）")
    bdata = bm.load_batches(use_cache=False, config_folder=folder, bootstrap=False)
    for batch in bdata.get("batches", []):
        for index, item in enumerate(batch.get("items", []), start=1):
            task = str(item.get("task", "") or "").strip()
            profile = str(item.get("profile") or "").strip()
            label = f"批次「{batch.get('name', '')}」第{index}项 {task or '（空任务）'}"
            if task not in TASK_MAP:
                problems.append(f"{label}：任务不在任务表里（可能已改名或移除）")
            elif profile and not _has_profile(task, profile):
                problems.append(f"{label}：档案「{profile}」不存在（包内与本机都没有）")
    return problems
