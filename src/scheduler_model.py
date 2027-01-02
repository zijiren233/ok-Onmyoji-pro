"""计划任务数据层：cron 解析/计算/中文描述 + schedule.json 存取。

需求隔离的唯一数据源：执行引擎（src/tasks/ScheduledTasksRunner.py）、编辑面板
（src/ui/ScheduleTab.py）与验证项共用本层，时间语义只在这里定义一次。

cron 口径（标准 5 段：分 时 日 月 周）：
- 支持 ``*``、单一值、逗号列表、区间 ``a-b``、步进 ``*/n`` 与 ``a-b/n``；
- 周字段 1-7 = 周一~周日，0/7 = 周日（对用户统一展示 1-7 口径，内部把 0 归一为 7）；
- 「日」「周」同时受限时按 POSIX/Vixie cron 语义取并集（任一命中即触发）；
- 到期语义：next_run 已过 → 补跑一次，随后推进到下一个未来时刻（不叠加补跑）。

存储：``configs/schedule.json``，结构 ``{"version": 2, "plans": [{"id", "name",
"rows": [...]}, ...], "active_id"}``。方案=一整套计划行；同一时刻只有一套
「生效方案」（active_id），引擎只执行生效方案的行，切换方案时启用行的
next_run 一律从当前时间重算（不补跑陈旧排期）。
引擎与面板在同一进程中使用同一把锁，修改时重读文件并原子替换。
读取缓存按文件 ID、修改时间和大小判断是否有效。
"""

import os
import re
import threading
import uuid
from datetime import date, datetime, time as dtime, timedelta

from ok import Logger
from ok.util.config import Config
from src.config_store import repair_ids, write_json_atomic

logger = Logger.get_logger(__name__)

SCHEDULE_VERSION = 2

# 周字段数字 → 中文名（下标 1-7 对应周一~周日）
WEEKDAY_NAMES = ("", "周一", "周二", "周三", "周四", "周五", "周六", "周日")

_FIELD_RANGES = ((0, 59), (0, 23), (1, 31), (1, 12), (1, 7))
_FIELD_PART_RE = re.compile(r"^(\*|\d+)(?:-(\d+))?(?:/(\d+))?$")


# ==================== cron 解析与校验 ====================

def _parse_field(expr, index):
    """解析单个 cron 字段为排序去重后的合法值集合；非法返回 None。"""
    lo, hi = _FIELD_RANGES[index]
    values = set()
    for part in str(expr).strip().split(","):
        m = _FIELD_PART_RE.match(part.strip())
        if not m:
            return None
        start_s, end_s, step_s = m.groups()
        if start_s == "*":
            if end_s is not None:
                return None
            start, end = lo, hi
        else:
            start = int(start_s)
            end = int(end_s) if end_s else start
            if index == 4 and start > 0 and end == 0:
                end = 7   # 兼容已有的 5-0（周五到周日）等写法
        minimum = 0 if index == 4 else lo
        if not (minimum <= start <= end <= hi):
            return None
        step = int(step_s) if step_s else 1
        if step < 1:
            return None
        values.update(range(start, end + 1, step))
    if index == 4 and 0 in values:
        values.remove(0)
        values.add(7)
    return sorted(values) or None


def parse_cron(expr):
    """解析 5 段 cron → (分, 时, 日, 月, 周) 各自的合法值集合；非法返回 None。"""
    parts = str(expr).strip().split()
    if len(parts) != 5:
        return None
    fields = []
    for i, part in enumerate(parts):
        values = _parse_field(part, i)
        if values is None:
            return None
        fields.append(values)
    return tuple(fields)


