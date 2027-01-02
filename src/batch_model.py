"""一键多任务数据层：批次（有序任务序列）的存取与结构归一。

与计划任务（src/scheduler_model.py）职责隔离：批次是**手动一键顺序执行**的
任务清单——顺序即执行顺序、无优先级、无 cron；列表顺序由面板拖拽决定，
落盘即生效。引擎（src/tasks/BatchRunnerTask.py）启动时按名直读磁盘。
批次同时是「一键多任务」的**配置档案**（档案名=批次名，经 task_profiles
.profile_store 工厂适配），调度行/档案条/备份看到的档案就是这里的批次。

存储：``configs/batch.json``，结构 ``{"version": 1, "batches": [...]}``，
每个批次 ``{"id", "name", "items": [{"task", "profile", "interval"}, ...]}``，
``interval`` = 该项**执行完后**等待的秒数（0 = 立即开始下一项，末项不生效），
逐项自定义任务间隔。
所有改动都「重读盘 → 修改 → 写回」，读侧按 (mtime_ns, size) 缓存。
"""

import os
import threading
import uuid

from ok import Logger
from ok.util.config import Config
from src.config_store import repair_ids, write_json_atomic

logger = Logger.get_logger(__name__)

BATCH_VERSION = 1

# 与 scheduler_model 同一套并发纪律：进程内锁 + 临时文件原子替换（说明见彼处）。
_lock = threading.RLock()
# 按文件路径索引的读缓存：同进程多实例各自读写不同目录的 batch.json，互不挤兑
_read_cache = {}  # path -> {"sig": ..., "data": ...}


def batch_file(config_folder=None):
    """延迟读取 Config.config_folder，确保多开子目录 configs/instance_N 生效。"""
    return os.path.join(config_folder or Config.config_folder or "configs", "batch.json")


def item_interval(value):
    """批次项间隔（秒）：夹取 0~3600 的整数，非法值回退 0（立即执行下一项）。"""
    try:
        return max(0, min(3600, int(float(value))))
    except (TypeError, ValueError, OverflowError):
        return 0


def valid_batch_name(name):
    """批次名保存在 JSON 字段里，可使用标点。"""
    return isinstance(name, str) and 1 <= len(name.strip()) <= 40


def default_batch(name="默认批次"):
    return {"id": f"b{uuid.uuid4().hex[:10]}", "name": name, "items": []}


def _normalize(raw):
    """任意历史/损坏数据 → 合法结构：batches 非空、字段齐全、任务名迁移旧名。"""
    from src.globals import migrate_legacy_task_names
    batches = raw.get("batches") if isinstance(raw, dict) else None
    clean = []
    for batch in batches if isinstance(batches, list) else []:
        if not isinstance(batch, dict):
            continue
        items = []
        for item in batch.get("items", []) if isinstance(batch.get("items"), list) else []:
            if not isinstance(item, dict):
                continue
            task = migrate_legacy_task_names(item.get("task", ""))
            items.append({"task": task if isinstance(task, str) else "",
                          "profile": str(item.get("profile", "")),
                          "interval": item_interval(item.get("interval"))})
        clean.append({"id": batch.get("id"),
                      "name": str(batch.get("name") or "未命名批次"),
                      "items": items})
    if not clean:
        clean = [{"id": "", "name": "默认批次", "items": []}]
    repair_ids(clean, "b")
    return {"version": BATCH_VERSION, "batches": clean}


def load_batches(use_cache=True, config_folder=None, bootstrap=True):
    """读取批次。文件缺失时生成默认批次；只读调用可传 bootstrap=False 跳过写盘。"""
    path = batch_file(config_folder)
    cache_key = os.path.normpath(path)
    with _lock:
        try:
            st = os.stat(path)
            sig = (st.st_ino, st.st_mtime_ns, st.st_size)   # inode 防原子替换后旧缓存命中
            cached = _read_cache.get(cache_key)
            if use_cache and cached is not None and cached["sig"] == sig \
                    and cached["data"] is not None:
                return cached["data"]
            with open(path, "r", encoding="utf-8") as f:
                import json
                data = _normalize(json.load(f))
            if use_cache:
                _read_cache[cache_key] = {"sig": sig, "data": data}
            return data
        except FileNotFoundError:
            data = _normalize(None)
            if not bootstrap:
                return data
            return save_batches(data, config_folder)
        except (OSError, ValueError):
            # json.JSONDecodeError 是 ValueError 子类，一并兜住；写侧 mutate 另有解析校验
            if use_cache:
                _read_cache.pop(cache_key, None)
            return _normalize(None)


def save_batches(data, config_folder=None):
    path = batch_file(config_folder)
    cache_key = os.path.normpath(path)
    with _lock:
        data = _normalize(data)
        write_json_atomic(path, data)
        _read_cache.pop(cache_key, None)
    return data


def _load_for_mutate(config_folder=None):
    """mutate 专用读取：已存在文件解析失败时抛错，阻止「空表写回」销毁用户数据。"""
    path = batch_file(config_folder)
    try:
        with open(path, "r", encoding="utf-8") as f:
            import json
            return _normalize(json.load(f))
    except FileNotFoundError:
        return _normalize(None)
    except ValueError as e:
        raise RuntimeError(f"batch.json 解析失败，已阻止覆盖写入（请检查文件或手工备份）：{e}") from e


