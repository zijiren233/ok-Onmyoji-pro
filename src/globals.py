import json
import os
import re

from PySide6.QtCore import QObject

from ok import Logger
from src.config_store import BONDLING_TASK_NAME, migrate_bondling_summon, write_json_atomic
from src.tasks import abyss_order

logger = Logger.get_logger(__name__)

# ── 可编排任务注册表 ──
# TASK_MAP 驱动两处编排入口：「计划任务」面板（src/ui/ScheduleTab.py 的调度行）与
# 计划任务引擎（src/tasks/ScheduledTasksRunner.py）。键名必须与任务的 self.name
# 完全一致，否则按名查表落空。
# 注意：并非所有 onetime 任务都收录于此——有意排除的：斗技（需先手动设置上阵顺序）、
# 悬赏/觉醒/英杰（onetime 专用任务，未纳入无人值守调度）、工具型任务（重启游戏/
# 自动登录/自动恢复）；新增可编排任务在下方同时补 import 与表项。
from src.tasks.DailyTask import DailyTask
from src.tasks.ExplorationTask import ExplorationTask
from src.tasks.ShardChallengeTask import ShardChallengeTask
from src.tasks.DelegationTask import DelegationTask
from src.tasks.SoulZonesTask import SoulZonesTask
from src.tasks.SougenbiTask import SougenbiTask
from src.tasks.AreaBossTask import AreaBossTask
from src.tasks.RealmRaidTask import RealmRaidTask
from src.tasks.ExploreRaidLoopTask import ExploreRaidLoopTask
from src.tasks.GameEventsBattleTask import GameEventsBattleTask
from src.tasks.UtilizeTask import UtilizeTask
from src.tasks.OrchidsTask import OrchidsTask
from src.tasks.ExperienceYoukaiTask import ExperienceYoukaiTask
from src.tasks.GoldYoukaiTask import GoldYoukaiTask
from src.tasks.SecretTask import SecretTask
from src.tasks.UberBossTask import UberBossTask
from src.tasks.HuntTask import HuntTask
from src.tasks.GateTask import GateTask
from src.tasks.AbyssShadowsTask import (AbyssShadowsTask, migrate_low_hp_skips, migrate_score_modes,
                                        migrate_target_selection)
from src.tasks.GoryouRealmTask import GoryouRealmTask
from src.tasks.BondlingTask import BondlingTask
from src.tasks.TrueOrochiTask import TrueOrochiTask
from src.tasks.CourtyardAffairTask import CourtyardAffairTask
from src.tasks.MailTask import MailTask
from src.tasks.SekijiTask import SekijiTask
from src.tasks.NianBeastTask import NianBeastTask
from src.tasks.YoukiSealTask import YoukiSealTask
from src.tasks.BanquetTask import BanquetTask

TASK_MAP = {
    "日常-签到": DailyTask,
    "日常-庭院事务": CourtyardAffairTask,
    "日常-邮件领取": MailTask,
    "日常-同心之兰": OrchidsTask,
    "日常-式神委派": DelegationTask,
    "日常-寄养": UtilizeTask,
    "日常-战斗-地域鬼王": AreaBossTask,
    "日常-战斗-个人、寮突破": RealmRaidTask,
    "日常-战斗-经验妖怪": ExperienceYoukaiTask,
    "日常-战斗-金币妖怪": GoldYoukaiTask,
    "日常-年兽": NianBeastTask,
    "日常-寮内-狩猎战": HuntTask,
    "日常-寮内-阴界之门": GateTask,
    "日常-寮内-狭间暗域": AbyssShadowsTask,
    "日常-寮内-宴会": BanquetTask,
    "战斗-八岐大蛇": SoulZonesTask,
    "战斗-业原火": SougenbiTask,
    "战斗-困难二十八": ExplorationTask,
    "战斗-式神碎片": ShardChallengeTask,
    "战斗-困28突破循环": ExploreRaidLoopTask,
    "战斗-御灵": GoryouRealmTask,
    "战斗-契灵之境": BondlingTask,
    "战斗-石距": SekijiTask,
    "战斗-妖气封印": YoukiSealTask,
    "周常-秘闻竞速": SecretTask,
    "周常-战斗-真八岐大蛇": TrueOrochiTask,
    "活动-战斗-当期爬塔": GameEventsBattleTask,
    "活动-战斗-超鬼王": UberBossTask,
}