def validate_cron(expr):
    """校验 cron 表达式；合法返回 None，非法返回中文错误信息。"""
    if not str(expr).strip():
        return "计划不能为空"
    parts = str(expr).strip().split()
    if len(parts) != 5:
        return "需要 5 段：分 时 日 月 周（例如 30 8 * * 1,5）"
    names = ("分钟", "小时", "日", "月", "周")
    for i, part in enumerate(parts):
        if _parse_field(part, i) is None:
            lo, hi = _FIELD_RANGES[i]
            return f"第 {i + 1} 段（{names[i]}，允许 {lo}-{hi}）不合法：{part}"
    return None


def _is_star(values, index):
    lo, hi = _FIELD_RANGES[index]
    return len(values) == hi - lo + 1


def cron_next(expr, after=None):
    """返回严格晚于 after 的下一个触发时刻；表达式非法或 5 年内无触发返回 None。"""
    fields = parse_cron(expr)
    if fields is None:
        return None
    minutes, hours, doms, months, dows = fields
    dom_star, dow_star = _is_star(doms, 2), _is_star(dows, 4)
    base = (after or datetime.now()).replace(second=0, microsecond=0) + timedelta(minutes=1)
    day = base.date()
    limit = date(day.year + 5, 1, 1)
    while day < limit:
        month_ok = day.month in months
        day_ok = dom_star and dow_star
        if not day_ok:
            hit_dom = (not dom_star) and day.day in doms
            hit_dow = (not dow_star) and day.isoweekday() in dows
            day_ok = hit_dom or hit_dow          # POSIX：日/周同时受限取并集
        if month_ok and day_ok:
            for h in hours:
                if h < base.hour:
                    continue
                for m in minutes:
                    if h == base.hour and m < base.minute:
                        continue
                    return datetime.combine(day, dtime(h, m))
        day += timedelta(days=1)
        base = datetime.combine(day, dtime(0, 0))  # 换天后从 00:00 起找
    return None


def cron_preview(expr, count=5, after=None):
    """从 after 之后连续 count 个触发时刻；非法表达式返回空表。"""
    out = []
    cur = after or datetime.now()
    for _ in range(count):
        nxt = cron_next(expr, cur)
        if nxt is None:
            break
        out.append(nxt)
        cur = nxt
    return out


def cron_describe(expr):
    """cron → 中文可读描述（构造器生成的常见形态都有自然语言；复杂形态给摘要）。"""
    fields = parse_cron(expr)
    if fields is None:
        return "无效计划"
    minutes, hours, doms, months, dows = fields
    dom_star, dow_star = _is_star(doms, 2), _is_star(dows, 4)
    month_star = _is_star(months, 3)

    def hm(hs, ms):
        if len(hs) == 1 and len(ms) == 1:
            return f"{hs[0]:02d}:{ms[0]:02d}"
        return None

    # 每 N 分钟（*/n 且其余全 *）
    if _is_star(hours, 1) and dom_star and dow_star and month_star and len(minutes) > 1:
        steps = {minutes[i + 1] - minutes[i] for i in range(len(minutes) - 1)}
        if minutes[0] == 0 and len(steps) == 1:
            return f"每 {steps.pop()} 分钟"
    # 每小时第 m 分
    if _is_star(hours, 1) and len(minutes) == 1 and dom_star and dow_star and month_star:
        return f"每小时第 {minutes[0]} 分"
    # 每天 / 每周 X / 每月 D 日 / 指定月份
    hm_s = hm(hours, minutes)
    prefix = "" if month_star else "、".join(f"{m}月" for m in months)
    if hm_s:
        if dom_star and dow_star:
            return f"{prefix}每天 {hm_s}"
        if dom_star and not dow_star:
            return f"{prefix}每周{'、'.join(WEEKDAY_NAMES[d] for d in dows)} {hm_s}"
        if dow_star and not dom_star:
            return f"{prefix}每月 {','.join(str(d) for d in doms)} 日 {hm_s}"
    return f"自定义计划（{' '.join(str(expr).split())}）"


# ==================== 时间显示 ====================

