"""配置文件的原子写入和旧版记录 ID 修复。"""

import json
import os
import tempfile


BONDLING_TASK_NAME = "战斗-契灵之境"


def migrate_bondling_summon(data):
    """保留旧配置在空槽时的召唤、探查与停止行为。"""
    if "Stone Enable" not in data and "Search Enable" not in data:
        return False
    stone = data.pop("Stone Enable", False) is True
    search = data.pop("Search Enable", True) is not False
    modes = {
        (True, True): "优先召唤再探查",
        (True, False): "鸣契石召唤",
        (False, True): "探查",
        (False, False): "直接结束",
    }
    data.setdefault("Summon Mode", modes[stone, search])
    data.setdefault("Buy Summon Stone", False)
    return True


def write_json_atomic(path, data):
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=os.path.basename(path) + ".", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def repair_ids(records, prefix):
    """旧配置缺少 ID 或有重号时，同一份文件每次读取都得到相同的替代 ID。"""
    for record in records:
        value = record.get("id")
        record["id"] = str(value).strip() if type(value) in (str, int) and value else ""
    reserved = {record.get("id") for record in records if record.get("id")}
    seen = set()
    counter = 0
    for record in records:
        original = record.get("id")
        if not original or original in seen:
            while True:
                counter += 1
                replacement = f"{prefix}-legacy-{counter}"
                if replacement not in reserved:
                    break
            record["id"] = replacement
        seen.add(record["id"])
