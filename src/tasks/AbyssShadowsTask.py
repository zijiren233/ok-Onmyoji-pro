import re
import time

from ok import TaskDisabledException

from src.task_settings import configure_preset_settings, order_settings, show_when
from src.tasks import abyss_guide, abyss_order
from src.tasks.abyss_ledger import AbyssLedger
from src.tasks.stop_navigation import default_return_action, queue_return_home
from src.tasks.abyss_vision import bar_max_hp, hp_base, hp_fill_ratio, region_label_selected, report_card_hp, seal_binary
from src.tasks.BaseBattleTask import BaseBattleTask
from src.tasks.battle_readings import ConsecutiveThreshold, read_battle_score

_TITLE_RE = re.compile('暗域')
_SELECT_TITLE_RE = re.compile('^狭间暗域$')
_SELECT_RE = re.compile('狭间暗域')
_BOOK_PROGRESS_RE = re.compile(r'^(?:100|[0-9]{1,2})\s*[%％]$')
_OPEN_PROMPT = r'是否消耗[0-9]+寮勋章开启狭间暗域[·・•.。]?'   # 带捕获组=任意难度；拼难度字面量=仅该难度
_OPEN_PROMPT_RE = re.compile(_OPEN_PROMPT + '([易普难极])')
_REPORT_BTN_RE = re.compile('^战报$')
_OK_RE = re.compile('^确定$')
_CANCEL_RE = re.compile('^取消$')
_ASSEMBLY_RE = re.compile('集结中')
_ASSEMBLY_TIMER_RE = re.compile(r'集结中\s*([0-9]{1,2})\s*[:：]\s*([0-5][0-9])')
_FINISH_RE = re.compile('挑战结束')
_ATTACK_TIMER_RE = re.compile(r'(?:^|\s)进攻中\s*([0-9]{2})\s*[:：]\s*([0-5][0-9])(?:\s|$)')
_REPORT_ANCHOR_RE = re.compile('怪物分布')
_TYPE_TAG_RE = re.compile('精英|副将|首领')
_GO_RE = re.compile('^前往$|^挑战$')
_REWARD_LEFT_RE = re.compile(r'奖励剩余(\d+)/(\d+)')
_SETTLE_RE = re.compile('本次伤害|刷新最高成绩')
_NO_REWARD_RE = re.compile('无法获得奖励')
_CHALLENGE_BTN_RE = re.compile('^挑战$')
_CHALLENGE_NOTICE_RE = re.compile(r'频繁点击|挑战阶段已.{0,2}束')
_GOTO_RE = re.compile('是否前往(.+?)挑战该怪物')
# 血量保留小数，避开「同名怪物血量减少50%」。
_HP_PCT_RE = re.compile(r'([0-9]{1,3}\.[0-9]{1,2})\s*[%％]')
_REGION_DONE_ZH = {'egg': '红蛋，奖励未领', 'sealed': '已封印，奖励已领'}

def _assembly_seconds_left(texts):
    """顶栏「集结中 02:25」的剩余秒数；集结提示在而倒计时读不出时返回 None。"""
    timer = _ASSEMBLY_TIMER_RE.search(texts)
    return int(timer.group(1)) * 60 + int(timer.group(2)) if timer else None

def _pending_active(pending):
    return bool(pending and 'started' in pending and 'expires' in pending
                and pending['started'] <= int(time.time()) <= pending['expires'])

def _tier_estimates(bounds, multiplier):
    return [bounds[0], *(round(points / 10_000 * multiplier) * 10_000 for points in bounds[1:])]

def _damage_text(points):
    return f'{points // 10_000} 万' if points >= 10_000 and points % 10_000 == 0 else f'{points:,} 点'

def _tier_lines(bounds):
    return '、'.join(f'{i} 档 {_damage_text(points)}' for i, points in enumerate(bounds, 1))

def _bounded_integer(raw, maximum):
    try:
        number = int(str(raw).strip())
    except ValueError:
        return None
    if number >= 0 and (maximum is None or number <= maximum):
        return number
    return None

# 三类怪各自的《成绩模式》键与可选值。旧版是全局《成绩模式》单键（Score Mode），
# 由 migrate_score_modes 迁移成每类一个模式。
MODE_OPTIONS = ("奖励挡位", "自定义成绩", "摸一下", "限时打满", "打死为止")
MODE_KEYS = {'elite': 'Elite Mode', 'general': 'General Mode', 'boss': 'Boss Mode'}
TIER_KEYS = {'elite': 'Elite Tier', 'general': 'General Tier', 'boss': 'Boss Tier'}
SCORE_KEYS = {'elite': 'Elite Score', 'general': 'General Score', 'boss': 'Boss Score'}
TARGET_OPTIONS = ('按卡位', '区内优先高血量', '跨区优先高血量')
# 三类各自的《低血量延后》阈值键：下拉选「自动」（按模式推导）或手动百分比（0=关闭）。
# 旧版是全局单键（Low HP Skip），由 migrate_low_hp_skips 迁移。
LOW_HP_KEYS = {'elite': 'Elite Low HP Skip', 'general': 'General Low HP Skip', 'boss': 'Boss Low HP Skip'}
LOW_HP_SKIP_OPTIONS = ["自动"] + [str(value) for value in range(0, 101, 5)]
# 自动阈值的固定档：摸一下只需打出 1 点，仅把低于 10%、几乎撑不到出手的怪留到扫完
# 顺手处理；限时打满没有成绩目标可依，沿用原全局默认 40%（打死为止不延后，
# 见 _auto_low_hp_threshold）。
LOW_HP_TAP_SKIP_DEFAULT = 10
LOW_HP_TIMED_SKIP_DEFAULT = 40
# 旧全局《低血量延后》发布过的默认值：迁移时视为「没自定义过」，跟随改为自动。
LEGACY_LOW_HP_DEFAULTS = (30, 40)

def _type_mode(config, card_type):
    """配置字典里该类型的成绩模式；未设置或非法值按「奖励挡位」处理。"""
    mode = config.get(MODE_KEYS[card_type])
    return mode if mode in MODE_OPTIONS else "奖励挡位"

def _after_round_stages(config):
    """按三类各自的模式和「打满一轮后」设置求阶段二步骤。

    三类都设为「摸一下」时拿完名额即收工。回打只补设为奖励挡位或自定义成绩的
    类型，剩下的都是限时/打死类时回打步骤按帮打执行。
    """
    modes = [_type_mode(config, t) for t in MODE_KEYS]
    after = config.get("After Round")
    if after == "退出" or all(mode == "摸一下" for mode in modes):
        return ()
    targeted = any(mode in ("奖励挡位", "自定义成绩") for mode in modes)
    if after == "帮打":
        return ("help",)
    if after in ("回打达标", "回打达标后帮打"):
        if not targeted:
            return ("help",)
        return ("refight", "help") if after == "回打达标后帮打" else ("refight",)
    return ()

def migrate_score_modes(data):
    """旧版全局《成绩模式》迁移为三类各自的模式；返回是否有改动。

    旧键取值套用到精英/副将/首领三个新键（档位、成绩键原样保留），随后移除旧键。
    幂等：旧键不在时不动作，不覆盖迁移后各自改过的模式。
    """
    legacy = data.get("Score Mode")
    if legacy not in MODE_OPTIONS:
        return False
    for key in MODE_KEYS.values():
        data[key] = legacy
    del data["Score Mode"]
    return True

def migrate_low_hp_skips(data):
    """旧版全局《低血量延后》迁移为三类各自的阈值；返回是否有改动。

    仍是旧发布默认值（30/40）的存档跟随改为「自动」——每类按自己的模式和目标推导
    更合理的阈值；自定义过的数值就近取 5% 档保留为手动值，0=关闭原样保留。
    幂等：旧键不在时不动作。
    """
    if "Low HP Skip" not in data:
        return False
    number = _bounded_integer(data.pop("Low HP Skip"), 100)
    if number is None or number in LEGACY_LOW_HP_DEFAULTS:
        value = "自动"
    else:
        value = str(min(100, max(0, int(round(number / 5) * 5))))
    for key in LOW_HP_KEYS.values():
        data[key] = value
    return True

def migrate_target_selection(data):
    """旧默认《按卡位》跟随改为《区内优先高血量》；返回是否有改动。

    首轮选怪默认从不读血量改为区内按战报血量选怪（残血延后本就依赖血量读数）；
    显式改过选怪方式的存档不动。《按卡位》仍是可选值，想回到确定性卡位顺序可手动选回。
    """
    if data.get("Target Selection") != TARGET_OPTIONS[0]:
        return False
    data["Target Selection"] = TARGET_OPTIONS[1]
    return True

def _type_low_hp_threshold(config, card_type):
    """配置字典里该类型的延后阈值（%）：手动值或自动推导，非法值按自动。"""
    text = str(config.get(LOW_HP_KEYS[card_type]) or "自动").strip()
    if text != "自动":
        number = _bounded_integer(text, 100)
        if number is not None:
            return number
    return AbyssShadowsTask._auto_low_hp_threshold(config, card_type)

def _tier_tables(damage, rewards, type_zh, extreme, defaults):
    rows = []
    for key, zh in type_zh.items():
        reference = damage[key]
        extreme_targets = _tier_estimates(reference, extreme)
        rows.append([zh])
        for i, (gold, soul, draws) in enumerate(rewards[key]):
            rows.append([f'{i + 1}档', _damage_text(reference[i]), _damage_text(extreme_targets[i]),
                         str(gold), str(soul), str(draws)])
    target = '、'.join(f"{zh} {defaults[key][:-1]} 档" for key, zh in type_zh.items())
    return [{
        'title': '单只怪物的成绩目标与参考奖励',
        'columns': ['档位', '难·成绩', '极·估算目标', '金币', '御魂', '随机奖励次数'],
        'rows': rows,
        'note': '「难」列采用玩家提供的难模式奖励表。「普」「易」按「难」的 66%、33% 估算。'
                '「极」列按双倍血量场次估算，其中精英 874 万、副将 1682 万可拿两次随机奖励。各难度的首档目标均为 1 点。'
                f'默认选择{target}。本寮血量升高后，可按实得奖励调整自定义成绩。',
    }]