def fmt_time(dt):
    """格式化为 YYYY.M.D H:MM，未排期时返回空字符串。"""
    return f"{dt.year}.{dt.month}.{dt.day} {dt.hour}:{dt.minute:02d}" if dt is not None else ""


def parse_time(s):
    """ "YYYY.M.D HH:MM" → datetime；失败返回 None。"""
    try:
        date_part, time_part = str(s).strip().split()
        y, m, d = [int(x) for x in date_part.split(".")]
        h, mi = [int(x) for x in time_part.split(":")]
        return datetime(y, m, d, h, mi)
    except (ValueError, IndexError):
        return None


# ==================== schedule.json 存取 ====================

# GUI 主线程与引擎线程共写同一文件：全部读写/缓存操作串在同一把进程内锁上，
# 防止「读-改-写」交错造成丢更新；写盘用临时文件 + os.replace 原子替换，
# 读方永远不会看到截断到一半的文件（多开实例各自目录，不存在跨进程写）。
_lock = threading.RLock()
# 按文件路径索引的读缓存：同进程多实例各自读写不同目录的 schedule.json，互不挤兑
_read_cache = {}  # path -> {"sig": ..., "data": ...}


def schedule_file(config_folder=None):
    """延迟读取 Config.config_folder，确保多开子目录 configs/instance_N 生效。"""
    return os.path.join(config_folder or Config.config_folder or "configs", "schedule.json")


_STORED_ROW_DEFAULTS = {
    "id": "", "task": "", "remark": "", "enabled": False, "cron": "",
    "priority": 20, "profile": "", "last_run": "", "next_run": "",
    "last_status": "", "last_message": "",
}


def default_row():
    return {**_STORED_ROW_DEFAULTS, "id": f"r{uuid.uuid4().hex[:10]}", "cron": "0 8 * * *"}


def _new_plan_id():
    return f"p{uuid.uuid4().hex[:10]}"


def default_plan(name="默认方案"):
    return {"id": _new_plan_id(), "name": name, "rows": []}


def _normalize(raw):
    """任意历史/损坏数据 → 合法 v2 结构：plans 非空、active_id 有效、行 id 全库唯一、任务名迁移。"""
    from src.globals import migrate_legacy_task_names
    if isinstance(raw, dict) and isinstance(raw.get("plans"), list):
        plans = raw["plans"]
    else:
        # v1（单 rows 列表）→ 原样包成单个默认方案
        rows = raw.get("rows", []) if isinstance(raw, dict) else []
        plans = [{"id": "", "name": "默认方案",
                  "rows": rows if isinstance(rows, list) else []}]
    clean = []
    for plan in plans:
        if not isinstance(plan, dict):
            continue
        stored_rows = plan.get("rows")
        rows = []
        for stored_row in stored_rows if isinstance(stored_rows, list) else []:
            if not isinstance(stored_row, dict):
                continue
            # 旧行缺少排期时保持未排期；08:00 仅用于界面新建行。
            row = stored_row.copy()
            try:
                row["priority"] = int(row["priority"]) if type(row.get("priority")) in (str, float, int) else 20
            except (ValueError, OverflowError):
                row["priority"] = 20
            for key, default in _STORED_ROW_DEFAULTS.items():
                if type(row.get(key)) is not type(default):
                    row[key] = default
            migrated_task = migrate_legacy_task_names(row["task"])
            row["task"] = migrated_task if isinstance(migrated_task, str) else ""
            row["id"] = stored_row.get("id")
            rows.append(row)
        clean.append({"id": plan.get("id"),
                      "name": str(plan.get("name") or "未命名方案"),
                      "rows": rows})
    if not clean:
        clean = [{"id": "", "name": "默认方案", "rows": []}]
    repair_ids(clean, "p")
    repair_ids([row for plan in clean for row in plan["rows"]], "r")
    active = str(raw.get("active_id", "")).strip() if isinstance(raw, dict) else ""
    if active not in {p["id"] for p in clean}:
        active = clean[0]["id"]
    return {"version": SCHEDULE_VERSION, "plans": clean, "active_id": active}