# 「一键多任务」引擎本身也是可编排任务：调度行「任务=一键多任务 + 档案=批次名」
# 定时跑指定批次、批次项套另一套批次，全靠它在表里（批次即其配置档案，见
# task_profiles.profile_store）。导入必须在 TASK_MAP 定义之后——BatchRunnerTask
# 在函数内反向 import TASK_MAP（避免部分初始化环）。
from src.tasks.BatchRunnerTask import BatchRunnerTask
TASK_MAP["一键多任务"] = BatchRunnerTask

ALL_TASK_NAMES = list(TASK_MAP.keys())

# 旧键兼容：用户已存的计划任务行/配置档案里引用过旧任务名（任务更名后旧名仍需可解析）。
# 改名映射统一维护；别名保证 TASK_MAP.get(name) 新旧两键都能解析到同一任务；别名不进
# ALL_TASK_NAMES，调度下拉只显示规范键，落盘由 migrate_legacy_task_names 统一改写。
_TASK_NAME_RENAMES = {
    "日常-战斗-个人突破": "日常-战斗-个人、寮突破",
    "战斗-魂土": "战斗-八岐大蛇",   # 任务更名：覆盖八岐大蛇第10~13层（拾层/悲鸣/神罚/虚无）
}
# 已移除的任务名：迁移时从配置数据里剔除，避免调度面板残留无法执行的行
_REMOVED_TASK_NAMES = ("日常-逢魔之时",)
for _legacy_name, _new_name in _TASK_NAME_RENAMES.items():
    TASK_MAP.setdefault(_legacy_name, TASK_MAP[_new_name])


def migrate_legacy_task_names(value):
    """递归清理配置数据里的任务名：旧任务名改写为规范名、已移除的任务名剔除。

    返回新对象，不改传入值。「计划任务」面板的调度行与保存文件都按 TASK_MAP
    规范名校验，不迁移的话旧键行会在下一次保存时被静默丢掉，已移除任务的
    残留行则会因查表落空而无法执行。
    """
    if value in _REMOVED_TASK_NAMES:
        return None
    if isinstance(value, str) and value in _TASK_NAME_RENAMES:
        return _TASK_NAME_RENAMES[value]
    if isinstance(value, dict):
        cleaned = {}
        for k, v in value.items():
            if k in _REMOVED_TASK_NAMES:
                continue
            nk = _TASK_NAME_RENAMES.get(k, k)
            # 新旧键共存时以新键为准，直接丢弃旧键避免覆盖新键值
            if nk != k and nk in value:
                continue
            cleaned[nk] = migrate_legacy_task_names(v)
        return cleaned
    if isinstance(value, list):
        # 票数等按位置读取的设置允许重复；只合并任务名迁移产生的重名。
        result = []
        seen_tasks = set()
        for v in value:
            if isinstance(v, str) and v in _REMOVED_TASK_NAMES:
                continue
            migrated = migrate_legacy_task_names(v)
            if isinstance(migrated, str) and migrated in TASK_MAP:
                if migrated in seen_tasks:
                    continue
                seen_tasks.add(migrated)
            result.append(migrated)
        return result
    return value


# ── 任务配置文件迁移（打包字符串 → 独立键） ──
# 旧版把"开关,下限,上限"这类多个语义塞进一个逗号字符串，现已拆成各自独立、
# 类型专一的配置项。框架加载 Config 时会把不在 default 里的键静默裁掉并回写，
# 所以这里只负责"有价值的旧值转换"（能算出对应新值的），纯作废的旧键直接删除。

