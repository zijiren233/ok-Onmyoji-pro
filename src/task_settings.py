"""任务设置的显示条件，与执行配置及档案存储独立。"""

from ok.core.config_schema import normalize_config_keys


def show_when(config_type, key, *watched_keys, condition):
    """该行须同时满足原生 sub_configs 和 condition。watched_keys 更改时刷新表单。"""
    config_type[key] = {**config_type.get(key, {}), "show_when": (watched_keys, condition)}


def order_settings(default_config, *keys):
    """按人类阅读顺序重排任务设置项（任务 __init__ 末尾调用）。

    基类链先插入通用键、任务体后插自己的键，任务专属参数因此总是排在通用参数之后；
    本助手把 keys 中的键按给定顺序整体前移（核心选择在最上，开关跟着它的条件项），
    未列出的键保持原相对顺序排在后面。keys 里不存在的键直接跳过：同一基类的排序
    会在不同子类实例上执行，子类可能已按自身语义裁掉部分通用键（如次数/时限）。
    注意：只影响显示顺序，配置值与校验不受影响（框架加载时按 default 顺序重建字典）。"""
    tail = [key for key in default_config if key not in set(keys)]
    reordered = {key: default_config[key] for key in (*keys, *tail) if key in default_config}
    default_config.clear()
    default_config.update(reordered)


def configure_preset_settings(config_type, enable_key="Preset Enable"):
    """通用预设：开启后填写队名，指定队伍后可按分组和翻页上限搜索。
    enable_key：预设开关的持久化键，缺省共享「预设换队」键；仅套御魂不换队的
    玩法（真蛇）传自有键以获得独立显示名（Bondling Explore 前缀同款做法）。"""
    config_type[enable_key] = {"sub_configs": {True: ["Team Name", "Group Name", "翻页上限"]}}

    def has_team(config):
        return bool(str(config.get("Team Name") or "").strip())

    for key in ("Group Name", "翻页上限"):
        show_when(config_type, key, "Team Name", condition=has_team)


def configure_active_hours(config_type):
    def has_limit(config):
        try:
            return float(config.get("Daily Active Hours", 0)) > 0
        except (TypeError, ValueError):
            return False

    config_type["Daily Active Hours"] = {"min": 0, "max": 24}
    config_type["Long Rest Minutes"] = {"min": 0, "max": 1440}
    show_when(config_type, "Long Rest Minutes", "Daily Active Hours", condition=has_limit)


def settings_visibility(config, config_type):
    """编译父子关系，返回按 config 当前值判断某项是否显示的函数。"""
    types = config_type or {}
    parents = {}
    for parent, spec in types.items():
        rules = spec.get("sub_configs") if isinstance(spec, dict) else None
        if not isinstance(rules, dict):
            continue
        for choice, keys in rules.items():
            for key in normalize_config_keys(keys):
                parents.setdefault(key, {}).setdefault(parent, []).append(choice)

    def visible(key, path=()):
        if key in path:
            return False
        spec = types.get(key)
        if isinstance(spec, dict):
            if spec.get("hidden") or ("show_when" in spec and not spec["show_when"][1](config)):
                return False
        for parent, choices in parents.get(key, {}).items():
            value = config.get(parent)
            values = value if isinstance(value, list) else [value]
            if not any(v in choices for v in values):
                return False
            if not visible(parent, (*path, key)):
                return False
        return True

    return visible