class AbyssShadowsTask(BaseBattleTask):
    """按个人奖励名额和成绩目标调度各暗域的挑战。"""

    TEAM_SESSION = True
    _auto_checked = False

    README = abyss_guide.README
    FLOW_CHART = abyss_guide.FLOW_CHART

    # 寮神社与活动选择页
    BOARD_CARD_BOX = (0.0, 0.42, 1.0, 0.95)        # 神社排期板「狭间暗域」卡标题 @(0.598,0.688)
    SELECT_TITLE_BOX = (0.03, 0.01, 0.30, 0.10)    # 选择页标题「狭间暗域」@(0.168,0.05)
    OPEN_BTN_BOX = (0.85, 0.82, 0.97, 0.93)        # 未开启态右下菱形「开启」@(0.911,0.874)
    BOOK_PROGRESS_BOX = (0.10, 0.445, 0.94, 0.624)  # 开启后四本书上各有进度百分比
    DIFF_MENU_BOX = (0.48, 0.50, 0.56, 0.903)      # 展开时纵向排列的四档难度
    # 点击难度徽章中心打开选择面板。
    DIFF_ARROW_POINT = (0.565, 0.933)
    DIFF_POINTS = {'易': (0.517, 0.570), '普': (0.517, 0.659),
                   '难': (0.516, 0.760), '极': (0.522, 0.853)}
    # 四书册点击点（中心；实测）
    BOOK_POINTS = {'神龙暗域': (0.194, 0.395), '孔雀暗域': (0.424, 0.327),
                   '白藏主暗域': (0.653, 0.373), '黑豹暗域': (0.909, 0.342)}

    # ---- 暗域场景（实测）----
    SCENE_TITLE_BOX = (0.35, 0.01, 0.65, 0.09)     # 场景标题「神龙暗域」@(0.5,0.044)
    STATUS_BOX = (0.38, 0.075, 0.65, 0.14)         # 「集结中 02:25」/「挑战结束 00:36」@(0.51,0.106)
    BTN_REPORT_BOX = (0.90, 0.54, 1.0, 0.64)       # 右缘「战报」圆钮 @(0.954,0.588)；OCR 框下段在响应区外，落点锁框内上段

    # ---- 战报「怪物分布」（实测）----
    REPORT_ANCHOR_BOX = (0.20, 0.19, 0.42, 0.28)   # 「怪物分布」@(0.305,0.236)
    SIDE_POINTS = {'神龙暗域': (0.124, 0.311), '孔雀暗域': (0.125, 0.496),
                   '白藏主暗域': (0.128, 0.679), '黑豹暗域': (0.129, 0.866)}
    # 红蛋会轻微摆动，保留颜色后仍可区别于四个暗域的头像。
    REGION_ICON_BOXES = {'神龙暗域': (0.075, 0.136, 0.182, 0.335),
                         '孔雀暗域': (0.069, 0.335, 0.181, 0.519),
                         '白藏主暗域': (0.078, 0.519, 0.183, 0.705),
                         '黑豹暗域': (0.079, 0.705, 0.184, 0.896)}
    REGION_DONE_TEMPLATES = {'Abyss_Region_Sealed': ('sealed', 0.7), 'Abyss_Red_Egg': ('egg', 0.48)}
    # 搜索框覆盖印章，点击点位于怪物卡片中央。
    CARDS = [
        {'idx': 0, 'type': 'elite', 'box': (0.345, 0.585, 0.415, 0.688), 'click': (0.368, 0.635)},
        {'idx': 1, 'type': 'elite', 'box': (0.535, 0.585, 0.605, 0.688), 'click': (0.557, 0.635)},
        {'idx': 2, 'type': 'elite', 'box': (0.725, 0.585, 0.795, 0.688), 'click': (0.747, 0.635)},
        {'idx': 3, 'type': 'general', 'box': (0.403, 0.397, 0.478, 0.507), 'click': (0.432, 0.451)},
        {'idx': 4, 'type': 'general', 'box': (0.650, 0.397, 0.725, 0.507), 'click': (0.687, 0.451)},
        {'idx': 5, 'type': 'boss', 'box': (0.528, 0.202, 0.600, 0.325), 'click': (0.561, 0.262)},
    ]
    SEAL_THRESHOLD = 0.7

    # ---- 怪物页（实测）----
    CHALLENGE_NOTICE_BOX = (0.406, 0.285, 0.605, 0.380)
    TYPE_TAG_BOX = (0.29, 0.19, 0.37, 0.29)        # 精英/副将/首领竖签 @(0.330,0.242)（OCR 可读）
    GO_BOX = (0.84, 0.81, 0.97, 0.95)              # 菱形「前往」@(0.906,0.875)/「挑战」@(0.904,0.874)
    REWARD_LEFT_BOX = (0.80, 0.915, 0.96, 0.965)   # 「奖励剩余6/6」@(0.890,0.939)
    # 覆盖完整血量文字，避开上方的同名怪物提示。
    HP_BOX = (0.30, 0.722, 0.70, 0.778)
    # 两个相邻标签容易被 OCR 合并，仅裁取「队伍预设」。
    PRESET_LABEL_BOX = (0.665, 0.91, 0.785, 0.985)
    PRESET_ENTRY_POINT = (0.722, 0.895)            # 「队伍预设」图标中心（标签只做可见性校验）
    PANEL_GROUP_BOX = (0.435, 0.30, 0.515, 0.80)   # 面板左分组列（默认分组@(0.474,0.335)…分组7@0.756）
    PANEL_NAME_BOX = (0.52, 0.28, 0.84, 0.76)      # 队伍卡片列（葛叶土@(0.596,0.322)…）
    PANEL_GO_BOX = (0.62, 0.73, 0.74, 0.83)        # 面板「出战」@(0.679,0.78)
    LOCK_BOX = (0.855, 0.690, 0.925, 0.775)

    # 红叉才会关闭覆盖在场景上的弹窗。
    MONSTER_CLOSE_BOX = (0.74, 0.10, 0.85, 0.22)  # 怪物页红叉 @(0.796,0.158)（五帧 0.988-0.991）
    REPORT_CLOSE_BOX = (0.86, 0.10, 0.97, 0.22)   # 战报页红叉 @(0.914,0.158)（四帧 0.890-0.896）
    REWARD_CLOSE_BOX = (0.85, 0.13, 0.925, 0.245)

    # ---- 战斗内/结算（实测）----
    SCORE_BOX = (0.04, 0.10, 0.31, 0.225)          # 当前成绩及其下方的数字
    # 框比场景标题宽，避免把血量斜杠裁读成数字。
    BOSS_HP_BOX = (0.25, 0.0, 0.75, 0.10)
    SETTLE_BOX = (0.25, 0.50, 0.55, 0.62)          # 结算「本次伤害」@(0.361,0.557)
    DAMAGE_BOX = (0.25, 0.50, 0.73, 0.72)          # 结算标签和本次伤害数字
    # 狭间胜利横幅为异版式（Battle_Success 模板实测 MISS 0.343），结算识别走上面 OCR 锚

    # ---- 弹窗（「确定」用基类通用 POPUP_OK_BOX）----
    POPUP_CANCEL_BOX = (0.34, 0.55, 0.48, 0.66)
    POPUP_TEXT_BOX = (0.30, 0.36, 0.72, 0.52)      # 弹窗正文（跨域前往/零奖励/开启确认）
    # 「本次活动不再提醒」勾选框中心。
    NO_REMEMBER_POINT = (0.436, 0.504)
    # 奖励弹窗点底部空白关闭，避开下层战报的暗域条目。
    GAIN_TAP_RECT = (0.45, 0.88, 0.75, 0.97)

    # 个人奖励配额（官方口径：按「只」计；怪物页「奖励剩余 6/6、4/4、2/2」实测印证）
    QUOTA = {'elite': 6, 'general': 4, 'boss': 2}
    # 玩家提供的难模式奖励表，按游戏内伤害点数记。
    TIER_DAMAGE = {
        'elite': (1, 4_370_000, 17_480_000, 30_580_000, 61_160_000),
        'general': (1, 1_690_000, 8_410_000, 33_610_000, 58_800_000, 109_210_000),
        'boss': (1, 2_900_000, 14_610_000, 43_810_000, 73_010_000, 175_210_000),
    }
    TIER_REWARDS = {         # 金币、御魂、随机奖励次数
        'elite': ((2000, 2, 1), (4000, 4, 2), (6000, 6, 2), (8000, 8, 2), (10000, 10, 3)),
        'general': ((2000, 2, 1), (3000, 2, 1), (6000, 4, 2), (9000, 6, 2), (12000, 8, 3),
                    (15000, 10, 3)),
        'boss': ((2000, 2, 2), (5000, 2, 2), (10000, 4, 2), (15000, 6, 3), (20000, 8, 3),
                 (25000, 10, 3)),
    }
    # 固定的成绩目标估值。「极」参考双倍血量场次的玩家攻略。
    TIER_ESTIMATE_SCALE = {'极': 2.0, '难': 1.0, '普': 0.66, '易': 0.33}
    TYPE_ZH = abyss_order.TYPE_ZH
    TIER_KEYS = TIER_KEYS
    SCORE_KEYS = SCORE_KEYS
    LOW_HP_KEYS = LOW_HP_KEYS
    TARGET_OPTIONS = TARGET_OPTIONS
    # 三个默认档位在原表中均有两次随机奖励。
    DEFAULT_TIERS = {'elite': '2档', 'general': '3档', 'boss': '3档'}
    # 「流程」页签的奖励档位表（与上面的档位数据、默认档位同源，见 _tier_tables）
    FLOW_TABLES = _tier_tables(TIER_DAMAGE, TIER_REWARDS, TYPE_ZH, TIER_ESTIMATE_SCALE['极'], DEFAULT_TIERS)
    DEFAULT_REGION_ORDER = abyss_order.DEFAULT_REGION_ORDER
    DEFAULT_TYPE_ORDER = abyss_order.DEFAULT_TYPE_ORDER
    AFTER_ROUND_OPTIONS = ['退出', '回打达标', '帮打', '回打达标后帮打']
    LOW_HP_TACTICS = ['延后补打', '摸一下']  # 首项是旧配置值，界面显示「补打」。
    DEFAULT_CROSS_REGION_HP = 80
    ASSEMBLY_WAIT = 240                             # 集结期兜底上限（官方 3 分钟 + 余量）
    ASSEMBLY_LEAD = 10    # 集结倒计时连续两拍读到剩这么多秒就先进场：开战报、换队、走图都要时间
    ASSEMBLY_MARGIN = 3   # 倒计时读数有舍入和识别延迟，读数归零后再等这么久才点「挑战」
    # 提前进场的那一场点了「挑战」没反应：集结可能比倒计时读数晚结束，过这么久再重点一次
    GATED_RETRY_WAIT = 15
    STALL_GIVEUP = 3                                # 同一只怪连续未读到正分的场数上限
    # 活动结束时正在进行的挑战也会结算，只需预留进场和首轮出手时间。
    CHALLENGE_SECS = 30 * 60
    WALK_TIMEOUT = 12   # 跨区走图+转场后详情页重开：实测 8s 会误判超时（白藏主跨区首领），加到 12s
    POPUP_POLL = 0.1    # 等弹窗按钮连续两帧稳定时的新帧轮询间隔
    POPUP_FRAMES = 2    # 弹窗正文+按钮连续几张新帧读到才点（展开动画中单帧可读但按钮未注册点击）
    POPUP_SETTLE = 3.0  # 等按钮稳定的上限（正文先消失即提前结束）
    FIGHT_RESERVE = 45                              # 开新场所需剩余秒数（进场导航 10-30s + 首轮出手）
    ENDING_SLACK = 60                               # 收尾窗口=截止前 FIGHT_RESERVE+本值，其内进场失败按收工

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = abyss_order.TASK_NAME
        # 游戏侧「奖励剩余」读出 0 的类型本轮整类跳过（游戏权威，防空打无奖励怪）
        self._type_exhausted = set()
        # 个人账本（_hunt_loop 入口按需从磁盘载入当日的那一份）
        self._ledger = AbyssLedger()
        self._ledger_fresh = False     # 本任务刚开启活动：账本从空起步
        self._reopen = False           # 名额被按游戏侧重建：回头补一轮
        self._finish = False           # 顶栏「挑战结束」
        self._deadline = None
        self._timer_seen = False
        self._assembly_ends = None     # 提前进场时记下集结结束的时刻，第一场「挑战」前等它
        self._regions = list(self.BOOK_POINTS)
        self._order_cache = {}
        self._fought_run = set()       # 本次运行已打过的怪（账本身份作废时仍可防止同一只重复占名额）
        self._skip_keys = set()        # 两连判死拉黑的卡
        self._dead_strikes = {}
        self._ghost_g = {}             # 名额重建时游戏侧已用数（识别「重建后空打」）
        self._ghost_miss = {}
        self._invalid_numbers = set()
        self.description = "按设定的成绩目标挑战狭间暗域，优先拿个人奖励。各模式见「流程」。"
        self.default_config.update({
            "Open Enable": False,
            "Difficulty": "极",
            "Elite Mode": "奖励挡位",
            "General Mode": "奖励挡位",
            "Boss Mode": "奖励挡位",
            "Elite Tier": self.DEFAULT_TIERS['elite'],
            "General Tier": self.DEFAULT_TIERS['general'],
            "Boss Tier": self.DEFAULT_TIERS['boss'],
            "Elite Score": 0,
            "General Score": 0,
            "Boss Score": 0,
            "Refight Cap": 0,
            "Tier Difficulty": "跟随挑战难度",
            "Low HP Tactic": "延后补打",
            "Elite Low HP Skip": "自动",
            "General Low HP Skip": "自动",
            "Boss Low HP Skip": "自动",
            "Challenge Order": self.DEFAULT_TYPE_ORDER,
            abyss_order.ORDER_VERSION: 1,
            "Region Order": self.DEFAULT_REGION_ORDER,
            "Target Selection": self.TARGET_OPTIONS[1],
            "Cross Region HP": self.DEFAULT_CROSS_REGION_HP,
            "After Round": "回打达标后帮打",
            "Help Target Selection": self.TARGET_OPTIONS[2],
            "Help Low HP First": False,
            "Preset Enable": False,
            "Team Name": "",
            "Group Name": "",
        })
        self.config_type.update({
            "Difficulty": {"type": "drop_down", "options": ["易", "普", "难", "极"]},
            # 每类一个模式；档位/成绩键跟随各自模式下拉显隐
            **{
                MODE_KEYS[card_type]: {
                    "type": "drop_down", "options": list(MODE_OPTIONS),
                    "sub_configs": {"奖励挡位": [self.TIER_KEYS[card_type]],
                                    "自定义成绩": [self.SCORE_KEYS[card_type]]},
                }
                for card_type in self.QUOTA
            },
            "Refight Cap": {"min": 0, "max": 99},
            "Tier Difficulty": {"type": "drop_down",
                                "options": ["跟随挑战难度", "极", "难", "普", "易"]},
            "After Round": {"type": "drop_down", "options": list(self.AFTER_ROUND_OPTIONS),
                            "sub_configs": {stage: ["Help Low HP First"]
                                            for stage in ("帮打", "回打达标后帮打", "回打达标")}},
            # 首轮跨区与帮打跨区共用《跨区开打血量》，显隐由下方 show_when 对两个下拉做 OR
            "Target Selection": {"type": "drop_down", "options": list(self.TARGET_OPTIONS)},
            "Help Target Selection": {"type": "drop_down", "options": list(self.TARGET_OPTIONS)},
            "Cross Region HP": {"min": 0, "max": 100},
            # 每类一个延后阈值：自动按该类模式推导，或手动百分比（0=关闭）
            **{
                LOW_HP_KEYS[card_type]: {"type": "drop_down", "options": list(LOW_HP_SKIP_OPTIONS)}
                for card_type in self.QUOTA
            },
            "Low HP Tactic": {"type": "drop_down", "options": list(self.LOW_HP_TACTICS)},
            # 档位下拉的档数跟随档位表数据（精英 5 档、副将/首领 6 档），不另抄一份
            **{key: {"type": "drop_down", "options": self._tier_options(t)}
               for t, key in self.TIER_KEYS.items()},
        })
        configure_preset_settings(self.config_type)
        mode_keys = tuple(MODE_KEYS.values())
        skip_keys = tuple(LOW_HP_KEYS.values())
        show_when(self.config_type, "Difficulty", "Open Enable", "Tier Difficulty", *mode_keys,
                  condition=lambda cfg: cfg.get("Open Enable") or
                  (any(_type_mode(cfg, t) == "奖励挡位" for t in MODE_KEYS)
                   and cfg.get("Tier Difficulty") == "跟随挑战难度"))
        show_when(self.config_type, "Tier Difficulty", *mode_keys,
                  condition=lambda cfg: any(_type_mode(cfg, t) == "奖励挡位" for t in MODE_KEYS))
        for key in ("Refight Cap", "After Round"):
            show_when(self.config_type, key, *mode_keys,
                      condition=lambda cfg: any(_type_mode(cfg, t) != "摸一下" for t in MODE_KEYS))
        show_when(self.config_type, "Help Target Selection", "After Round", *mode_keys,
                  condition=lambda cfg: "help" in _after_round_stages(cfg))
        # 仅《按卡位》读血量排低血量优先，其余两档本就按血量选怪
        show_when(self.config_type, "Help Low HP First", "After Round", "Help Target Selection",
                  *mode_keys,
                  condition=lambda cfg: "help" in _after_round_stages(cfg)
                  and cfg.get("Help Target Selection") == self.TARGET_OPTIONS[0])
        # 首轮跨区选怪或帮打跨区选怪任一启用时都需要《跨区开打血量》：两个父级原生
        # sub_configs 的显隐是 AND 语义，这里改用 show_when 对两下拉做 OR
        show_when(self.config_type, "Cross Region HP", "Target Selection", "Help Target Selection",
                  condition=lambda cfg: cfg.get("Target Selection") == self.TARGET_OPTIONS[2]
                  or cfg.get("Help Target Selection") == self.TARGET_OPTIONS[2])
        # 残血战术只对设为成绩目标且阈值大于 0 的类型有意义
        show_when(self.config_type, "Low HP Tactic", *skip_keys, *mode_keys,
                  condition=lambda cfg: any(_type_mode(cfg, t) in ("奖励挡位", "自定义成绩")
                                            and _type_low_hp_threshold(cfg, t) > 0 for t in MODE_KEYS))
        self.config_description.update({
            "Open Enable": "会长或副会长可代开活动。开启会消耗寮勋章，当天无法再打道馆。",
            "Difficulty": "选择代开活动的难度。奖励挡位设为「跟随挑战难度」时，也用此难度计算成绩目标。代开易、普、难、极分别消耗 300、600、900、900 寮勋章。",
            **{
                MODE_KEYS['elite']: "精英的成绩模式。「奖励挡位」达到《精英目标档位》所选档位即结算，"
                                    "「自定义成绩」达到《精英目标成绩(万)》指定伤害即结算。「摸一下」对每只有奖励"
                                    "的新怪打出 1 点伤害，精英名额拿完就不再打。「限时打满」打满单场时间，"
                                    "「打死为止」连打到击败或达《同怪连打上限》。",
                MODE_KEYS['general']: "副将的成绩模式。「奖励挡位」达到《副将目标档位》所选档位即结算，"
                                      "「自定义成绩」达到《副将目标成绩(万)》指定伤害即结算。「摸一下」对每只有奖励"
                                      "的新怪打出 1 点伤害，副将名额拿完就不再打。「限时打满」打满单场时间，"
                                      "「打死为止」连打到击败或达《同怪连打上限》。",
                MODE_KEYS['boss']: "首领的成绩模式。「奖励挡位」达到《首领目标档位》所选档位即结算，"
                                   "「自定义成绩」达到《首领目标成绩(万)》指定伤害即结算。「摸一下」对每只有奖励"
                                   "的新怪打出 1 点伤害，首领名额拿完就不再打。「限时打满」打满单场时间，"
                                   "「打死为止」连打到击败或达《同怪连打上限》。",
            },
            **{
                key: f"极难度双倍血量时，单只{self.TYPE_ZH[card_type]}的估算目标为"
                     f"{_tier_lines(_tier_estimates(self.TIER_DAMAGE[card_type], self.TIER_ESTIMATE_SCALE['极']))}。"
                     "选「不打」可跳过该类型。"
                for card_type, key in self.TIER_KEYS.items()
            },
            **{
                key: f"单只{self.TYPE_ZH[card_type]}的目标伤害（万）。填 0 跳过该类型。"
                for card_type, key in self.SCORE_KEYS.items()
            },
            "Refight Cap": "活动中同一只怪最多挑战几场。回打和帮打共用该上限，0 表示不限。",
            "Tier Difficulty": "默认采用代开设置中的挑战难度（初始为极）。参加他人开启的活动时，可在此指定实际难度。难模式使用奖励表原值，极模式按双倍血量场次估算。",
            "Low HP Tactic": "各区低于该类阈值的残血新怪留到四区扫完再处理。「摸一下」先给设为奖励挡位或自定义成绩、且阈值大于 0 的类型逐只打出 1 点占名额，再按全区剩余血量从高到低补成绩。「补打」先补已有奖励怪，再按原目标打剩余新怪。只有开启回打才补已有奖励怪。",
            **{
                LOW_HP_KEYS[card_type]: (
                    f"{self.TYPE_ZH[card_type]}的残血延后阈值。「自动」按{self.TYPE_ZH[card_type]}的成绩模式推导："
                    "奖励挡位和自定义成绩取「目标伤害 ÷ 怪物总血量」的占比，残血怪剩余血量够不到目标的先延后"
                    "（目标与血量按同一难度缩放，占比与难度无关）；摸一下只延后低于 10% 几乎必死的怪；"
                    "限时打满按 40%；打死为止不延后。手动选择百分比覆盖自动值，0 关闭延后。")
                for card_type in self.QUOTA
            },
            "Challenge Order": "1 精英、2 副将、3 首领。用英文逗号排列全部编号，每个填一次。默认 3,2,1，首轮和帮打优先首领。补成绩时优先看成绩差额或剩余血量，同等条件按此顺序。",
            "Region Order": "1 神龙、2 孔雀、3 白藏主、4 黑豹。用英文逗号排列全部编号，每个填一次。默认 1,2,3,4。",
            "Target Selection": "首轮奖励调度与低血量补扫的选怪（帮打选怪见《帮打选怪》）。同一类型中，按卡位或按战报血量选怪。《区内优先高血量》在当前暗域内选同类中血量最高的怪，不跨区跑腿；《跨区优先高血量》按区域顺序查同一类怪，达到《跨区开打血量》就停止搜索，各区均未达到时选血量最高的一只。《按卡位》按类型顺序和卡位选怪，不读战报血量。",
            "Cross Region HP": "血量达到此百分比就开打（首轮跨区选怪与帮打跨区选怪共用）。填 100 总是选血量最高的怪，填 0 选首个能读到血量的暗域。",
            "After Round": "首轮打完后可退出、补成绩或帮打。三类成绩模式都设为「摸一下」时拿完名额即收工。回打只补设为奖励挡位或自定义成绩的类型；剩下的都是限时和打死类型时，回打按帮打执行。",
            "Help Target Selection": "打完奖励后不再为了奖励的阶段（帮打，回打按帮打执行时同样适用）如何选怪。《跨区优先高血量》每场从各暗域战报中选血量最高的活怪开打，血量达到《跨区开打血量》就停止搜索——单场伤害贡献最大，为默认值；《区内优先高血量》按区域顺序先打本区血量最高的怪，打完本区再换区；《按卡位》按挑战顺序和卡位轮流，不读战报血量（可配《帮打低血量优先》先收掉残血怪）。",
            "Help Low HP First": "仅《帮打选怪=按卡位》时生效：帮打按挑战顺序选择类型，在当前暗域内先打同类中血量最低的怪，血量未知时排在同类末尾。",
            "Preset Enable": "开打前应用队伍预设并锁定阵容。换队失败会结束任务。",
            "Team Name": "填写游戏中的队伍预设名称。留空时沿用当前阵容。",
            "Group Name": "填写队伍预设所在的分组。留空时在当前分组内查找。",
        })
        self.default_config["BattleTime"] = 240
        self.config_type["BattleTime"] = {"min": 210, "max": 300}
        self.config_description["BattleTime"] = (
            "单场等待时间（秒）。任务另留 30 秒处理结算。")
        self._drop_config_keys("AttackNumber", "Time Limit",
                               "Humanize Enable", "Humanize Min", "Humanize Max")
        # 显示顺序（收口到 order_settings，替代旧的 CONFIG_ORDER 尾部拼接排序）：
        # 开关 → 每类模式及其目标参数 → 共用细节参数 → 换队预设 → 战斗等待参数（少调，沉底）
        order_settings(self.default_config,
                       "Open Enable", "Difficulty",
                       "Elite Mode", "Elite Tier", "Elite Score",
                       "General Mode", "General Tier", "General Score",
                       "Boss Mode", "Boss Tier", "Boss Score",
                       "Tier Difficulty",
                       "Elite Low HP Skip", "General Low HP Skip", "Boss Low HP Skip",
                       "Refight Cap", "Low HP Tactic",
                       "Challenge Order", "Region Order",
                       "Target Selection", "Cross Region HP", "After Round", "Help Target Selection",
                       "Help Low HP First",
                       "Preset Enable", "Team Name", "Group Name", "翻页上限",
                       "BattleTime", "Green Enable", "Evidence Shots")

    # ---- 成绩目标解析 ----
    @classmethod
    def _tier_options(cls, card_type):
        """档位下拉选项：不打 + 各档（档数跟随档位表数据，不另抄一份）。"""
        return ['不打'] + [f'{i}档' for i in range(1, len(cls.TIER_DAMAGE[card_type]) + 1)]

    @classmethod
    def _tier_bounds_for(cls, config, card_type):
        """所选难度下各档使用的成绩目标（点），读取配置字典（供自动阈值推导复用）。"""
        diff = str(config.get("Tier Difficulty") or "跟随挑战难度")
        if diff == "跟随挑战难度":
            diff = str(config.get("Difficulty") or "极")
        multiplier = cls.TIER_ESTIMATE_SCALE.get(diff, cls.TIER_ESTIMATE_SCALE['极'])
        return _tier_estimates(cls.TIER_DAMAGE[card_type], multiplier)

    def _tier_bounds(self, card_type):
        """所选难度下各档使用的成绩目标，单位为点。"""
        return self._tier_bounds_for(self.config, card_type)

    def _mode(self, card_type):
        """该类型的成绩模式。"""
        return _type_mode(self.config, card_type)

    def _tier_target(self, card_type):
        """单怪累计目标点数。0 跳过该类型，None 表示打满。"""
        mode = self._mode(card_type)
        if mode == "摸一下":
            return 1
        if mode == "限时打满" or mode == "打死为止":
            return None
        if mode == "自定义成绩":
            return self._int_config(self.SCORE_KEYS[card_type]) * 10_000
        n = self._tier_index(card_type)
        if not n:
            tier = str(self.config.get(self.TIER_KEYS[card_type]) or '不打')
            if tier != '不打':
                self.log_warning(f"{self.TYPE_ZH[card_type]}目标档位 {tier!r} 无效，跳过该类型")
            return 0
        return self._tier_bounds(card_type)[n - 1]

    @classmethod
    def _tier_index_for(cls, config, card_type):
        """挡位配置解析成档序（1 起）；不打/非法返回 0。"""
        tier = str(config.get(cls.TIER_KEYS[card_type]) or '不打').strip()
        try:
            n = int(tier[:-1]) if tier.endswith('档') else 0
        except ValueError:
            n = 0
        return n if 0 < n <= len(cls.TIER_DAMAGE[card_type]) else 0

    def _tier_index(self, card_type):
        """挡位配置解析成档序（1 起）；不打/非法返回 0。"""
        return self._tier_index_for(self.config, card_type)

    @classmethod
    def _configured_target(cls, config, card_type):
        """配置字典里该类的成绩目标（点）：奖励挡位取所选档位、自定义成绩取填写值；
        不打或非法配置返回 0。供阈值推导使用，静默解析。"""
        mode = _type_mode(config, card_type)
        if mode == "自定义成绩":
            score = _bounded_integer(config.get(cls.SCORE_KEYS[card_type]), None)
            return (score or 0) * 10_000
        if mode != "奖励挡位":
            return 0
        n = cls._tier_index_for(config, card_type)
        if not n:
            return 0
        return cls._tier_bounds_for(config, card_type)[n - 1]

    @classmethod
    def _auto_low_hp_threshold(cls, config, card_type):
        """按该类模式和成绩目标推导「低血量延后」默认阈值（%）。

        奖励挡位/自定义成绩取目标伤害对怪物总血量的占比：残血怪剩余血量够不到目标时，
        打满一场也到不了档位，留到扫完按残血战术处理（目标与血量按同一难度倍率缩放，
        占比与难度无关）。摸一下只需打出 1 点，仅延后几乎必死的怪；打死为止正好快速
        击杀残血怪占名额，不延后；限时打满没有目标可依，沿用经验默认。
        """
        mode = _type_mode(config, card_type)
        if mode == "摸一下":
            return LOW_HP_TAP_SKIP_DEFAULT
        if mode == "限时打满":
            return LOW_HP_TIMED_SKIP_DEFAULT
        if mode == "打死为止":
            return 0
        target = cls._configured_target(config, card_type)
        if target <= 0:
            return 0
        diff = str(config.get("Tier Difficulty") or "跟随挑战难度")
        if diff == "跟随挑战难度":
            diff = str(config.get("Difficulty") or "极")
        hp_max = hp_base(card_type) * cls.TIER_ESTIMATE_SCALE.get(diff, cls.TIER_ESTIMATE_SCALE['极'])
        ratio = target / hp_max
        if ratio >= 1:
            return 0
        return int(ratio * 100)

    def _fight_target(self, card_type, region_key, early_exit=True, tap=False):
        """本场需打的点数。回打扣除该怪已结算的伤害，摸一下只需打出 1 点。"""
        if not early_exit:
            return None
        if tap or self._mode(card_type) == "摸一下":
            return 1
        target = self._tier_target(card_type)
        if target is None:
            return None
        previous = self._ledger.monsters.get(region_key, {})
        return max(0, target - AbyssLedger.total(previous))

    # ---- 入口导航 ----
    def abyss_select_page(self):
        """从寮神社排期卡进入活动选择页。"""
        return self.enter_lodge_schedule_card(_SELECT_RE, self.BOARD_CARD_BOX,
                                              self._to_select_page, scroll_board=True)

    def _to_select_page(self):
        """排期卡点击 → 选择页标题复核。"""
        return self.click_entry_confirm(
            click=lambda: self.wait_click_ocr(match=_SELECT_RE,
                                              box=self.box_of_screen(*self.BOARD_CARD_BOX),
                                              raise_if_not_found=False, time_out=2, after_sleep=0.6),
            entered=lambda: bool(self.ocr(match=_SELECT_TITLE_RE,
                                          box=self.box_of_screen(*self.SELECT_TITLE_BOX))),
            window=3.0)

    # ---- 选择页状态 ----
    def select_page_state(self):
        """根据选择页的开启按钮或书册进度区分活动状态。"""
        if not self.ocr(match=_SELECT_TITLE_RE, box=self.box_of_screen(*self.SELECT_TITLE_BOX)):
            return None
        if self.ocr(match='开启', box=self.box_of_screen(*self.OPEN_BTN_BOX)):
            return 'closed'
        if self.ocr(match=_BOOK_PROGRESS_RE, box=self.box_of_screen(*self.BOOK_PROGRESS_BOX)):
            return 'open'
        return None

    def open_activity(self):
        """选择配置的难度，核对勋章消费确认后等待书册显示进度。"""
        diff = str(self.config.get("Difficulty") or '极')
        point = self.DIFF_POINTS.get(diff)
        if not point:
            self.log_warning(f"无法按配置的难度「{diff}」开启狭间暗域")
            return False
        menu_box = self.box_of_screen(*self.DIFF_MENU_BOX)
        menu = re.compile('易普难')
        if not self.ocr(match=menu, box=menu_box):
            self.click_relative(*self.DIFF_ARROW_POINT, after_sleep=0.3)
            if not self.wait_ocr(match=menu, box=menu_box, time_out=3, raise_if_not_found=False):
                self.log_warning("未能打开狭间暗域难度菜单", screenshot=True)
                return False
        self.click_relative(*point, after_sleep=0.3)
        if not self.wait_click_ocr(match='开启', box=self.box_of_screen(*self.OPEN_BTN_BOX),
                                   time_out=5, raise_if_not_found=False, after_sleep=0.3):
            self.log_warning("未找到狭间暗域开启按钮", screenshot=True)
            return False

        # 弹窗写的难度须与要开的一致（寮勋章消费确认）：仅匹配本难度的正文才会被点
        prompt = re.compile(_OPEN_PROMPT + diff)
        if not self.wait_until(lambda: prompt.search(self._popup_text()),
                               time_out=4, settle_time=0, raise_if_not_found=False):
            self.log_warning(f"无法确认本次消费将开启「{diff}」难度的狭间暗域", screenshot=True)
            return False
        # 正文与「确定」在连续两帧同帧在场才点，以正文连续两帧消失确认生效。
        # 被别的寮集体活动挡住时提示压上来、弹窗不关：不再重点，点「取消」收场。
        # 提示只停几秒，等到时见到就记下，之后一律按已收场处理，原因说明和收场不依赖它还在
        blocked = []

        def blocked_by_other_activity():
            if not blocked and self.guild_activity_busy():
                blocked.append(True)
            return bool(blocked)

        if not self._confirm_popup(prompt, what="开启", stop=blocked_by_other_activity):
            if blocked:
                self.log_warning("寮里同时还有别的集体活动在进行，狭间暗域现在开不了"
                                 "（游戏提示「同一时间只能开启一个阴阳寮集体活动」）", notify=True)
            else:
                self.log_warning("点了「确定」后开启弹窗还在，狭间暗域没有开启", screenshot=True)
            self._confirm_popup(prompt, _CANCEL_RE, what="开启")     # 弹窗留着就点「取消」收场
            return False
        if self.wait_until(lambda: self.select_page_state() == 'open', time_out=10, settle_time=0,
                           raise_if_not_found=False):
            self.log_info(f"狭间暗域已开启（{diff}）")
            return True
        self.log_warning("确认开启后未能识别暗域书册进度", screenshot=True)
        return False

    # ---- 场景 ----
    def enter_region(self, region):
        """从活动选择页点击书册，确认进入对应暗域（补点前复核仍在选择页，不盲放固定点）。"""
        def click_book():
            if not self.ocr(match=_SELECT_TITLE_RE, box=self.box_of_screen(*self.SELECT_TITLE_BOX)):
                return
            self.click_relative(*self.BOOK_POINTS[region], after_sleep=0.6)

        ok = self.click_entry_confirm(
            click=click_book,
            entered=lambda: self._current_region_name() == region, window=6.0)
        if not ok:
            self.log_warning(f"点书册没进 {region} 场景", screenshot=True)
        return ok

    def _switch_region_via_report(self, region):
        """打开指定分区的怪物列表。角色仍可在另一个暗域。"""
        if not self._open_report():
            return False
        state = None

        def selected_or_cleared():
            nonlocal state
            state = self.region_state(region)
            return state or self._report_region_selected(region)

        def click_side():
            # 补点前复核仍在战报页（「怪物分布」锚），不盲放固定点
            if not self.ocr(match=_REPORT_ANCHOR_RE, box=self.box_of_screen(*self.REPORT_ANCHOR_BOX)):
                return
            self.click_relative(*self.SIDE_POINTS[region], after_sleep=0.6)

        ok = self.click_entry_confirm(click=click_side, entered=selected_or_cleared, window=3.0)
        if ok and state:
            if self._dismiss_gain_popup() is False:
                return False
            self.log_info(f"{region} 已全部击败（{_REGION_DONE_ZH[state]}），跳过")
            return 'done'
        if ok:
            return True
        if self._open_report() and self.region_state(region):
            self.log_warning(f"{region} 的红蛋/「封」漏判，切区没进入：该区已全部打完，跳过",
                             screenshot=True)
            return 'done'
        self.log_warning(f"战报未选中{region}", screenshot=True)
        return False

    def _report_region_selected(self, region):
        return region_label_selected(self.frame, self.SIDE_POINTS[region][1])

    def _dismiss_gain_popup(self):
        """点击战报条目意外打开的奖励弹窗时，点底部空白关闭。"""
        shown = self.dismiss_reward_scroll(tap_rect=self.GAIN_TAP_RECT, what="暗域获得奖励弹窗")
        if shown:
            self.log_info("「获得奖励」弹窗（暗域奖励），点掉")
        return shown

    def _close_scene_overlay(self):
        """接续场内任务前收起区域总览、玩法说明或个人奖励页。"""
        if self._dismiss_gain_popup() is False:
            return False
        for label, area in (('点击空白处关闭', (0.39, 0.82, 0.62, 0.91)),
                            ('暗域战斗', (0.083, 0.46, 0.21, 0.54)),
                            ('领取', (0.74, 0.23, 0.86, 0.295))):
            box = self.box_of_screen(*area)
            if not self.ocr(match=label, box=box):
                continue
            if label == '领取':
                # 表头下方是可领取的奖励，关闭只能点右上角红叉。
                closed = self.wait_click_feature('Daily_New_Cancel', threshold=0.76,
                                                 box=self.box_of_screen(*self.REWARD_CLOSE_BOX),
                                                 time_out=2, raise_if_not_found=False, after_sleep=0.3)
                if not closed:
                    return False
            else:
                self.click_relative(0.50, 0.94, after_sleep=0.3)
            if not self.wait_until(lambda: not self.ocr(match=label, box=box), time_out=3,
                                   settle_time=0, raise_if_not_found=False):
                self.log_warning(f"未能关闭显示「{label}」的暗域页面", screenshot=True)
                return False
            break
        return True

    def _read_event_status(self):
        """读取顶栏，并按「进攻中」的剩余时间校正本次活动的截止时刻。"""
        hits = self.ocr(box=self.box_of_screen(*self.STATUS_BOX))
        text = ' '.join(b.name for b in (hits or []))
        timer = _ATTACK_TIMER_RE.search(text)
        if timer:
            minutes, seconds = map(int, timer.groups())
            remaining = minutes * 60 + seconds
            if remaining <= self.CHALLENGE_SECS:
                deadline = time.time() + remaining
                if not self._timer_seen or self._deadline is None or deadline < self._deadline:
                    self._deadline = deadline
                self._timer_seen = True
        return text

    def wait_assembly(self):
        """连续两帧没有集结提示才放行；倒计时连续两拍都读到剩余不超过 ASSEMBLY_LEAD 秒也放行，
        先去开战报、换队和走图，到「挑战」前再等集结结束（见 _wait_assembly_over）。
        活动已结束时返回 finish。"""
        deadline = time.time() + self.ASSEMBLY_WAIT
        texts = ''
        clear = lead = 0
        while time.time() < deadline and self.enabled:
            texts = self._read_event_status()
            if _FINISH_RE.search(texts):
                return 'finish'
            left = _assembly_seconds_left(texts) if _ASSEMBLY_RE.search(texts) else None
            if left is not None and left <= self.ASSEMBLY_LEAD:
                # 连续两拍都读到剩得不多了才放行：单拍读错（把三分零八秒读成八秒）不能就这么闯进去
                clear = 0
                lead += 1
                if lead >= 2:
                    self._assembly_ends = time.time() + left
                    self.log_info(f"集结还剩 {left} 秒，先进场挑怪、走图，到「挑战」前再等集结结束")
                    return 'ready'
            elif _ASSEMBLY_RE.search(texts):
                clear = lead = 0
            else:
                lead = 0
                clear += 1
                if clear >= 2:
                    return 'ready'
            self.sleep(2)
        if not self.enabled:
            raise TaskDisabledException()
        self.log_warning(f"集结等待超时，仍未确认可挑战（顶栏：{texts or '无识别'}）", screenshot=True)
        return 'failed'

    def _wait_assembly_over(self):
        """提前进场的那一次：「挑战」等集结结束才点。倒计时读数记在 wait_assembly 里，
        按它等到点并留出读数延迟的余量；只挡第一场挑战，之后直接放行。"""
        ends, self._assembly_ends = self._assembly_ends, None
        if ends is None:
            return
        left = ends + self.ASSEMBLY_MARGIN - time.time()
        if left > 0:
            self.log_info(f"已到「挑战」前，集结还剩约 {max(left - self.ASSEMBLY_MARGIN, 0):.0f} 秒，等集结结束再点")
            while left > 0 and self.enabled:
                self.sleep(min(1, left))
                left = ends + self.ASSEMBLY_MARGIN - time.time()
        if not self.enabled:
            raise TaskDisabledException()

    # ---- 战报 ----
    def _click_report_button(self):
        """点右缘「战报」圆钮。OCR 框从图标下缘盖到文字下缘，而游戏只响应框内上段，
        点文字下缘会穿到地图让角色走动（实测同一批落点：框内上 75% 全中、之下全空），
        因此把落点锁在框内上 1/4，散布交给 click_box 的截断正态；补点时重新识别按钮。"""
        hit = self.wait_ocr(match=_REPORT_BTN_RE, box=self.box_of_screen(*self.BTN_REPORT_BOX),
                            raise_if_not_found=False, time_out=3)
        if not hit:
            return None
        self.click_box(hit, relative_x=0.5, relative_y=0.25, after_sleep=1)
        return hit

    def _open_report(self):
        """打开战报，以「怪物分布」作为页面标题。"""
        for attempt in range(2):
            if self.click_entry_confirm(
                    click=self._click_report_button,
                    entered=lambda: bool(self.ocr(match=_REPORT_ANCHOR_RE,
                                                  box=self.box_of_screen(*self.REPORT_ANCHOR_BOX))),
                    window=4.0):
                # 奖励遮罩下仍能读到底层标题，须先关闭遮罩才能点分区或怪物。
                return self._dismiss_gain_popup() is not False
            if attempt == 0:
                # 结算关闭后的转场或残留弹窗可能吞点：先清弹窗缓一拍再补一轮
                self._dismiss_gain_popup()
                self.sleep(2)
        self.log_warning("战报页打不开（点「战报」后没看到怪物分布）", screenshot=True)
        return False

    def region_state(self, region):
        """在战报中识别已清空的暗域。返回 egg、sealed 或 None。"""
        box = self.REGION_ICON_BOXES.get(region)
        if not box:
            return None
        icon = self.box_of_screen(*box)
        for name, (state, threshold) in self.REGION_DONE_TEMPLATES.items():
            if self.find_one(name, box=icon, threshold=threshold):
                return state
        return None

    def _card_sealed(self, card):
        """用与模板相同的二值化方法识别卡片红章。"""
        hit = self.find_one('Abyss_Sealed', box=self.box_of_screen(*card['box']),
                            frame_processor=seal_binary, threshold=self.SEAL_THRESHOLD)
        return bool(hit)

    def plan_cards(self):
        """按卡位返回可挑战的怪物以及本区是否已清空。"""
        alive = []
        for card in self.CARDS:
            if not self._card_sealed(card):
                alive.append(card)
        return alive, len(alive) == 0

    def _report_card_hp(self, card):
        return report_card_hp(self.frame, card)

    # ---- 怪物页与战斗 ----
    def _monster_page_open(self):
        return bool(self.ocr(match=_TYPE_TAG_RE, box=self.box_of_screen(*self.TYPE_TAG_BOX)))

    def _close_monster_page(self):
        """点击右上红叉。左上返回箭头属于弹窗下方的场景。"""
        closed = self.click_entry_confirm(
            lambda: self.wait_click_feature('Daily_New_Cancel', threshold=0.8,
                                            box=self.box_of_screen(*self.MONSTER_CLOSE_BOX),
                                            raise_if_not_found=False, time_out=2, after_sleep=1),
            lambda: not self._monster_page_open(),
            window=2, attempts=2, poll_range=(0.4, 0.5), signal='disappear')
        if not closed:
            self.log_warning("怪物页关不上（右上红叉两次未生效）", screenshot=True)
        return closed

    def _deploy_preset_and_lock(self):
        """需要换队时，应用预设后锁定阵容。"""
        name = self._preset_swap_team()
        if name is None:
            return True
        if not self.switch_team_by_page_panel(
                name, self.config.get("Group Name") or "",
                entry_box=self.PRESET_LABEL_BOX, entry_point=self.PRESET_ENTRY_POINT,
                group_box=self.PANEL_GROUP_BOX, name_box=self.PANEL_NAME_BOX,
                go_box=self.PANEL_GO_BOX, entry_text="队伍预设"):
            self.log_warning("怪物页预设换队失败")
            return False
        if not self.Lock_team(self.LOCK_BOX, lock=True, confirm=3):
            self.log_info("队伍预设已应用，未确认阵容锁。若进入准备页，将点击准备。")
        return True

    def _read_reward_left(self):
        """返回游戏内的剩余名额和总名额。读不到时返回 None。"""
        for b in self.ocr(box=self.box_of_screen(*self.REWARD_LEFT_BOX)):
            m = _REWARD_LEFT_RE.search(b.name)
            if m:
                left, total = map(int, m.groups())
                if total > 0 and left <= total:
                    return left, total
        return None

    def fight_card(self, card, key, defer_hp=False, early_exit=True, require_reward=False, can_claim=True):
        """从战报进入怪物页并挑战。返回状态和本场伤害，延后时返回血量。
        走到怪物跟前详情页却没有重新弹出来时（实测偶发），从战报把这只怪的页面再点开一次：
        人已在跟前，这回直接是「挑战」；再打不开就按打不开跳过这一只，不按失败结束整个任务。"""
        for attempt in range(2):
            status, damage = self._fight_from_report(card, key, defer_hp=defer_hp, early_exit=early_exit,
                                                     require_reward=require_reward, can_claim=can_claim)
            if status != 'reopen':
                return status, damage
            if attempt:
                break
            self.log_info(f"{key} 到站后详情页没有重新弹出来，从战报再点开一次")
        self.log_warning(f"从战报再点开 {key} 也没能开打，本轮先跳过这一只", screenshot=True)
        self.snapshot(f"详情页未重开-{key}")
        return 'dead', None

    def _fight_from_report(self, card, key, defer_hp=False, early_exit=True, require_reward=False, can_claim=True):
        """从战报点开怪物页，核对类型、奖励名额和血量后开打。走图到站详情页没重开的返回 'reopen'。"""
        region = key.rsplit('#', 1)[0]
        for attempt in range(2):
            selected = self._switch_region_via_report(region)
            if selected == 'done' or (selected and self._card_sealed(card)):
                return 'dead', None
            if not selected:
                return 'failed', None
            self.click_relative(*card['click'], after_sleep=1.2)
            tag = self.wait_ocr(match=_TYPE_TAG_RE, box=self.box_of_screen(*self.TYPE_TAG_BOX),
                                raise_if_not_found=False, time_out=3)
            if tag:
                break
            if attempt == 0:
                self.log_info(f"卡片 {key} 点击未开怪物页，清弹窗后补点一次")
                if self._dismiss_gain_popup() is False:
                    return 'failed', None
        else:
            self.log_warning(f"卡片 {key} 两次点击未开出怪物页（类型签未读到）→ 视为已击败跳过",
                             screenshot=True)
            self.snapshot(f"判死-{key}")
            self._close_monster_page()
            return 'dead', None
        expected_type = self.TYPE_ZH[card['type']]
        if not any(expected_type in hit.name for hit in tag):
            actual_type = '/'.join(hit.name for hit in tag)
            self.log_warning(f"战报卡片类型为{expected_type}，怪物页识别为{actual_type}，停止挑战",
                             screenshot=True)
            self._close_monster_page()
            return 'failed', None
        reward = self._read_reward_left()
        threshold = self._low_hp_threshold(card['type'])
        # 延后和残血战术都要按血量判断，阈值为 0（关闭）时才免读血量
        hp = self._read_hp() if threshold > 0 else None
        if reward:
            self._note_reward_left(card['type'], reward)
            if require_reward and reward[0] == 0:
                self._ledger_save()
                return ('no_reward' if self._close_monster_page() else 'failed'), None
        if hp is not None:
            self._ledger.rec(key, card['type'])['hp'] = hp
        self.log_info(f"怪物页就位：{'/'.join(b.name for b in tag or [])} "
                      f"奖励剩余 {reward[0] if reward else '?'} "
                      f"血量 {f'{hp:g}%' if hp is not None else '?'}")
        low_hp = self._is_low_hp(hp, card['type'])
        if defer_hp and low_hp:
            self.log_info(f"{key} 血量 {hp:g}% 低于延后阈值 {threshold}%，先不打"
                          "（所有区域都没得打再回头打）")
            return ('deferred', hp) if self._close_monster_page() else ('failed', None)
        if not self._deploy_preset_and_lock():
            self._close_monster_page()
            return 'failed', None
        # 首轮补扫的新奖励怪可以先占名额。回打时按该怪已记录的伤害补差额。
        tap = (require_reward and not defer_hp and early_exit and low_hp
               and self._tap_low_hp(card['type'])
               and not self._ledger.rec(key, card['type'])['rw'])
        if tap:
            self.log_info(f"{key} 血量 {hp:g}%，本场先打出 1 点占奖励名额")
        return self._fight_from_page(card, key, early_exit=early_exit, tap=tap,
                                     require_reward=require_reward, can_claim=can_claim)

    def _read_hp(self):
        """优先读取怪物页的血量文字，读不到时计算血条填充比例。"""
        for b in self.ocr(box=self.box_of_screen(*self.HP_BOX)):
            m = _HP_PCT_RE.fullmatch(b.name.strip())
            if m and (hp := float(m.group(1))) <= 100:
                return hp
        try:
            return hp_fill_ratio(self.frame)
        except Exception:
            return None

    def _note_reward_left(self, card_type, reward):
        """名额以游戏显示为准。账本偏差时重建该类型，连续空打两次则停打。"""
        n, m = reward
        quota = self.QUOTA[card_type]
        total = m if m and m > 0 else quota
        if total != quota:
            self.log_warning(f"游戏侧{self.TYPE_ZH[card_type]}奖励名额 {m} 与内置 {quota} 不一致，"
                             f"按游戏侧 {m} 执行")
        self._ledger.set_total(card_type, total)
        if n <= 0:
            self._close_type(card_type, f"奖励剩余 0/{m}")
            return
        used = self._ledger.used(card_type)
        if n == total - used:
            self._ghost_g.pop(card_type, None)
            self._ghost_miss.pop(card_type, None)
            return
        game_used = total - n
        self.log_warning(f"{self.TYPE_ZH[card_type]}奖励剩余 {n}/{m} 与账本不符（账本已用 {used}），"
                         f"按游戏侧已用 {game_used} 重建该类型名额", screenshot=True)
        if self._ghost_g.get(card_type) == game_used:
            self._ghost_miss[card_type] = self._ghost_miss.get(card_type, 0) + 1
        else:
            self._ghost_miss.pop(card_type, None)
        self._ghost_g[card_type] = game_used
        if game_used == 0:
            # 该类型名额全部可用，旧身份占用过的卡位也可以重新领取。
            self._fought_run.difference_update(self._key(region, card) for region in self.BOOK_POINTS
                                               for card in self.CARDS if card['type'] == card_type)
        self._ledger.identity_lost(card_type, game_used)
        self._reopen = True
        self._ledger.data['p1_done'] = False
        if self._ghost_miss.get(card_type, 0) >= 2:
            self._close_type(card_type, "名额对不上号且连续空打")
        else:
            self._type_exhausted.discard(card_type)
        self._ledger_save()

    def _close_type(self, card_type, why):
        """将该类型的奖励名额标为用完。"""
        self._type_exhausted.add(card_type)
        self._ledger.close_type(card_type, self.QUOTA[card_type])
        self.log_info(f"{self.TYPE_ZH[card_type]}名额已用完（{why}），本轮不再为奖励打{self.TYPE_ZH[card_type]}")

    def _fight_from_page(self, card, region_key, early_exit=True, tap=False, require_reward=False, can_claim=True):
        """在怪物页开始挑战并返回结算状态和伤害。"""
        # 判死是低频路径：先短等一拍再下结论，防菱形钮文字 OCR 单帧抖动把活卡误拉黑
        go = self.wait_ocr(match=_GO_RE, box=self.box_of_screen(*self.GO_BOX),
                           raise_if_not_found=False, time_out=2)
        if not go:
            # 页开着但没有前往/挑战（他人刚击杀等）：按已击败处理
            self.log_info(f"怪物页无前往/挑战按钮 → 视为已击败跳过（{region_key}）")
            self.snapshot(f"判死-无按钮-{region_key}")
            self._close_monster_page()
            return 'dead', None
        button = go[0]
        entry = 'ready'
        if button.name == '前往':
            entry, button = self._await_challenge(card, region_key, require_reward, go_button=button)
            if entry == 'reopen':
                return 'reopen', None
        if entry == 'ready' or entry in ('battle', 'settlement', 'prepare'):
            # 走图途中「挑战」也可能已被点下（见 _await_challenge）：没经过 _start_challenge，
            # 本场身份同样先记下，崩溃恢复和补等结算才认得出这一场。
            target = self._fight_target(card['type'], region_key, early_exit=early_exit, tap=tap)
            self._ledger.rec(region_key, card['type'])
            started = int(time.time())
            # 单场看护和补等结算的时限。已知活动截止时，不能把下一场活动的画面认作本场。
            expires = started + max(60, self._int_config("BattleTime")) + 45
            if self._deadline is not None:
                expires = min(expires, int(self._deadline))
            self._ledger.data['pending'] = {'key': region_key, 'target': target,
                                            'started': started, 'expires': expires,
                                            'claim': can_claim and region_key not in self._fought_run}
            if self._ledger_save() is False:
                return 'failed', None
            if entry == 'ready':
                entry = self._start_challenge(button, card['type'], require_reward)
            elif entry == 'battle':
                # 按崩溃恢复的口径接管这一场：左上若悬着退出确认，也先按未达标取消、接着打
                settled, damage = self._resume_battle(self._ledger.data['pending'])
                return ('ok', damage) if settled else ('failed', None)
        if entry in ('failed', 'refused', 'finish', 'no_reward'):
            if entry == 'failed' and 'pending' in self._ledger.data and not self._monster_page_open():
                # 转场尚未辨明，保留页面和本场身份供短时恢复。
                return 'failed', None
            if self._ledger.data.pop('pending', None) is not None:
                self._ledger_save()
            if not self._close_monster_page() and entry == 'no_reward':
                return 'failed', None
            return ('failed' if entry == 'refused' else entry), None
        if entry == 'prepare':
            self.log_info("已到准备页，等待准备鼓")
            entry, _ = self.wait_battle_start(self._battle_or_settlement, timeout=8)
            if not entry:
                self.log_warning("准备后未确认开战或结算", screenshot=True)
                return 'failed', None
        if entry == 'settlement':
            settled, damage = self._settle_click_through()
            return ('ok', damage) if settled else ('failed', None)
        self._apply_abyss_controls()
        settled, damage = self._battle_watch(card, region_key, target=target)
        return ('ok', damage) if settled else ('failed', None)

    def _challenge_notice(self):
        """读取怪物详情中央的拒战提示。"""
        hits = self.ocr(match=_CHALLENGE_NOTICE_RE, box=self.box_of_screen(*self.CHALLENGE_NOTICE_BOX))
        if hits:
            return 'finish' if '挑战阶段已' in hits[0].name else 'busy'
        return None

    def _battle_or_settlement(self):
        if self.ocr(match=_SETTLE_RE, box=self.box_of_screen(*self.SETTLE_BOX)):
            return 'settlement'
        if self._battle_hp_visible():
            return 'battle'
        return None

    def _challenge_reply(self):
        notice = self._challenge_notice()
        if notice:
            return notice
        if self.ocr(match=_NO_REWARD_RE, box=self.box_of_screen(*self.POPUP_TEXT_BOX)):
            return 'no_reward'
        if state := self._battle_or_settlement():
            return state
        if self.ready_drum_button():
            return 'prepare'
        return None

    def _wait_challenge_reply(self, seconds, after_confirm=False):
        def reply():
            state = self._challenge_reply()
            return None if state == 'no_reward' and after_confirm else state

        state = self.wait_until(reply, time_out=seconds, settle_time=0, raise_if_not_found=False)
        if state is None:
            # 点挑战会直接进入战斗页面：战斗页血条等锚点加载完成前应答为空，
            # 统一延长观察窗等战斗页出现，而不是按「点击未生效」快速收尾
            state = self.wait_until(reply, time_out=12, settle_time=0, raise_if_not_found=False)
        return state

    def _start_challenge(self, button, card_type, require_reward):
        """点挑战后用统一补点机制确认响应（click_entry_confirm：首点无响应自动
        补点一次），再给足转场宽限窗读状态。零奖励/限频/结束等状态沿用原分叉。"""
        def click_button():
            # 补点时重新定位入口，且只点还看得见的「挑战」：首点已经开战时按钮不在了，
            # 原位置是战斗页的技能区，盲点会误触。
            hits = self.ocr(match=_CHALLENGE_BTN_RE, box=self.box_of_screen(*self.GO_BOX))
            if hits:
                self.click_box(hits[0], after_sleep=0.2)
            elif not taps:
                self.click_box(button, after_sleep=0.2)
            else:
                self.log_info("「挑战」按钮已不在原位，不再补点")
            taps.append(1)

        taps = []
        retries = 0
        # 提前进场的那一场：集结按倒计时读数等过了，读数偏早时这一下点在集结期里，游戏不回应
        gated = self._assembly_ends is not None
        while True:
            taps.clear()
            self._check_finish()
            if self._finish:
                return 'finish'
            self._wait_assembly_over()
            confirmed = self.click_entry_confirm(
                click_button, lambda: self._challenge_reply() is not None,
                window=3.0, attempts=2, signal='appear', pre_check=False)
            reply = self._challenge_reply() if confirmed else None
            if reply is None:
                # 补点后仍无标准锚点：战斗页锚点最多 5 秒必然就绪，宽限后再收尾
                reply = self._wait_challenge_reply(5)
            if reply == 'no_reward':
                result = self._answer_no_reward(card_type, require_reward)
                if result != 'confirmed':
                    return 'refused' if require_reward and result == 'failed' else result
                reply = self._wait_challenge_reply(3, after_confirm=True)
            if reply == 'finish':
                self.log_info("挑战阶段已结束，停止开新场")
                return 'finish'
            if reply in ('battle', 'prepare', 'settlement'):
                return reply
            if reply != 'busy':
                if (reply is None and gated
                        and self.ocr(match=_CHALLENGE_BTN_RE, box=self.box_of_screen(*self.GO_BOX))):
                    gated = False
                    self.log_info(f"点了「挑战」没有反应，集结可能还没结束，过 {self.GATED_RETRY_WAIT} 秒再重点一次")
                    self.sleep(self.GATED_RETRY_WAIT)
                    continue
                self.log_warning("挑战后未看到准备、战斗或结算画面")
                return self._entry_timeout()
            if retries:
                break
            retries += 1
            self.sleep(3)
            reply = self._challenge_reply()
            if reply in ('finish', 'battle', 'prepare', 'settlement'):
                return reply
            if reply:
                break
            hits = self.ocr(match=_CHALLENGE_BTN_RE, box=self.box_of_screen(*self.GO_BOX))
            if not hits or not self._monster_page_open():
                reply = self._wait_challenge_reply(3)
                if reply in ('finish', 'battle', 'prepare', 'settlement'):
                    return reply
                if reply == 'busy':
                    break
                self.log_warning("限频后未能确认挑战结果")
                return 'failed'
            button = hits[0]
        self.log_warning("挑战仍受限频，结束本次任务")
        return 'refused'

    def _answer_no_reward(self, card_type, require_reward):
        self._close_type(card_type, "零奖励确认弹窗")
        self._ledger_save()
        if require_reward:
            self.log_info("本轮只打有奖励的怪物，取消挑战")
            if self._confirm_popup(_NO_REWARD_RE, _CANCEL_RE, what="零奖励提示"):
                return 'no_reward'
            self.log_warning("零奖励提示未能取消", screenshot=True)
            return 'failed'
        self.log_info("奖励次数已用尽，勾选不再提醒后继续挑战")
        self.click_relative(*self.NO_REMEMBER_POINT, after_sleep=0.6)
        if self._confirm_popup(_NO_REWARD_RE, what="零奖励提示"):
            return 'confirmed'
        return 'failed'

    # ---- 弹窗按钮 ----
    def _popup_text(self, frame=None):
        return ''.join(''.join(hit.name.split()) for hit in
                       self.ocr(box=self.box_of_screen(*self.POPUP_TEXT_BOX), frame=frame))

    def _stable_popup_button(self, prompt, button_re, box, frames=None):
        """弹窗正文与按钮在连续 frames 张新帧中同时读到才返回按钮（同帧识别口径）。
        弹窗展开动画中途正文已可 OCR 但按钮尚未注册点击，单帧即点会落空；两张新帧
        既等到稳定又不依赖固定延时。正文不在（弹窗已关）立即返回 None；等满
        POPUP_SETTLE 仍只数到不足 frames 张新帧（取帧卡住）时按已读到的最后一帧放行。
        返回（识别时的帧，按钮）；弹窗已关或没读到按钮返回 None。"""
        frames = frames or self.POPUP_FRAMES
        seen, hit = 0, None
        deadline = time.time() + self.POPUP_SETTLE
        while time.time() < deadline:
            frame = self.frame
            if frame is not None and frame is not getattr(self, '_popup_last_frame', None):
                self._popup_last_frame = frame
                if not prompt.search(self._popup_text(frame)):
                    return None     # 正文已不在：弹窗自己关了（或被通用弹窗门禁点掉）
                buttons = self.ocr(match=button_re, box=box, frame=frame)
                if buttons and self.frame is frame:
                    seen, hit = seen + 1, buttons[0]
                    if seen >= frames:
                        return frame, hit
                else:
                    seen = 0
            self.sleep(self.POPUP_POLL)
        # 取帧卡住的降级：真实运行帧每十几毫秒刷新，走不到这里；到了说明取流异常，
        # 点了也还有消失信号的补点兜底，总好过卡在弹窗上空等
        return (getattr(self, '_popup_last_frame', None), hit) if hit else None

    def _confirm_popup(self, prompt, button_re=_OK_RE, *, what="弹窗", stop=None):
        """点掉正文匹配 prompt 的弹窗按钮：按钮连续两帧稳定才点，以正文连续两帧消失
        确认生效（click_entry_confirm 消失信号），未生效自动补点，补点时重新定位按钮。
        返回弹窗是否已关闭。stop 给出时，等待中它返回 True 就不再等、不再补点，直接按未关闭
        返回，弹窗留给调用方收场（点「开启」被别的寮集体活动挡住时提示压上来，再点也关不掉）。"""
        box = self.box_of_screen(*(self.POPUP_CANCEL_BOX if button_re is _CANCEL_RE else self.POPUP_OK_BOX))
        stopped = []

        def click_button():
            found = self._stable_popup_button(prompt, button_re, box)
            if found:
                frame, hit = found
                self._click_on_frame(frame, self.click_box, hit, after_sleep=0.3)

        def gone():
            if stop and stop():
                stopped.append(True)
                return True
            return prompt.search(self._popup_text()) is None

        closed = self.click_entry_confirm(
            click_button, gone, window=2, attempts=3, poll_range=(0.3, 0.4), signal='disappear', pre_check=False)
        if stopped:
            return False
        if not closed:
            self.log_warning(f"{what}确认弹窗未能关闭", screenshot=True)
        return closed

    def _fight_underway(self):
        """「挑战」已被点下后的画面：准备页、战斗或结算；还停在怪物页或场景返回 None。"""
        return self._battle_or_settlement() or ('prepare' if self.ready_drum_button() else None)

    def _await_challenge(self, card, region_key, require_reward=False, go_button=None):
        """从点「前往」或弹窗确认开始等走图，挑战按钮出现即返回；走图途中「挑战」已被点下
        （补点误中等）时返回战斗、准备或结算状态，由调用方接着打；到站后详情页没有重新弹出来
        （人已在目标暗域的场景里）返回 'reopen'，由调用方从战报再点开一次。
        go_button 给出时由本方法点「前往」：同区点完直接出「挑战」，跨区先出确认弹窗。
        两条链路都走统一补点（click_entry_confirm）——「前往」以「弹窗或挑战按钮出现」
        为生效信号，弹窗「确定」以正文连续两帧消失为生效信号。"""
        confirmed = set()
        destination = region_key.rsplit('#', 1)[0]
        expected_type = self.TYPE_ZH[card['type']]
        button_box = self.box_of_screen(*self.GO_BOX)
        ok_box = self.box_of_screen(*self.POPUP_OK_BOX)
        underway_zh = {'battle': '战斗', 'prepare': '准备页', 'settlement': '结算'}

        def challenge_ready(frame=None):
            """同帧识别：挑战钮在场、无确认钮遮挡、类型签是本卡的类型。"""
            frame = frame or self.frame
            if frame is None:
                return None
            hits = self.ocr(match=_CHALLENGE_BTN_RE, box=button_box, frame=frame)
            if not hits or self.ocr(match=_OK_RE, box=ok_box, frame=frame):
                return None
            tags = self.ocr(match=_TYPE_TAG_RE, box=self.box_of_screen(*self.TYPE_TAG_BOX), frame=frame)
            return hits[0] if any(expected_type in tag.name for tag in tags) and self.frame is frame else None

        def pending_prompt():
            """弹窗后仍可看见底层按钮：正文命中时只处理弹窗。"""
            text = self._popup_text()
            for prompt in (_GOTO_RE, _NO_REWARD_RE):
                hit = prompt.search(text)
                if hit:
                    return None if prompt in confirmed else (prompt, hit)
            return False

        def next_action():
            """弹窗优先：正文命中就只处理弹窗；否则看挑战按钮是否就位、战斗是否已经开始。"""
            action = pending_prompt()
            if action is not False:
                return action
            ready = challenge_ready()
            return ready if ready is not None else self._fight_underway()

        if go_button is not None:
            taps = []

            def click_go():
                # 补点时重新定位入口，且只点还看得见的「前往」：到站后按钮已变成「挑战」，
                # 走图中详情页已收起，原位置再点一下会误开战或点进场景。
                hits = self.ocr(match=_GO_RE, box=button_box)
                if hits and hits[0].name == '前往':
                    self.click_box(hits[0], after_sleep=0.2)
                elif not taps:
                    self.click_box(go_button, after_sleep=0.2)
                else:
                    self.log_info("「前往」已不在原位，不再补点")
                taps.append(1)

            def go_answered():
                return (pending_prompt() is not False or challenge_ready() is not None
                        or self._fight_underway() is not None)

            self.click_entry_confirm(click_go, go_answered, window=3.0, attempts=2,
                                     signal='appear', pre_check=False)

        while self.enabled:
            action = self.wait_until(next_action, time_out=self.WALK_TIMEOUT, settle_time=0)
            if not action:
                break
            if not isinstance(action, tuple):
                if isinstance(action, str):
                    self.log_info(f"走图途中「挑战」已被点下，页面已在{underway_zh[action]}，接着本场")
                    return action, None
                return 'ready', action
            prompt, hit = action
            if prompt is _GOTO_RE:
                if hit.group(1) != destination:
                    self.log_warning(f"跨区提示的目的地与战报目标{destination}不符，取消前往", screenshot=True)
                    self._confirm_popup(_GOTO_RE, _CANCEL_RE, what="跨区前往")
                    return 'failed', None
                self.log_info("确认跨区前往目标怪物")
                if not self._confirm_popup(_GOTO_RE, what="跨区前往"):
                    return 'failed', None
            else:
                result = self._answer_no_reward(card['type'], require_reward)
                if result != 'confirmed':
                    return result, None
            confirmed.add(prompt)
        entry = self._entry_timeout()
        if entry == 'failed' and self.enabled and self._arrived_without_page(destination):
            return 'reopen', None
        self.log_warning("前往后没等到「挑战」按钮", screenshot=True)
        self.snapshot(f"等挑战超时-{region_key}")
        return entry, None

    def _arrived_without_page(self, destination):
        """走完没等到「挑战」、也不在战斗里：人已在目标暗域的场景里（顶栏读得到区名）而怪物页
        没开着——到站后详情页没有重新弹出来。从战报再点开就能接着打，不算进场失败。"""
        return (self._current_region_name() == destination
                and not self._monster_page_open() and self._fight_underway() is None)

    def _entry_timeout(self):
        """仅进场未响应时根据活动时间收尾，战斗或结算失败须单独报告。"""
        self._check_finish()
        if self._finish or self._ending():
            self.log_info("挑战期已到收尾，停止尝试进场")
            return 'finish'
        return 'failed'

    _TARGET_UNSET = object()

    def _apply_abyss_controls(self):
        if self.apply_battle_controls(first_battle=not self._auto_checked):
            self._auto_checked = True

    def _resume_battle(self, pending):
        if pending:
            key, target = pending['key'], pending['target']
        else:
            key = '恢复场'
            # 恢复场无法核对怪物类型：三类都是摸一下时按占名额处理，否则打满结算。
            target = 1 if all(self._mode(t) == "摸一下" for t in self.QUOTA) else None
        if self.ocr(match=self.BATTLE_EXIT_PROMPT_RE, box=self.box_of_screen(*self.BATTLE_EXIT_PROMPT_BOX)):
            confirmed = pending.get('confirmed_score', 0) if pending else 0
            reached = target is not None and confirmed >= max(1, target)
            match, box = (_OK_RE, self.POPUP_OK_BOX) if reached else ('取消', self.POPUP_CANCEL_BOX)
            button = self.wait_until(lambda: self._exit_confirmation(box, button_match=match), time_out=3,
                                     settle_time=0, post_action=lambda: self.sleep(self.BATTLE_POLL_INTERVAL))
            if not button:
                if self.ocr(match=_SETTLE_RE, box=self.box_of_screen(*self.SETTLE_BOX)):
                    return self._settle_click_through()
                return False, None
            self.click_box(button, after_sleep=1)
            if reached:
                return self._battle_watch({}, key, target=None)
        self._apply_abyss_controls()
        return self._battle_watch({}, key, target=target)

    def _battle_watch(self, card, region_key, target=_TARGET_UNSET):
        """等待结算，本场成绩达到所需点数时提前退出。"""
        if target is self._TARGET_UNSET:
            target = self._fight_target(card['type'], region_key)
        deadline = time.time() + max(60, self.BattleTime) + 30
        exited = False
        checkpoint = self._ledger.data.get('pending')
        observed = checkpoint.get('confirmed_score', 0) if checkpoint else 0
        checker = ConsecutiveThreshold(1, frames=3)
        settle_box = self.box_of_screen(*self.SETTLE_BOX)
        while time.time() < deadline and self.enabled:
            if self.ocr(match=_SETTLE_RE, box=settle_box):
                break
            # 等自然结算的打法只需确认一次参与，最终伤害从结算页读取。
            needs_score = target is not None or not observed
            if not exited and needs_score and checker.observe(self._read_score()):
                # 只把三帧共同支持的成绩记账。
                confirmed = checker.confirmed
                observed = max(observed, confirmed)
                reached = target is not None and confirmed >= target
                if checkpoint is not None:
                    saved = checkpoint.get('confirmed_score', 0)
                    # 首次确认有伤害、首次达标各存一次，崩溃后仍有本场的参与/达标凭据。
                    if not saved or (reached and saved < target):
                        checkpoint['confirmed_score'] = observed
                        if self._ledger_save() is False:
                            return False, None
                if reached:
                    self.log_info(f"{region_key} 已确认成绩至少 {_damage_text(confirmed)}，"
                                  f"已达到本场目标 {_damage_text(target)}，提前结算")
                    if self._exit_via_topleft_confirm():
                        self._bump('retreat')
                        exited = True
                        continue
                    self.log_warning("未确认退出，下一帧重新检查结算和成绩")
                    checker.reset()
            self.sleep(1)
        else:
            if not self.enabled:
                raise TaskDisabledException()
            self._bump('timeout_fight')
            self.log_warning("战斗等待超时未见到结算，再补等一轮", screenshot=True)
            # 超时兜底：慢机转场/结算页渲染迟时再给一小段，仍没有才按失败收
            if not self.wait_ocr(match=_SETTLE_RE, box=self.box_of_screen(*self.SETTLE_BOX),
                                 raise_if_not_found=False, time_out=15):
                self.log_warning("补等后仍未见结算页", screenshot=True)
                return False, None
        return self._settle_click_through(observed)

    _read_score = read_battle_score

    def _settle_click_through(self, observed=0):
        """读取本场伤害点数，返回是否已离开结算页及伤害读数。"""
        pending = self._ledger.data.get('pending')
        damage = self._read_settle_damage()
        if pending is not None:
            observed = max(observed, pending.get('confirmed_score', 0))
            if observed:
                pending['confirmed_score'] = observed
            if pending.get('damage') is not None:
                damage = pending['damage']
            # damage 表示已读取结算页。保底成绩单独保存，恢复时优先采用实际结算（包括零分）。
            pending['damage'] = damage
            if self._ledger_save() is False:
                return False, damage
        if damage is None and observed:
            self.log_info(f"结算伤害未读到，按战斗中已确认的下界 {_damage_text(observed)} 记账")
            damage = observed
        else:
            self.log_info(f"结算本次伤害 {_damage_text(damage) if damage is not None else '未读到'}，点屏幕继续")
        closed = self._dismiss_continue_screens(max_rounds=3, probe_time_out=4, what="狭间结算")
        if closed:
            closed = bool(self.wait_until(
                lambda: not self.ocr(match=_SETTLE_RE, box=self.box_of_screen(*self.SETTLE_BOX)),
                time_out=2, raise_if_not_found=False))
            if not closed:
                self.log_warning("结算页仍显示本次伤害", screenshot=True)
        return closed, damage

    def _read_settle_damage(self):
        return self._read_damage_points(self.DAMAGE_BOX, ('本次伤害', '刷新最高成绩'))

    # ---- 主流程 ----
    def run(self):
        self._humanize_reset()
        self._invalid_numbers.clear()
        self._type_exhausted = set()
        t0 = time.time()
        owner = getattr(self.executor, 'current_task', None)
        try:
            # 可恢复：已在狭间场景/战斗中（崩溃重启）直接续打，不绕主页
            resume = self._resume_state()
            if resume is None:
                self.in_home_and_back()
                if not self.abyss_select_page():
                    self.log_warning("没有进入狭间暗域选择页")
                    self._back_home_after_task()
                    return False
                state = self.wait_until(self.select_page_state, time_out=5, settle_time=0, raise_if_not_found=False)
                if not state:
                    self.log_warning("无法识别狭间暗域的开启状态", screenshot=True)
                    self._back_home_after_task()
                    return False
                if state == 'closed':
                    if not self.config.get("Open Enable"):
                        self.log_info("狭间暗域未开启且配置不代开，按完成收工")
                        self._back_home_after_task()
                        return True
                    if not self.open_activity():
                        # 终局失败（无权限/勋章不足）直接推通知，省去用户翻日志
                        self.log_warning("未确认狭间暗域已按配置难度开启",
                                         screenshot=True, notify=True)
                        self._back_home_after_task()
                        return False
                    # 本任务刚开启=新一场活动：账本从空起步（不沿用同日旧账）
                    self._ledger_fresh = True
            return self._hunt_loop(resume)
        except TaskDisabledException:
            queue_return_home(self, owner, default_return_action, self.name)
            raise
        finally:
            self.log_summary(t0, "狭间暗域小结")

    def _resume_state(self):
        """按暗域名称、主怪血量或结算页识别恢复位置。"""
        region = self._current_region_name()
        if region:
            self.log_info(f"已在狭间暗域场景 {region}，直接续打（崩溃恢复）")
            return ('scene', region)
        if self._battle_hp_visible(resuming=True):
            self.log_info("已识别狭间暗域战斗成绩栏和主怪血量，继续本场")
            return ('battle', None)
        if (self.ocr(match=_SETTLE_RE, box=self.box_of_screen(*self.SETTLE_BOX))
                and self.ocr(match=self.CONTINUE_TIP_RE, box=self.box_of_screen(*self.CONTINUE_TIP_BOX))):
            return ('settlement', None)
        return None

    def _battle_hp_visible(self, *, resuming=False):
        texts = [hit.name for hit in self.ocr(box=self.box_of_screen(*self.BOSS_HP_BOX))]
        candidates = [kind for kind in self.TYPE_ZH if bar_max_hp(texts, kind) is not None]
        if not candidates or not resuming:
            return bool(candidates)
        if not self.ocr(match='当前成绩', box=self.box_of_screen(*self.SCORE_BOX)):
            return False
        if any(bar_max_hp(texts, kind, known_only=True) is not None for kind in candidates):
            return True
        # 极难度的动态血量也会出现在其他玩法。只有本次进场记录能核对怪物类型时才接管。
        self._ledger_load()
        pending = self._ledger.data.get('pending')
        return (_pending_active(pending) and 'damage' not in pending
                and self._ledger.monsters[pending['key']]['type'] in candidates)

    def _current_region_name(self):
        """场景标题读当前区名；不在狭间场景返回 None。"""
        for b in self.ocr(match=_TITLE_RE, box=self.box_of_screen(*self.SCENE_TITLE_BOX)) or []:
            for name in self.BOOK_POINTS:
                if name in b.name:
                    return name
        return None

    def _configured_order(self, key, values, default, label):
        raw = self.config.get(key, default)
        cached = self._order_cache.get(key)
        if cached and cached[0] == raw:
            return cached[1]
        parts = [part.strip() for part in raw.split(",")] if isinstance(raw, str) else []
        if sorted(parts) != sorted(default.split(",")):
            self.log_warning(f"{label}必须用英文逗号分隔，每个编号填写一次，已使用默认顺序 {default}")
            parts = default.split(",")
        values = tuple(values)
        order = tuple(values[int(part) - 1] for part in parts)
        self._order_cache[key] = (raw, order)
        return order

    def _region_order(self):
        return self._configured_order("Region Order", abyss_order.REGIONS, self.DEFAULT_REGION_ORDER, "区域优先顺序")

    def _hunt_loop(self, resume=None):
        """按区域优先顺序挑战奖励怪，再按配置回打或帮打。"""
        self._ledger_load()
        self._auto_checked = False
        self._skip_keys = set()
        self._dead_strikes = {}
        self._fought_run = set()
        self._ghost_g = {}
        self._ghost_miss = {}
        self._reopen = False
        self._finish = False
        self._deadline = None
        self._timer_seen = False
        self._assembly_ends = None
        self._order_cache.clear()
        self._regions = self._region_order()
        self._type_order()
        start = self._regions[0]
        try:
            pending = self._ledger.data.get('pending')
            fresh = _pending_active(pending)
            if pending and 'damage' in pending and not (fresh and resume and resume[0] == 'settlement'):
                # 结算页已读过，关页前或关页后退出都只补记一次。
                damage = pending['damage'] if pending['damage'] is not None else pending.get('confirmed_score')
                self._record_settlement(pending['key'], self._ledger.monsters[pending['key']]['type'],
                                        damage, pending['claim'])
                pending = None
            elif pending and not fresh:
                self.log_warning("上次挑战已超过恢复时限，当前画面的伤害不计入旧怪物")
                self._ledger.data.pop('pending')
                self._ledger_save()
                pending = None
            if resume and resume[0] in ('battle', 'settlement'):
                if resume[0] == 'settlement':
                    settled, damage = self._settle_click_through()
                else:
                    settled, damage = self._resume_battle(pending)
                if not settled:
                    self.log_warning("恢复战斗时未能离开结算画面", screenshot=True, notify=True)
                    return False
                if pending:
                    key = pending['key']
                    self._record_settlement(key, self._ledger.monsters[key]['type'], damage, pending['claim'])
                self._check_finish()
            else:
                if pending:
                    # 怪物页或场景没有可核对的结算，随后仍以游戏显示的剩余名额为准。
                    self._ledger.data.pop('pending')
                    self._ledger_save()
                if resume is None:
                    # 正常入口：选择页点书册进场
                    if not self.enter_region(start):
                        return False
                elif not self._close_scene_overlay():
                    return False
                elif self._monster_page_open():
                    notice = self._challenge_notice()
                    if not self._close_monster_page():
                        return False
                    if notice == 'finish':
                        self._finish = True
                        self.log_info("怪物详情提示挑战阶段已结束，收工")
                        return True
                # 已在场内不重复进；集结照常等（顶栏「挑战结束」=活动已结束直接收工）
                state = self.wait_assembly()
                if state == 'failed':
                    return False
                if state == 'finish':
                    self._finish = True
                elif resume is None and self._deadline is None:
                    # 倒计时被遮住时，进场后的活动时长给出截止上界。
                    self._deadline = time.time() + self.CHALLENGE_SECS
            for _ in range(3):
                if not self.enabled:
                    raise TaskDisabledException()
                if not self._finish and not self._ledger.data.get('p1_done'):
                    if not self._first_round():
                        return False
                self._reopen = False
                if not self._finish and not self._after_round():
                    return False
                if not self.enabled:
                    raise TaskDisabledException()
                if self._finish or not self._reopen:
                    break
                # 游戏侧「奖励剩余」揭示账本失真（同实例换号/当天第二场）：名额已按游戏侧
                # 重建，回头把空出来的名额补一轮
                self.log_info("奖励名额与账本不符，已按游戏侧余量重建，回头补一轮")
                self._ledger.data['p1_done'] = False
            else:
                self.log_warning("多次补扫后奖励名额仍有变化，已保存进度")
                return False
            if self._finish:
                self.log_info("挑战结束：收工")
            else:
                self.log_info("狭间暗域本次目标已打完，收工")
            return True
        finally:
            # 转场或结算仍待确认时保留当前画面，以便下次继续核对（收尾也不回主页）。
            if 'pending' in self._ledger.data:
                self._keep_scene = True
            elif self.enabled:
                self._close_report_if_open()
                self._back_home_after_task()

    # ---- 账本 ----
    def _ledger_load(self):
        """读取当日账本。新开的活动从空账本开始。"""
        self._ledger_day = self._game_day()
        data = None
        if not self._ledger_fresh:
            data = self.load_day_state(self.day_state_path('abyss_ledger.json'), self._ledger_day)
            if data and data.get('version') not in (1, AbyssLedger.VERSION):
                data = None
        self._ledger = AbyssLedger(data)
        if self._ledger_fresh:
            self._ledger_fresh = False
            self._ledger_save()
        if not data:
            return
        covered = self._ledger.data.get('p1_types', [])
        if self._ledger.data['p1_done'] and any(t not in covered and self._type_open(t) for t in self.QUOTA):
            self._ledger.data['p1_done'] = False
            self.log_info("有可领取奖励的怪物类型尚未检查，恢复首轮选怪")
        used = sum(self._ledger.used(t) for t in self.QUOTA)
        self.log_info(f"载入今日狭间账本：奖励名额已用 {used}，"
                      f"{'直接进入回打/帮打' if self._ledger.data['p1_done'] else '继续打一轮'}")

    def _ledger_save(self):
        """写入当日账本，失败时保留内存中的记录。"""
        try:
            self.save_day_state(self.day_state_path('abyss_ledger.json'), self._ledger.data,
                                self._ledger_day)
            return True
        except Exception as e:
            self.log_warning(f"写入狭间账本失败：{e}")
            return False

    def _record_settlement(self, key, card_type, damage, can_claim):
        reward = can_claim and self._ledger.open_slots(card_type, self.QUOTA[card_type]) > 0
        if self._ledger.fought(key, card_type, damage, reward):
            self._fought_run.add(key)
        self._ledger.data.pop('pending', None)
        self._ledger_save()

    # ---- 两阶段主循环 ----
    def _first_round(self):
        """先打血量充足的奖励怪，再补因低血量跳过的怪。"""
        for _ in range(3):
            self._reopen = False
            deferred = set()
            # 首扫按各类自己的阈值延后残血怪（战报预延后 + 怪物页确认）
            if not self._round_pass(True, deferred):
                return False
            remaining_low = any(self._deferred_needs_sweep(key) for key in deferred)
            if remaining_low and not self._finish and not self._reopen:
                self._ledger.data['low_hp_round'] = True
                self._ledger_save()
                if (self.config.get("Low HP Tactic") != "摸一下" and self._score_targeted()
                        and self.config.get("After Round") in ("回打达标", "回打达标后帮打")
                        and any(rec['rw'] for rec in self._ledger.monsters.values())):
                    self.log_info("各区剩余的新奖励怪均为残血，先补已占名额的怪物")
                    if not self._refight_stage():
                        return False
                if not self._reopen and not self._finish and not self._round_pass(False, deferred):
                    return False
            if self._finish or not self._reopen:
                break
            self.log_info("奖励名额已按游戏侧重建，再扫一轮补空出的名额")
        else:
            self.log_warning("首轮补扫后奖励名额仍有变化，已保存进度")
            return False
        if not self.enabled:
            raise TaskDisabledException()
        self._ledger.data['p1_done'] = not (self._finish or self._reopen)
        if self._ledger.data['p1_done']:
            self._ledger.data['p1_types'] = [t for t in self.QUOTA if self._tier_target(t) != 0]
        self._ledger_save()
        return True

    def _deferred_needs_sweep(self, key):
        """延后的怪是否还要补扫：还没占到名额、类型未关闭且未达连打/放弃上限。"""
        rec = self._ledger.monsters.get(key)
        return rec is None or (not rec['rw'] and self._type_open(rec['type']) and self._retry_allowed(key))

    def _round_pass(self, defer_hp, deferred):
        live_types = {}  # 同一轮内，已清空的区域或类型不会再刷新怪物。
        for _ in range(self.STALL_GIVEUP):
            unscored = set()
            if self.config.get("Target Selection") == "跨区优先高血量":
                for card_type in self._type_order():
                    if self._round_visit(self._regions, defer_hp, deferred, card_type, unscored, live_types) is False:
                        return False
            elif not self._pass_regions(lambda r: self._round_visit((r,), defer_hp, deferred, unscored=unscored)):
                return False
            if not unscored or self._finish or not self.enabled:
                break
            self.log_info("本轮其他目标已检查，重试尚未打出成绩的怪物")
        return True

    def _round_visit(self, regions, defer_hp, deferred, card_type=None, unscored=None, live_types=None):
        """逐场重看战报。跨区模式先打完当前类型，再查找下一类。"""
        threshold = self._cross_region_hp() if card_type else None
        if unscored is None:
            unscored = set()
        if live_types is None:
            live_types = {}
        while self.enabled and not self._finish:
            if card_type and not self._type_open(card_type):
                return
            if not card_type and not any(self._type_open(t) for t in self.QUOTA):
                return
            best = None
            search = regions
            if card_type:
                search = [r for r in regions if r not in live_types or card_type in live_types[r]]
                search = self._active_regions(search)
            for region in search:
                alive = self._alive_cards(region)
                if alive is None:
                    return False
                if card_type:
                    live_types[region] = {card['type'] for card in alive}
                    alive = [card for card in alive if card['type'] == card_type]
                candidates = [card for card in self._pick_first_round(alive, region, defer_hp, deferred)
                              if self._key(region, card) not in unscored]
                if not candidates:
                    continue
                # 首扫先按战报血量预延后：已知低于该类阈值的怪不必逐个开怪物页确认，
                # 全区都低于阈值时也只花战报读数，补扫再开页打
                report_hp = {}
                if defer_hp:
                    for card in candidates:
                        limit = self._low_hp_threshold(card['type'])
                        if limit <= 0:
                            continue
                        hp = self._report_card_hp(card)
                        report_hp[card['idx']] = hp
                        if hp is not None and hp < limit:
                            deferred.add(self._key(region, card))
                    candidates = [card for card in candidates if self._key(region, card) not in deferred]
                    if not candidates:
                        continue
                hp, card = self._preferred_card(candidates, report_hp)
                if best is None or hp > best[0]:
                    best = (hp, region, card)
                if threshold is not None and hp >= threshold:
                    break
            if best is None:
                return
            if card_type:
                self._check_finish()
            if self._finish or not self.enabled:
                return
            _, region, card = best
            res = self._fight_once(region, card, defer_hp=defer_hp, require_reward=True)
            if res is False:
                return False
            if res == 'deferred':
                deferred.add(self._key(region, card))
            elif res == 'unscored':
                key = self._key(region, card)
                if self._retry_allowed(key):
                    unscored.add(key)
            elif res is None and self._kill_mode(card['type']) and self._focus(region, card) is False:
                return False

    def _preferred_card(self, candidates, report_hp=None):
        best_hp, best_card = -1, candidates[0]
        if self.config.get("Target Selection") not in self.TARGET_OPTIONS[1:]:
            return best_hp, best_card
        # 未识别血量排在已知血量之后。相同血量保留卡位顺序。
        for card in candidates:
            if card['type'] != best_card['type']:
                break
            if report_hp and card['idx'] in report_hp:
                hp = report_hp[card['idx']]     # 首扫预延后已读过，直接复用
            else:
                hp = self._report_card_hp(card)
            if hp is not None and hp > best_hp:
                best_hp, best_card = hp, card
        return best_hp, best_card

    def _after_round(self):
        """阶段二：「打满一轮后」配置——退出/回打达标/帮打/回打达标后帮打。"""
        for stage in _after_round_stages(self.config):
            if self._finish or self._reopen or not self.enabled:
                break
            if not self._stage(stage):
                return False
        return True

    def _stage(self, stage):
        if stage == "refight":
            return self._refight_stage()
        return self._help_stage()

    def _stage_active(self):
        return self.enabled and not self._finish and not self._reopen

    def _refight_stage(self):
        """按补奖励方式决定回打顺序。"""
        if self._ledger.data.get('low_hp_round') and any(self._tap_low_hp(t) for t in self.QUOTA):
            return self._refight_by_hp()
        self.log_info("开始回打：奖励怪成绩未到目标的继续打，优先离下一档最近的")
        state = {'fought': 0}

        def visit(region):
            while self._stage_active():
                cands = self._live_refights(region)
                if cands is None:
                    return False
                if not cands or not self._stage_active():
                    return
                card = cands[0]
                res = self._fight_once(region, card, can_claim=False)
                if res is False:
                    return False
                if res in (None, 'unscored'):
                    state['fought'] += 1

        ok = self._pass_regions(visit)
        if state['fought']:
            self.log_info(f"回打结束：补打 {state['fought']} 场，奖励怪均已达标/击败/放弃")
        return ok

    def _refight_by_hp(self):
        """每场从各区战报重新选出血量最高的未达标奖励怪。"""
        self.log_info("开始回打：优先补打各暗域中血量最高的奖励怪")
        while self._stage_active():
            best = None
            best_hp = -1
            for region in self._active_regions(self._regions):
                cands = self._live_refights(region, by_gap=False)
                if cands is None:
                    return False
                # 相同血量保留配置区序、类型顺序和卡位。未知血量排在所有已知值之后。
                for card in cands:
                    hp = self._report_card_hp(card)
                    if best is None or (hp is not None and hp > best_hp):
                        best = region, card
                        best_hp = hp if hp is not None else -1
            if best is None:
                break
            self._check_finish()
            if not self._stage_active():
                break
            if self._fight_once(*best, can_claim=False) is False:
                return False
        return True

    def _live_refights(self, region, by_gap=True):
        candidates = self._pick_refight(self.CARDS, region, by_gap=by_gap)
        if not candidates:
            return []
        alive = self._alive_cards(region)
        if alive is None:
            return None
        return [card for card in candidates if card in alive]

    def _help_stage(self):
        """打完奖励后不再为了奖励的阶段，按《帮打选怪》决定选怪方式。"""
        target = self.config.get("Help Target Selection")
        if target in self.TARGET_OPTIONS[1:]:
            return self._help_by_hp(target == self.TARGET_OPTIONS[2])
        self.log_info("开始帮打：还活着的怪轮流打到活动结束")
        while self._stage_active():
            state = {'fought': 0}

            def visit(region):
                attempted = set()
                while self._stage_active():
                    alive = self._alive_cards(region)
                    if alive is None:
                        return False
                    candidates = self._pick_help([c for c in alive if c['idx'] not in attempted], region)
                    if not candidates or not self._stage_active():
                        return
                    card = candidates[0]
                    attempted.add(card['idx'])
                    res = self._fight_once(region, card, early_exit=False)
                    if res is False:
                        return False
                    if res in (None, 'unscored'):
                        state['fought'] += 1
                        if (res is None and self._kill_mode(card['type']) and not self._reopen
                                and self._focus(region, card) is False):
                            return False
                    if len(candidates) == 1:
                        return

            if not self._pass_regions(visit):
                return False
            if not state['fought']:
                self.log_info("没有还能打的怪了")
                break
        return True

    def _help_by_hp(self, cross_region):
        """血量优先帮打。跨区模式每场从各区战报重新选出血量最高的活怪（达到《跨区开打血量》
        停止搜索，各区均未达到时打全库最高）；区内模式按区域顺序先打本区血量最高的怪，
        打完本区再换区。血量未知排在所有已知值之后（血量读不出时仍可开打），相同血量
        保留区域顺序和卡位。"""
        self.log_info("开始帮打：" + ("各暗域中血量最高的怪先打" if cross_region else "逐区先打血量最高的怪"))
        threshold = self._cross_region_hp() if cross_region else None
        while self._stage_active():
            state = {'fought': 0}
            if cross_region:
                while self._stage_active():
                    best = self._best_help_card(threshold)
                    if best is False:
                        return False
                    if best is None or not self._stage_active():
                        break
                    region, card = best
                    res = self._fight_once(region, card, early_exit=False)
                    if res is False:
                        return False
                    if res in (None, 'unscored'):
                        state['fought'] += 1
                        if (res is None and self._kill_mode(card['type']) and not self._reopen
                                and self._focus(region, card) is False):
                            return False
            else:
                def visit(region):
                    # attempted 保证本区每只怪一轮只打一次：区内模式的语义是「扫完本区
                    # 再换区」，不是钉在本区最高血量怪上连打（那是跨区模式的口径）
                    attempted = set()
                    while self._stage_active():
                        alive = self._alive_cards(region)
                        if alive is None:
                            return False
                        best = None
                        best_hp = None   # None=当前最佳血量未知
                        for card in self._help_candidates(
                                [c for c in alive if c['idx'] not in attempted], region):
                            hp = self._report_card_hp(card)
                            if best is None or (hp is not None and (best_hp is None or hp > best_hp)):
                                best, best_hp = card, hp
                        if best is None or not self._stage_active():
                            return
                        attempted.add(best['idx'])
                        res = self._fight_once(region, best, early_exit=False)
                        if res is False:
                            return False
                        if res in (None, 'unscored'):
                            state['fought'] += 1
                            if (res is None and self._kill_mode(best['type']) and not self._reopen
                                    and self._focus(region, best) is False):
                                return False

                if not self._pass_regions(visit):
                    return False
            if not state['fought']:
                self.log_info("没有还能打的怪了")
                break
        return True

    def _best_help_card(self, threshold):
        """跨区帮打单场选怪：扫各区活怪取血量最高（达到阈值即停扫）。读不到战报返回 False。"""
        best = None
        best_hp = None   # None=当前最佳血量未知
        for region in self._active_regions(self._regions):
            alive = self._alive_cards(region)
            if alive is None:
                return False
            if not self._stage_active():
                return None
            for card in self._help_candidates(alive, region):
                hp = self._report_card_hp(card)
                if best is None or (hp is not None and (best_hp is None or hp > best_hp)):
                    best, best_hp = (region, card), hp
            if best is not None and best_hp is not None and threshold is not None and best_hp >= threshold:
                break
        return best

    def _help_candidates(self, alive, region):
        """帮打可选怪：跳过禁打/摸一下类型和已达连打上限的怪。"""
        return [c for c in alive if self._tier_target(c['type']) != 0
                and self._mode(c['type']) != "摸一下"
                and self._retry_allowed(self._key(region, c))]

    def _focus(self, region, card):
        """打死为止：同怪连打到已击败或「同怪连打上限」（0=不限）。"""
        key = self._key(region, card)
        while self._stage_active():
            if self._capped(key):
                self.log_info(f"{key} 已达同怪连打上限，换下一只")
                return
            alive = self._alive_cards(region)
            if alive is None:
                return False
            if not self._stage_active():
                return
            if card not in alive:
                self.log_info(f"{key} 已击败，换下一只")
                return
            res = self._fight_once(region, card, early_exit=False, can_claim=False)
            if res is False:
                return False
            if res == 'dead' or (res == 'unscored' and not self._retry_allowed(key)):
                return

    def _active_regions(self, regions):
        for i, region in enumerate(regions):
            self._check_finish()
            if self._finish or not self.enabled:
                return
            self.info_set("步骤", f"{region}（区 {i + 1}/{len(regions)}）")
            yield region

    def _pass_regions(self, visit):
        """逐区排卡，每次读取怪物前由 _alive_cards 确认分区。"""
        return all(visit(region) is not False for region in self._active_regions(self._regions))

    def _fight_once(self, region, card, early_exit=True, defer_hp=False, can_claim=True, require_reward=False):
        """结算后记账并返回 None，进场失败返回 False。跳过或活动结束时返回对应状态。"""
        key = self._key(region, card)
        t = card['type']
        status, damage = self.fight_card(card, key, defer_hp=defer_hp, early_exit=early_exit,
                                         require_reward=require_reward, can_claim=can_claim)
        if status == 'finish':
            self._finish = True
            return 'finish'
        if status == 'failed':
            return False
        if status in ('deferred', 'no_reward'):
            return status
        if status == 'dead':
            # 点卡两连死（章漏判但页打不开）→ 拉黑防死循环；单次判死仅跳过本轮
            self._dead_strikes[key] = self._dead_strikes.get(key, 0) + 1
            if self._dead_strikes[key] >= 2:
                self.log_info(f"{key} 连续判死，拉黑跳过")
                self.snapshot(f"拉黑-{key}")
                self._skip_keys.add(key)
            return 'dead'
        self._record_settlement(key, t, damage, can_claim and key not in self._fought_run)
        self._bump('win')
        self._progress(region)
        self._check_finish()
        if not damage:
            if self._ledger.monsters[key]['stall'] >= self.STALL_GIVEUP:
                self.log_warning(f"{key} 连续 {self.STALL_GIVEUP} 场没有读到正分，本次活动跳过该怪")
            return 'unscored'
        return None

    def _check_finish(self):
        """根据顶栏提示和已知截止时间判断是否停止挑战。"""
        if self._finish:
            return
        if _FINISH_RE.search(self._read_event_status()):
            self._finish = True
            self.log_info("顶栏出现「挑战结束」，活动已结束")
            return
        if self._deadline and time.time() > self._deadline - self.FIGHT_RESERVE:
            self._finish = True
            self.log_info(f"挑战期剩余不足 {self.FIGHT_RESERVE} 秒，不再开新场，收工")

    def _ending(self):
        """进场时没有读到游戏倒计时，估算的截止上界允许提前一分钟收尾。"""
        return bool(not self._timer_seen and self._deadline and
                    time.time() > self._deadline - self.FIGHT_RESERVE - self.ENDING_SLACK)

    def _progress(self, region):
        slots = [
            f"{self.TYPE_ZH[card_type]} {self._ledger.used(card_type)}/"
            f"{self._ledger.total_slots(card_type, quota)}"
            for card_type, quota in self.QUOTA.items()
        ]
        self.info_set("步骤", f"{region}｜奖励名额 {' · '.join(slots)}")

    # ---- 调度（纯逻辑：账本 + 配置 → 候选顺序）----
    @staticmethod
    def _key(region, card):
        """账本键 '区名#卡位'（卡位从 1 计，同日志标签）。"""
        return f"{region}#{card['idx'] + 1}"

    def _alive_cards(self, region):
        """重开战报后重新核对分区，再读取该区的活卡。"""
        selected = self._switch_region_via_report(region)
        if not selected:
            return None
        if selected == 'done':
            return []
        alive, _ = self.plan_cards()
        return [c for c in alive if self._key(region, c) not in self._skip_keys]

    def _kill_mode(self, card_type):
        return self._mode(card_type) == "打死为止"

    def _int_config(self, key):
        """按设置页的范围读取整数，无效值在本次运行首次使用时告警。"""
        default = self.default_config[key]
        raw = self.config.get(key, default)
        number = _bounded_integer(raw, self.config_type.get(key, {}).get("max"))
        if number is not None:
            return number
        if key not in self._invalid_numbers:
            self.log_warning(f"{key} 的值 {raw!r} 无效，已使用默认值 {default}")
            self._invalid_numbers.add(key)
        return default

    def _refight_cap(self):
        """「同怪连打上限」（场），0=不限；三类都摸一下时没有回打需求。"""
        if all(self._mode(t) == "摸一下" for t in self.QUOTA):
            return 0
        return self._int_config("Refight Cap")

    def _low_hp_threshold(self, card_type):
        """该类型的「低血量延后」阈值（%），0=不延后；「自动」按模式推导。"""
        key = self.LOW_HP_KEYS[card_type]
        text = str(self.config.get(key) or "自动").strip()
        if text != "自动":
            number = _bounded_integer(text, 100)
            if number is not None:
                return number
            if key not in self._invalid_numbers:
                self.log_warning(f"{self.TYPE_ZH[card_type]}低血量延后阈值 {text!r} 无效，按自动推导执行")
                self._invalid_numbers.add(key)
        return _type_low_hp_threshold(self.config, card_type)

    def _cross_region_hp(self):
        return self._int_config("Cross Region HP")

    def _is_low_hp(self, hp, card_type):
        """血量是否低于该类型的延后阈值；阈值 0（未启用）或读不出（None）恒 False。"""
        return hp is not None and 0 <= hp < self._low_hp_threshold(card_type)

    def _score_targeted(self):
        """是否有类型设为按成绩目标结算（奖励挡位/自定义成绩）。"""
        return any(self._mode(t) in ("奖励挡位", "自定义成绩") for t in self.QUOTA)

    def _tap_low_hp(self, card_type):
        """检查残血场是否使用「摸一下」。仅用于设为成绩目标且阈值大于 0 的类型。"""
        return (self.config.get("Low HP Tactic") == "摸一下"
                and self._mode(card_type) in ("奖励挡位", "自定义成绩")
                and self._low_hp_threshold(card_type) > 0)

    def _capped(self, key):
        """该怪场次是否已达「同怪连打上限」（0=不限）。"""
        cap = self._refight_cap()
        rec = self._ledger.monsters.get(key)
        return cap > 0 and rec is not None and rec['fights'] >= cap

    def _retry_allowed(self, key):
        rec = self._ledger.monsters.get(key)
        return not self._capped(key) and (rec is None or rec['stall'] < self.STALL_GIVEUP)

    def _type_open(self, card_type):
        """该类型还有奖励名额可占：名额未满、游戏侧未耗尽、且不是「不打」。"""
        return (self._ledger.open_slots(card_type, self.QUOTA[card_type]) > 0
                and card_type not in self._type_exhausted
                and self._tier_target(card_type) != 0)

    def _type_order(self):
        return self._configured_order("Challenge Order", self.TYPE_ZH, self.DEFAULT_TYPE_ORDER, "挑战顺序")

    def _ordered(self, cards):
        """按配置的类型顺序和卡位排序。"""
        rank = {t: i for i, t in enumerate(self._type_order())}
        return sorted(cards, key=lambda c: (rank[c['type']], c['idx']))

    def _pick_first_round(self, alive, region, defer_hp, deferred=None):
        """选择尚未打过、还有奖励名额的怪。首扫跳过已知残血怪。"""
        out = []
        if deferred is None:
            deferred = set()
        for card in self._ordered(alive):
            t = card['type']
            key = self._key(region, card)
            rec = self._ledger.rec(key, t)
            if not self._type_open(t) or key in self._fought_run or rec['rw'] or not self._retry_allowed(key):
                continue
            # 延后按各类自己的阈值判断：阈值 0 的类型（如打死为止）残血也照打
            if defer_hp and (key in deferred or self._is_low_hp(rec['hp'], t)):
                deferred.add(key)
                continue
            out.append(card)
        return out

    def _refight_bounds(self, card_type):
        """按点数列出目标档位及之前的各档，或单个自定义目标。"""
        target = self._tier_target(card_type)
        if target is None:
            return None
        if self._mode(card_type) == "奖励挡位":
            n = self._tier_index(card_type)
            return self._tier_bounds(card_type)[:n] if n else None
        return [target]

    def _pick_refight(self, alive, region, by_gap=True):
        """返回未达标、可继续挑战的奖励怪，默认按下一档差额排序。"""
        out = []
        for order, card in enumerate(self._ordered(alive)):
            t = card['type']
            bounds = self._refight_bounds(t)
            key = self._key(region, card)
            rec = self._ledger.monsters.get(key)
            if not bounds or not rec or not rec['rw'] or not self._retry_allowed(key):
                continue
            total = AbyssLedger.total(rec)
            gap = next((b - total for b in bounds if b > total), None)
            if gap is not None:
                out.append((rec['stall'], gap, order, card))
        if by_gap:
            out.sort(key=lambda item: item[:3])
        return [card for _, _, _, card in out]

    def _pick_help(self, alive, region):
        """《帮打选怪=按卡位》的选怪：按配置的类型顺序（可选区内低血量优先），
        跳过禁打/摸一下类型和已达连打上限的怪。血量优先见 _help_by_hp。"""
        candidates = self._help_candidates(alive, region)
        if not self.config.get("Help Low HP First"):
            return self._ordered(candidates)

        types = self._type_order()
        def priority(card):
            hp = self._report_card_hp(card)
            return types.index(card['type']), hp if hp is not None else 101, card['idx']

        return sorted(candidates, key=priority)

    def _close_report_if_open(self):
        """收尾时点战报右上红叉，关闭失败仍继续返回庭院。"""
        if self.ocr(match=_REPORT_ANCHOR_RE, box=self.box_of_screen(*self.REPORT_ANCHOR_BOX)):
            self.wait_click_feature('Daily_New_Cancel', threshold=0.8,
                                    box=self.box_of_screen(*self.REPORT_CLOSE_BOX),
                                    raise_if_not_found=False, time_out=2, after_sleep=1)