# 拆分后已被新键取代、无需保留旧值的键
_REMOVED_CONFIG_KEYS = (
    "Preset Team", "Preset Group", "Lock Team Enable",  # 序号换队方案整体下线，只保留名字方案
    "OrochiMoans", "OrochiJudgement", "OrochiNothingness",  # 魂土改为按副本填专用队伍名
    "古迹演武预设", "刹那试炼预设",     # 活动爬塔改为按阶段填专用队伍名
    "RealmRaid_Team", "RyouToppa_Team",  # 从未声明过的幽灵键，读取恒为空
    "ApMode", "GeneralClimb", "IsOcr", "GeneralTickets",  # 活动爬塔改版下线两段式（罪狱试炼单副本）
    "Relic Team", "Instant Team",      # 活动爬塔改版：预设合并为通用 Group Name/Team Name
    "Team Entry", "Team Mode",         # 组队入口定版：建队一律走大厅、匹配并入 UserStatus
)
_HUMANIZE_RE = re.compile(r'^\s*([01])\s*,\s*(\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)\s*$')


def _migrate_task_config(data, filename, *, is_profile=False):
    """就地迁移单个任务配置 dict；返回是否有改动。"""
    changed = False
    if filename == "BondlingTask.json" and not is_profile:
        changed = migrate_bondling_summon(data)
    elif filename == "AbyssShadowsTask.json" and not is_profile:
        changed = abyss_order.migrate_orders(data)
        changed |= abyss_order.repair_order_types(data, logger.warning)
    if filename == "AbyssShadowsTask.json":
        # 狭间旧全局《低血量延后》拆成三类各自的阈值（旧发布默认跟随改「自动」，
        # 配置档案同改），旧全局《成绩模式》拆成三类各自的模式；两者迁移后旧键移除。
        # 首轮选怪旧默认《按卡位》跟随改为《区内优先高血量》
        changed |= migrate_low_hp_skips(data)
        changed |= migrate_score_modes(data)
        changed |= migrate_target_selection(data)
    humanize = data.get("Humanize")
    if isinstance(humanize, str):
        m = _HUMANIZE_RE.match(humanize)
        del data["Humanize"]
        changed = True
        if m:
            # 新键是整数配置，框架会重置类型不符的旧值，这里直接取整
            data.setdefault("Humanize Enable", bool(int(m.group(1))))
            data.setdefault("Humanize Min", round(float(m.group(2))))
            data.setdefault("Humanize Max", round(float(m.group(3))))
    for key in _REMOVED_CONFIG_KEYS:
        if key in data:
            del data[key]
            changed = True
    tickets = data.get("ApTickets")
    if isinstance(tickets, str):
        # 超鬼王的 6 段票数字符串 → 整数列表（列表编辑器）；活动爬塔的同名键是 int，不动
        del data["ApTickets"]
        changed = True
        parsed = []
        for part in tickets.split(","):
            try:
                parsed.append(max(0, int(part.strip())))
            except ValueError:
                parsed.append(0)
        data.setdefault("Ap Tickets", (parsed + [0] * 6)[:6])
    return changed


def migrate_packed_task_configs(configs_dir, *, include_instances=True):
    """把 configs 目录（含多开实例子目录）下任务配置 JSON 的旧版打包键迁移为独立键。

    幂等：没有旧键的文件原样跳过、不回写；单文件损坏时跳过并记日志，不阻断启动。
    返回迁移的文件数。
    """
    migrated = 0
    if not os.path.isdir(configs_dir) or _is_reparse_point(configs_dir):
        return 0
    for root, dirs, files in os.walk(configs_dir):
        if not include_instances and os.path.relpath(root, configs_dir) == ".":
            dirs[:] = [name for name in dirs if name == "task_profiles"]
        dirs[:] = [name for name in dirs if not _is_reparse_point(os.path.join(root, name))]
        parts = os.path.relpath(root, configs_dir).split(os.sep)
        is_profile = "task_profiles" in parts
        bondling_profiles = parts[-2:] == ["task_profiles", BONDLING_TASK_NAME]
        for name in files:
            if not name.endswith(".json"):
                continue
            path = os.path.join(root, name)
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, json.JSONDecodeError, UnicodeDecodeError) as e:
                logger.warning(f"任务配置读取失败（跳过迁移）：{path}: {e}")
                continue
            if not isinstance(data, dict):
                continue
            try:
                changed = _migrate_task_config(data, name, is_profile=is_profile)
                if bondling_profiles:
                    changed |= migrate_bondling_summon(data)
                if changed:
                    write_json_atomic(path, data)
                    migrated += 1
                    logger.info(f"任务配置迁移：{path}")
            except (OSError, TypeError, ValueError, OverflowError) as e:
                logger.warning(f"任务配置迁移失败（跳过）：{path}: {e}")
    if migrated:
        logger.info(f"打包字符串配置迁移完成，共更新 {migrated} 个文件")
    return migrated