def mutate_batches(mutator, config_folder=None):
    """「重读盘 → 修改整表 → 写回」最外层封装；mutator(data) 就地改结构。"""
    with _lock:
        data = _load_for_mutate(config_folder)
        mutator(data)
        return save_batches(data, config_folder)


def get_batch(batch_id, data=None, config_folder=None):
    """按 id 取批次；不存在返回 None。"""
    data = data if data is not None else load_batches(config_folder=config_folder)
    return next((b for b in data["batches"] if b.get("id") == batch_id), None)


def get_batch_by_name(name, data=None, config_folder=None):
    """按名取批次（同名取第一个）；不存在返回 None。引擎按名启动批次。"""
    data = data if data is not None else load_batches(config_folder=config_folder)
    return next((b for b in data["batches"] if b.get("name") == name), None)


def selected_batch(config, data, config_folder=None):
    """按选择时记录的 ID 读取。只有旧配置缺少 ID 时才用名称查找。"""
    batch_id = str(config.get("_batch_id") or "").strip()
    if batch_id:
        return get_batch(batch_id, data, config_folder=config_folder)
    return get_batch_by_name(str(config.get("_batch") or "").strip(), data, config_folder=config_folder)


def add_batch(name, items=None, config_folder=None):
    """新建批次（可选带初始项）；重名抛 ValueError（批次名=档案名，必须唯一）。"""
    name = str(name).strip() or "未命名批次"
    with _lock:
        if get_batch_by_name(name, load_batches(config_folder=config_folder)) is not None:
            raise ValueError(f"批次「{name}」已存在")
        batch = default_batch(name)
        if items:
            batch["items"] = [{"task": str(i.get("task", "")), "profile": str(i.get("profile", "")),
                               "interval": item_interval(i.get("interval"))}
                              for i in items if isinstance(i, dict)]
        mutate_batches(lambda data: data["batches"].append(batch), config_folder)
        return batch


def copy_batch(batch_id, name, config_folder=None):
    """按原顺序复制批次。名称已存在时抛 ValueError，源不存在时返回 None。"""
    with _lock:
        source = get_batch(batch_id, load_batches(config_folder=config_folder))
        if source is None:
            return None
        return add_batch(str(name).strip() or f"{source['name']} 副本", source["items"], config_folder)


def rename_batch(batch_id, name, config_folder=None):
    """重命名批次；重名抛 ValueError（批次名=档案名，必须唯一），空白名忽略。"""
    name = str(name).strip()
    if not name:
        return
    with _lock:
        data = load_batches(config_folder=config_folder)
        batch = get_batch(batch_id, data)
        if batch is None or batch["name"] == name:
            return
        if get_batch_by_name(name, data) is not None:
            raise ValueError(f"批次「{name}」已存在")
        mutate_batches(lambda d: _rename_in(d, batch_id, name), config_folder)


def _rename_in(data, batch_id, name):
    for batch in data["batches"]:
        if batch["id"] == batch_id:
            batch["name"] = name


def delete_batch(batch_id, config_folder=None):
    """删除批次；全删光则重建空的「默认批次」。"""

    def _apply(data):
        data["batches"] = [b for b in data["batches"] if b.get("id") != batch_id]
        if not data["batches"]:
            data["batches"] = [default_batch()]

    mutate_batches(_apply, config_folder)


def set_items(batch_id, items, config_folder=None):
    """整体替换批次项（顺序即执行顺序）——面板拖拽/编辑后的统一落盘入口。"""
    clean = [{"task": str(i.get("task", "")), "profile": str(i.get("profile", "")),
              "interval": item_interval(i.get("interval"))}
             for i in items if isinstance(i, dict) and str(i.get("task", "")).strip()]

    def _apply(data):
        batch = get_batch(batch_id, data)
        if batch is not None:
            batch["items"] = clean

    mutate_batches(_apply, config_folder)


def find_batch_problems(items, config_folder=None, batch_name=None):
    """校验批次项引用，返回问题描述列表（空 = 全部有效，可以直接启动）。

    任务不在任务表、任务为空、配置档案已被删除都会被列出——引擎启动前与面板
    「运行此批次」前共用本函数，避免档案被删后拿任务当前配置蒙头跑。档案存在性
    经 task_profiles.profile_store 解析（批次项引用「一键多任务」时档案=另一套
    批次名）。batch_name 传被校验批次自己的名字，用于拦截「批次引用自身」的
    直接自环；间接互套环由引擎执行链查重拦截（见 BatchRunnerTask.run）。
    """
    from src.globals import TASK_MAP
    from src.task_profiles import is_batch_profile_task, profile_store
    folder = config_folder or Config.config_folder or "configs"
    own_name = str(batch_name or "").strip()
    problems = []
    for index, item in enumerate(items, start=1):
        name = str(item.get("task", "") or "").strip()
        if not name:
            problems.append(f"第{index}项：空任务")
            continue
        if name not in TASK_MAP:
            problems.append(f"第{index}项 {name}：不在任务表里")
            continue
        profile = str(item.get("profile") or "").strip()
        if profile and profile not in profile_store(name, folder).list():
            problems.append(f"第{index}项 {name}：档案「{profile}」不存在")
        elif own_name and is_batch_profile_task(name) and profile == own_name:
            problems.append(f"第{index}项 {name}：引用了批次「{own_name}」自身，会无限套娃")
    return problems