def load_schedule(use_cache=True, config_folder=None, bootstrap=True):
    """读取调度数据并归一为 v2 结构；文件缺失/损坏返回含空默认方案的全新表。

    bootstrap=False 供纯读路径（备份导出/依赖校验/只读验证项）使用：文件缺失时
    只在内存 fabricate 不落盘，避免无文件的目标目录被顺带创建 schedule.json。
    """
    path = schedule_file(config_folder)
    with _lock:
        try:
            st = os.stat(path)
            # inode 参与签名：os.replace 原子替换后 inode 必变，规避 NTFS 同时钟周期
            # 等长写入时 (mtime, size) 不变导致读到旧缓存
            sig = (st.st_ino, st.st_mtime_ns, st.st_size)
            cached = _read_cache.get(path)
            if use_cache and cached is not None and cached["sig"] == sig \
                    and cached["data"] is not None:
                return cached["data"]
            with open(path, "r", encoding="utf-8") as f:
                import json
                data = _normalize(json.load(f))
            if use_cache:
                _read_cache[path] = {"sig": sig, "data": data}
            return data
        except FileNotFoundError:
            data = _normalize(None)
            if not bootstrap:
                return data
            return save_schedule(data, config_folder)
        except (OSError, ValueError):
            # json.JSONDecodeError 是 ValueError 子类，一并兜住；读失败只影响本次读取，
            # 写侧（mutate_*）会另做解析校验，绝不把读失败当空表写回覆盖原文件
            if use_cache:
                _read_cache.pop(path, None)
            return _normalize(None)


def save_schedule(data, config_folder=None):
    path = schedule_file(config_folder)
    with _lock:
        data = _normalize(data)
        write_json_atomic(path, data)
        _read_cache.pop(path, None)
    return data


def _load_for_mutate(config_folder=None):
    """mutate 专用读取：已存在文件解析失败时抛错，阻止「空表写回」销毁用户数据。"""
    path = schedule_file(config_folder)
    try:
        with open(path, "r", encoding="utf-8") as f:
            import json
            return _normalize(json.load(f))
    except FileNotFoundError:
        return _normalize(None)
    except ValueError as e:
        raise RuntimeError(f"schedule.json 解析失败，已阻止覆盖写入（请检查文件或手工备份）：{e}") from e


def active_plan(data=None, config_folder=None):
    """当前生效方案（active_id 失效时退回第一个方案）。"""
    data = data if data is not None else load_schedule(config_folder=config_folder)
    for plan in data["plans"]:
        if plan["id"] == data["active_id"]:
            return plan
    return data["plans"][0]


def plan_rows(data=None, config_folder=None):
    """生效方案的全部行——引擎与面板共同的行来源。"""
    return active_plan(data, config_folder=config_folder)["rows"]


def mutate_schedule(mutator, config_folder=None):
    """「重读盘 → 修改整表 → 写回」的最外层封装；mutator(data) 就地改结构。

    已存在文件解析失败时抛 RuntimeError（不写回），防止并发半写/损坏被空表覆盖。
    """
    with _lock:
        data = _load_for_mutate(config_folder)
        mutator(data)
        return save_schedule(data, config_folder)


def mutate_rows(mutator, config_folder=None):
    """对生效方案的行做「重读盘 → 修改 → 写回」；mutator(rows) 就地改行。"""

    def _apply(data):
        mutator(active_plan(data)["rows"])

    return mutate_schedule(_apply, config_folder)