# 已下线的全局配置文件（文件名 → 发布时的缺省内容）：全局「角色信息」随多开改为按名字
# 管理一并下线（账本一窗口一份，不再按角色名区分）。只清从未改过的那一份；填过值的
# 文件是使用者自己的数据，原样保留。
_RETIRED_GLOBAL_CONFIGS = {
    "角色信息.json": {"角色": ""},
}


def _is_reparse_point(path):
    """目录是不是链接（junction/符号链接/挂载点）：st_file_attributes 的 REPARSE 位，
    非 Windows 平台没有这个属性恒为否。"""
    try:
        st = os.stat(path, follow_symlinks=False)
    except OSError:
        return True                         # 读不动的目录按不可碰处理
    return bool(getattr(st, 'st_file_attributes', 0) & 0x400)   # FILE_ATTRIBUTE_REPARSE_POINT


def remove_retired_global_configs(configs_dir, *, include_instances=True):
    """删除已下线且从未改过的全局配置文件。

    全局配置只会落在配置目录根（configs 与各实例 configs/instance_N 的根），不会进
    task_profiles 等子目录——只直查这两层，绝不误伤更深处的使用者文件。
    链接目录（junction 等）整目录跳过：删/读会写穿到链接目标，清理绝不该摸到配置
    目录树外面去。
    幂等：文件不在或内容被改过都原样跳过；读不了的文件跳过并记日志，不阻断启动。
    返回删除的文件数。
    """
    removed = 0
    if not os.path.isdir(configs_dir):
        return 0
    from src.instances import list_instances     # 延迟导入：实例目录名单（含 configs 根）
    folders = [i.path for i in list_instances(configs_dir)] if include_instances else [configs_dir]
    for folder in folders:
        if _is_reparse_point(folder):
            logger.warning(f"实例目录是链接（junction/符号链接），跳过其中的下线配置清理：{folder}")
            continue
        for name, default in _RETIRED_GLOBAL_CONFIGS.items():
            path = os.path.join(folder, name)
            if not os.path.isfile(path):
                continue
            try:
                with open(path, encoding="utf-8") as f:
                    untouched = json.load(f) == default
                # 文件关掉再删：Windows 不许删除被占用的文件
                if untouched:
                    os.remove(path)
                    removed += 1
            except (OSError, ValueError) as e:
                logger.warning(f"已下线配置清理失败（跳过）：{path}: {e}")
    if removed:
        logger.info(f"已下线的全局配置清理完成，共删除 {removed} 个文件")
    return removed


class Globals(QObject):

    def __init__(self, exit_event):
        # exit_event 为框架按 config['my_class'] 反射构造时的契约参数（本实现未消费）
        super().__init__()
        self.logged_in = False       # 是否已进入游戏
        self.onetime_failed = False  # 手动任务运行失败（「自动恢复」TriggerTask 消费；默认关闭）
        self.schedule_failed = False # 调度触发的任务失败（「自动恢复」TriggerTask 消费；默认关闭）
        self.failed_task = ""        # 最近失败的任务名
        self.fail_count = {}         # {任务名: 连续失败次数}
        self.pending_tasks = []      # 待续跑的任务列表（「自动恢复」TriggerTask 消费；默认关闭）
        self.home_ui = 2             # 庭院皮肤：1=旧皮肤，2=新皮肤（默认）