def update_row_in_plan(plan_id, row_id, patch, *, expected=None, running_since=None,
                       config_folder=None):
    """领取行时核对当前方案与快照。写回结果时核对该次运行的开始时间和状态。"""
    updated = False

    def _apply(data):
        nonlocal updated
        if expected is not None and data["active_id"] != plan_id:
            return
        plan = next((p for p in data["plans"] if p.get("id") == plan_id), None)
        if plan is None:
            return
        for row in plan["rows"]:
            if row.get("id") == row_id and (expected is None or row == expected):
                if running_since is not None and (row["last_status"] != "running" or row["last_run"] != running_since):
                    return
                row.update({key: patch[key] for key in _STORED_ROW_DEFAULTS if key in patch})
                updated = True
                return

    mutate_schedule(_apply, config_folder)
    return updated


# ==================== 方案操作 ====================

def add_plan(name, rows=None, config_folder=None):
    """新建方案（可选带初始行）；不改变当前生效方案，返回新方案。"""
    plan = default_plan(str(name).strip() or "未命名方案")
    if rows:
        plan["rows"] = [dict(r) for r in rows]
    mutate_schedule(lambda data: data["plans"].append(plan), config_folder)
    return plan


def copy_plan(plan_id, name, config_folder=None):
    """复制方案：行运行状态清零、行 id 重新生成，返回新方案（源不存在返回 None）。"""
    source = next((p for p in load_schedule(config_folder=config_folder)["plans"] if p.get("id") == plan_id), None)
    if source is None:
        return None
    plan = default_plan(str(name).strip() or f"{source['name']} 副本")
    for row in source["rows"]:
        new_row = dict(row)
        new_row["id"] = default_row()["id"]        # 行 id 全库唯一，复制必须重发
        for key in ("last_run", "next_run", "last_status", "last_message"):
            new_row[key] = ""                      # 副本不继承排期/结果，启用行等切换时重算
        plan["rows"].append(new_row)
    mutate_schedule(lambda data: data["plans"].append(plan), config_folder)
    return plan


def rename_plan(plan_id, name, config_folder=None):
    """重命名方案（空白名忽略）。"""

    def _apply(data):
        for plan in data["plans"]:
            if plan["id"] == plan_id and str(name).strip():
                plan["name"] = str(name).strip()

    mutate_schedule(_apply, config_folder)


def delete_plan(plan_id, config_folder=None):
    """删除方案；删的是生效方案则顺延激活第一个，全删光则重建空的「默认方案」。

    顺延激活与手动切换同一语义：新生效方案启用行的 next_run 从现在重算——
    否则陈旧过期排期会在激活瞬间补跑成风暴、空排期副本则永远不触发。
    """
    now = datetime.now()

    def _apply(data):
        data["plans"] = [p for p in data["plans"] if p.get("id") != plan_id]
        if not data["plans"]:
            data["plans"] = [default_plan()]
        if data["active_id"] not in {p["id"] for p in data["plans"]}:
            data["active_id"] = data["plans"][0]["id"]
            _recompute_active_rows(data, now)

    mutate_schedule(_apply, config_folder)


def _recompute_active_rows(data, now):
    """生效方案启用行的 next_run 从 now 重算（切方案/顺延激活共用的语义）。"""
    for row in active_plan(data)["rows"]:
        if row.get("enabled"):
            row["next_run"] = fmt_time(compute_next_run(row, now))


def set_active_plan(plan_id, config_folder=None):
    """切换生效方案；该方案启用行的 next_run 一律从现在重算（不补跑陈旧排期）。"""
    now = datetime.now()

    def _apply(data):
        data["active_id"] = plan_id
        _recompute_active_rows(data, now)

    mutate_schedule(_apply, config_folder)


# ==================== 行操作（作用于生效方案） ====================

def add_row(row, config_folder=None):
    """向生效方案追加一行（自动补默认字段与全库唯一 id）。"""
    merged = default_row()
    merged.update({k: v for k, v in row.items() if k in merged})
    existing = {r.get("id")
                for plan in load_schedule(use_cache=False, config_folder=config_folder)["plans"]
                for r in plan.get("rows", []) if isinstance(r, dict)}
    while merged["id"] in existing:            # 时间戳 id 曾碰撞（毫秒级批量添加），防重名行互串
        merged["id"] = f"r{uuid.uuid4().hex[:10]}"
    mutate_rows(lambda rows: rows.append(merged), config_folder)
    return merged


def update_row(row_id, patch, config_folder=None):
    """按 id 更新生效方案里的一行字段；返回是否命中。"""

    def _apply(rows):
        for row in rows:
            if isinstance(row, dict) and row.get("id") == row_id:
                for k, v in patch.items():
                    if k in _STORED_ROW_DEFAULTS:
                        row[k] = v
                return True
        return False

    data = mutate_rows(_apply, config_folder)
    return any(r.get("id") == row_id for r in active_plan(data)["rows"])


def delete_row(row_id, config_folder=None):
    """按 id 删行；id 已不存在（确认弹窗期间行被删/切方案）时静默无事发生。"""

    def _apply(rows):
        rows[:] = [r for r in rows if not (isinstance(r, dict) and r.get("id") == row_id)]

    mutate_rows(_apply, config_folder)


def run_now(row_id=None, config_folder=None):
    """把生效方案的一行（或全部启用行）拨到立刻到期：next_run 置为上一分钟。"""
    now = datetime.now() - timedelta(minutes=1)
    stamp = fmt_time(now)

    def _apply(rows):
        for row in rows:
            if not isinstance(row, dict) or not row.get("enabled"):
                continue
            if row_id is None or row.get("id") == row_id:
                row["next_run"] = stamp

    mutate_rows(_apply, config_folder)


def compute_next_run(row, after=None):
    """按行的 cron 重算 next_run；cron 非法或 5 年内永不触发时返回 None。

    返回 None 时调用方必须把行「停摆」（next_run 置空），绝不能退化成
    「+1 分钟」——那会让引擎每分钟无限执行（旧实现的真 bug）。
    """
    return cron_next(row.get("cron", ""), after or datetime.now())


# ==================== 时间线展开（面板「今日/本周」视图） ====================

def _day_matches(fields, day):
    """某日期是否命中 cron 的 日/月/周 约束（「日」「周」同限按 POSIX 取并集）。"""
    _minutes, _hours, doms, months, dows = fields
    if day.month not in months:
        return False
    dom_star, dow_star = _is_star(doms, 2), _is_star(dows, 4)
    if dom_star and dow_star:
        return True
    hit_dom = (not dom_star) and day.day in doms
    hit_dow = (not dow_star) and day.isoweekday() in dows
    return hit_dom or hit_dow


def expand_day(rows, day, max_per_row=200):
    """把启用行在某天的全部触发时刻展开为按时间排序的 [(datetime, row)]。

    高频行（如 */1 分钟）用 max_per_row 截断，防止时间线视图被单行刷爆。
    """
    out = []
    for row in rows:
        if not isinstance(row, dict) or not row.get("enabled") or not row.get("task"):
            continue
        fields = parse_cron(row.get("cron", ""))
        if fields is None or not _day_matches(fields, day):
            continue
        minutes, hours = fields[0], fields[1]
        count = 0
        for h in hours:
            for m in minutes:
                out.append((datetime.combine(day, dtime(h, m)), row))
                count += 1
                if count >= max_per_row:
                    break
            if count >= max_per_row:
                break
    out.sort(key=lambda pair: pair[0])
    return out


def daily_rows(rows, week_dates):
    """按声明顺序返回在所给日期每天都有触发的启用行。"""
    days = tuple(week_dates or ())
    if not days:
        return []
    daily = []
    for row in rows:
        if not isinstance(row, dict) or not row.get("enabled") or not row.get("task"):
            continue
        fields = parse_cron(row.get("cron", ""))
        if fields and all(_day_matches(fields, day) for day in days):
            daily.append(row)
    return daily
