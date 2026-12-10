import re
import random
import time
from dataclasses import dataclass, field
from datetime import datetime

import numpy as np

from ok import TaskDisabledException

from src.task_settings import configure_preset_settings, order_settings, show_when
from src.tasks.BaseBattleTask import BaseBattleTask
from src.tasks.stop_navigation import default_return_action, queue_return_home

# 寮突破限次时段（左闭右开，单位：小时）：5:00~21:00 按剩余次数限制，21:00~次日 5:00 不限次数
RAID_LIMITED_WINDOW = (5, 21)

def _in_ryou_limited_window(now=None):
    """判断当前是否处于寮突破限次时段（5:00~21:00）。"""
    hour = (now or datetime.now()).hour
    return RAID_LIMITED_WINDOW[0] <= hour < RAID_LIMITED_WINDOW[1]


class RaidPresetError(RuntimeError):
    """指定的突破队伍无法出战，终止本次任务。"""


@dataclass
class _RaidSessionState:
    """个人突破单次会话内的盘面与循环共享状态。"""
    attack_num: int
    wins: int = 0                                     # 已获胜场数=已耗票数：战败/退战不耗券，不占场数预算
    dead_targets: set = field(default_factory=set)    # 重试用尽后标记跳过，换盘清空
    page_losses: int = 0                              # 本盘真实战败数（含历史失败标记与退战），用于扣减退四预算
    touched: set = field(default_factory=set)         # 本会话已交手或退战过的卡，不再按失败标记重复计败或延后
    marker_counted: set = field(default_factory=set)  # 已按历史失败标记计过败数的卡，避免每圈重复累计
    unattackable: set = field(default_factory=set)    # 两次点卡均未进入战斗的卡，从可打目标判定中剔除
    retry: int = 0                                    # 当前目标已连败次数
    retreated: bool = False                           # 本盘或本轮是否已执行过退四
    empty_streak: int = 0                             # 连续无可挑战目标的次数
    refreshed_once: bool = False                      # 卡盘时是否已尝试过刷新
    team_ready: bool = False                          # 首战已检查自动战斗
    saw_broken: bool = False                          # 本盘是否已见过破标，用于识别「有破标→无破标」的换新盘过渡
    dg_block: bool = False                            # 本盘已完成判级或暂无法降级，换新盘后重置

    def reset_board(self):
        """确认换新盘后重置盘面级状态。"""
        self.saw_broken = False
        self.dg_block = False
        self.dead_targets.clear()
        self.touched.clear()
        self.marker_counted.clear()
        self.unattackable.clear()
        self.page_losses = 0
        self.retreated = False


class RealmRaidTask(BaseBattleTask):
    RAID_COMBAT_SETTINGS = ("BattleTime", "Green Enable", "Preset Enable")
    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 突破顺序
同时开启两种突破时，默认先打个人。开启「寮突破优先」后，每轮先打寮。个人盘刷新冷却时可以转寮，之后再回个人页，最多交替五轮。
## 队伍预设
个人与寮分别保存阵容。选出本页首个可挑战对手后才应用预设，再次回到该页时沿用已选队伍。
关闭预设或留空队伍名时使用当前阵容。指定的预设无法出战时，任务结束。
## 个人突破
获胜消耗一张突破券，战败和主动退战均不耗券、不占票数预算（票不打完不收工）。最后一张票也可以用来打完本盘。
- 保级时，在最后一个可打对手处退战，已有败场从四次退战中扣除。
- 盘面等级低于目标且读数可信时，打满九张升一级。等级读不清时按保级处理。
- 盘面等级高于目标时，只在完整新盘开始降级。逐张进场退战，刷新后重新判级。
## 寮突破
每天 5 点至 21 点按剩余次数挑战，约每五分钟恢复一次。21 点至次日 5 点不限次数。"""
    FLOW_CHART = [
        ("start", "按设置进入个人或寮突破页"),
        ("note", "已记录今日突破上限时，直接结束任务"),
        ("title", "个人突破"),
        ("step", "进个人突破页，读右上角票数", "读不到则重读，仍读不到就跳过个人阶段"),
        ("dec", "有票且达到配置门槛?", [
            ("是", [
                ("step", "按当前票数安排挑战", "困28突破循环还会按剩余时间限制场数"),
            ]),
            ("否", [
                ("step", "个人阶段结束", "票不足不开面板；下一阶段转寮突破"),
            ]),
        ]),
        ("loop", "本轮票数未用完（按获胜场数扣票）", [
            ("step", "判定盘面等级，选取未破目标", "优先选没有失败标记的对手。降级时在完整新盘逐张退战并刷新"),
            ("step", "首次选出对手后应用个人预设，检查阵容锁", "常规进攻、保级退战、降级退战共用本页队伍"),
            ("step", "执行本场挑战", "保级时在最后一个可打目标先补足退战次数。战败可重试一次，超时后按目标是否已破判断结果"),
        ]),
        ("step", "整盘无目标时刷新", "若仍在冷却，可先转寮突破，或留在个人页等刷新"),
        ("title", "寮突破"),
        ("step", "查看寮突破进度", "已全破就结束寮阶段。每天 5 至 21 点还需确认剩余次数，约每 5 分钟恢复 1 次"),
        ("dec", "有剩余次数或处于不限次时段?", [
            ("是", [
                ("loop", "从当前列表选择对手", [
                    ("step", "跳过已破、带失败标记及今日已败的对手", "选出首个可打目标后，才在寮页应用预设"),
                    ("step", "点卡并进攻", "无法进攻时检查剩余次数，有次数则换对手"),
                    ("step", "战败或超时后重试一次", "再次失败时跳过，并将识别到的对手名字记入当日失败名单"),
                ]),
            ]),
            ("否", [
                ("step", "跳过寮阶段（次数耗尽，下轮冷却再查恢复）"),
            ]),
        ]),
        ("end", "返回庭院，汇总突破结果"),
    ]
    COUNT_DRIVEN = False  # 票数驱动（不启用按次数/时限截断的「挑战时限」配置）
    # 点击卡片后等待「进攻」按钮出现的超时（秒），个人/寮循环与退战共用
    _ATTACK_WAIT = 2

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-战斗-个人、寮突破"

        self._raid_page_teams = {}
        self.forward = True
        # 跨方法共享状态默认初始化，避免直接调用战斗方法时缺少属性
        self.personal_wait_refresh = False
        self.ryou_may_have_work = False
        self.ryou_detoured = False
        self.ryou_certainly_done = False


        self.default_config.update({
            "Tickets": 1,
            "Raid Level": 58,
            "RealmRaid": True,
            "RyouToppa": False,
            "Ryou First": False,
            "Preset Enable": False,
            "Team Name": "",
            "Group Name": "",
        })
        self.config_description.update({
            "Tickets": "至少有多少张票才去挑战个人突破",
            "RealmRaid": "进行个人突破：个人页读票，票够即打（保级/爬升/降级见流程说明）",
            "RyouToppa": "进行寮突破：以「击败次数 x/6」为准（约每 5 分钟恢复 1 次，21 点后~次日 5 点不限）",
            "Ryou First": "寮突破优先：个人突破与寮突破都选时，每轮先打寮突破再打个人突破"
                          "（默认关=先个人）；只改每轮先后顺序，冷却期间转寮等机制不变",
            "Raid Level": "结界等级目标（默认 58，0 或留空表示不检测等级、仅维持保级）。高于目标时自动降级，低于目标时自动打满升级。",
            "Preset Enable": "个人和寮各自在选出首个可挑战对手后应用队伍及御魂预设。换队失败会结束任务。",
            "Group Name": "突破队伍预设分组名（留空则不切换分组，直接在当前分组里找队伍）",
            "Team Name": "突破队伍预设名字（开启预设换队后在突破页右下角「队伍预设」面板选队并出战；"
                         "留空跳过换队，按当前阵容战斗）",
        })
        self.config_type.update({
            "RealmRaid": {"sub_configs": {True: ["Tickets", "Raid Level", "Ryou First"]}},
            "RyouToppa": {"sub_configs": {True: ["Ryou First"]}},
            "Raid Level": {"min": 0, "max": 60},
            "Tickets": {"min": 0, "max": 30},
        })
        configure_preset_settings(self.config_type)
        for key in self.RAID_COMBAT_SETTINGS:
            show_when(self.config_type, key, "RealmRaid", "RyouToppa",
                      condition=lambda cfg: cfg.get("RealmRaid") or cfg.get("RyouToppa"))
        # 突破由票数与每日次数上限驱动，次数/时限不适用
        self._drop_config_keys("AttackNumber", "Time Limit")
        # 显示顺序：两个开关在最上（票门槛/等级目标/寮优先缩进在「个人突破」下），
        # 其后才是战斗参数、拟人留证与换队预设（顺序详见 order_settings）
        order_settings(self.default_config,
                       "RealmRaid", "Tickets", "Raid Level", "Ryou First", "RyouToppa",
                       "BattleTime", "Green Enable",
                       "Humanize Enable", "Humanize Min", "Humanize Max", "Evidence Shots",
                       "Preset Enable", "Team Name", "Group Name", "翻页上限")
        # 突破页会遇到协助悬赏邀请弹窗：处理方式走全局配置（src/config.py「协作邀请」组）

    def run(self):
        self._humanize_reset()  # 每次任务启动在入口重置休息计时
        self.in_home_and_back()

        if not (self.config["RealmRaid"] or self.config["RyouToppa"]):
            self.log_warning("没有选择任何突破")
            self.Back_Home()
            return True

        # 个人/寮交替状态初始化
        self.personal_wait_refresh = False
        self.ryou_may_have_work = bool(self.config["RyouToppa"])
        self.ryou_certainly_done = False
        self.ryou_detoured = False
        self._raid_page_teams.clear()
        started = time.time()
        owner = getattr(self.executor, 'current_task', None)
        try:
            ret = self._raid_alternation()
        except TaskDisabledException:
            queue_return_home(self, owner, default_return_action, self.name)
            raise
        except RaidPresetError as exc:
            self.log_warning(str(exc))
            ret = False
        finally:
            # 正常结束或手动停止时均尽力返回主页
            self._back_home_after_task()
        self.log_summary(started, "突破小结")
        return ret

    # 突破页右侧「个人」「阴阳寮」页签中心（几何同 _raid_page_visible 旁证三的页签框体系；
    # 个人向的直切由 _personal_tickets 的「刷新」检测自纠，寮向直切后必须读数复核）
    _TAB_POINTS = {'personal': (0.955, 0.43), 'ryou': (0.95, 0.6)}
    _TAB_NAMES = {'personal': '「个人」', 'ryou': '「阴阳寮」'}

    def _raid_alternation(self, max_attacks=None):
        """个人与寮突破交替执行：个人进入刷新冷却时转打寮突破消耗等待时间，之后回到个人继续。
        寮突破全破后不再进入；仅次数耗尽则在后续个人冷却时再检查是否恢复。
        进页先核验票数/剩余次数，不足则不换预设直接结束或跳过本轮；最多交替 5 轮防死循环。
        「寮突破优先」开启时每轮先寮后个人（只改每轮先后，冷却转寮等机制不变）。
        阶段之间人还留在突破页，直接点右侧页签切换，不再关页回主页整段重进——直切到寮页签
        后以「击败次数」读数复核，读不到自动回退整套导航。
        max_attacks 透传给 realmraid_battle；返回 True 表示流程结束，False 表示无法进入结界页面。"""
        personal_pending = bool(self.config["RealmRaid"])
        ryou_pending = bool(self.config["RyouToppa"])
        ryou_first = bool(self.config.get("Ryou First"))
        guard = 0
        paused = False  # 最近一次个人阶段是否以「盘面打空且刷新冷却中」收尾
        on_page = None  # 当前所处突破页页签（'personal'/'ryou'），None=不在页上或状态未知

        def enter(page, direct):
            """进突破页并落到指定页签。direct=True 表示人还在突破页（上一阶段留下的）：
            直接点右侧页签切换，省掉关页→回主页→重进一整套；直切到寮页签后读不到
            「击败次数」（公告横幅遮挡等）就回退整套导航。返回是否到位。"""
            nonlocal on_page
            if direct and self._raid_page_visible():
                self.log_info(f"已在突破页，直接切到{self._TAB_NAMES[page]}页签")
                if page != on_page:
                    self.invalidate_lineup_lock()
                self.click_relative(*self._TAB_POINTS[page])
                self.sleep(0.6)
                if page != 'ryou':
                    on_page = page       # 个人页签由 _personal_tickets 的「刷新」检测自纠
                    return True
                if self._wait_ryou_attempts() is not None:
                    on_page = page
                    return True
                self.log_info("切到寮页签后读不到「击败次数」，回主页重进突破页")
            if not self.RealmRaid_page():
                self.log_warning("找不到结界页面")
                on_page = None
                return False
            if page == 'ryou':
                self.click_relative(*self._TAB_POINTS['ryou'])
                self.sleep(0.5)
            on_page = page
            return True

        def leave_page():
            """阶段序列到此结束：关掉突破页回主页（还有下一阶段时不走这里，靠直切衔接）。"""
            # 突破页右上角红叉常态可见（0.952 首帧即中），保守缩窗减少异常页等待
            self.wait_click_feature("Cancel_Old", time_out=1.2,
                                    threshold=0.8,
                                    box=self.box_of_screen(0.91, 0.13, 0.97, 0.23),
                                    raise_if_not_found=False)
            self.Back_Home()
            self.sleep(1)

        while (personal_pending or ryou_pending) and guard < 5:
            guard += 1
            for phase in (('ryou', 'personal') if ryou_first else ('personal', 'ryou')):
                if not (personal_pending if phase == 'personal' else ryou_pending):
                    continue
                if self._daily_capped('突破'):
                    self.log_info("突破今日次数已达上限，结束突破")
                    self.personal_wait_refresh = False
                    if on_page is not None:
                        leave_page()
                    return True
                if not enter(phase, direct=on_page is not None):
                    self.personal_wait_refresh = paused
                    return False
                if phase == 'personal':
                    self.realmraid_battle(max_attacks=max_attacks)
                    paused = self.personal_wait_refresh
                    personal_pending = paused
                    self.personal_wait_refresh = False
                else:
                    self.ryoutoppa_battle()
                    # 只有个人仍在等刷新时，才值得再来查看寮次数是否恢复。
                    ryou_pending = personal_pending and not self.ryou_certainly_done
                    self.ryou_may_have_work = ryou_pending
        if on_page is not None:
            leave_page()
        self.personal_wait_refresh = paused
        return True

    # ---------- 换队：突破页右下角「队伍预设」面板 ----------
    # 个人页与寮页共用相同布局：入口在右下角，左栏为分组列表，右侧为可滚动预设卡片列，底部为「出战」按钮
    # （个人页面板实测 1920x1080；寮页面板无独立实测、几何由确认弹窗同构旁证）；
    # 突破阵容独立锁定，须用该面板换队（出战时同时替换御魂和队伍），需停留在个人页或寮页
    _PRESET_ENTRY_BOX = (0.90, 0.79, 1.00, 0.85)
    _PRESET_ENTRY_POINT = (0.955, 0.805)   # 有效入口固定坐标，避免 OCR 框偏低导致点击失效
    # 左栏分组列覆盖整列（默认分组~分组7，y=0.285~0.705 均 conf 1.0；旧 y1=0.46 会截断分组4及以下）
    _PRESET_GROUP_BOX = (0.49, 0.25, 0.59, 0.78)
    _PRESET_NAME_BOX = (0.605, 0.245, 0.73, 0.705)
    _PRESET_GO_BOX = (0.69, 0.70, 0.80, 0.765)
    _PERSONAL_PRESET_SCROLLBAR = (0.906, 0.917, 0.298, 0.648)

    def _apply_pending_raid_team(self, page):
        if not self.config["Preset Enable"]:
            return
        spec = self._resolve_preset()
        if spec is None or self._raid_page_teams.get(page) == spec:
            return
        if not self._apply_raid_team(spec, page):
            raise RaidPresetError(f"{self._TAB_NAMES[page]}突破页换预设失败，结束任务")
        self._raid_page_teams[page] = spec

    def _apply_raid_team(self, spec, page):
        """将解析后的预设应用到指定页面（'personal'/'ryou'）的锁定阵容，返回是否成功。
        按队伍名称通过突破页「队伍预设」面板切换；spec=None（未填队伍名）跳过换队
        返回 True（空名=不换队按当前阵容）。"""
        if spec is None:
            self.log_info(f"{'寮' if page == 'ryou' else '个人'}突破未填队伍名，跳过换队，按当前阵容战斗")
            return True
        group_name = str(self.config.get("Group Name") or "").strip()
        scrollbar = self._PERSONAL_PRESET_SCROLLBAR if page == 'personal' else None
        return self.switch_team_by_page_preset(spec[1], group_name=group_name, scrollbar=scrollbar)

    def _personal_tickets(self):
        """读取个人突破页右上角票数 HUD，读不到返回 None。
        先检测个人页独有的「刷新」按钮确认页签，若不在个人页签则先切换后再读票。"""
        if not self.wait_ocr(match=re.compile(r'刷新'), box=self.box_of_screen(0.70, 0.76, 0.92, 0.95),
                             raise_if_not_found=False, time_out=1.5):
            self.log_info("突破页未见「刷新」按钮，不在个人页签，点击「个人」页签")
            self.invalidate_lineup_lock()
            self.click_relative(0.955, 0.43, after_sleep=1)
        text = self.wait_ocr(match=re.compile(r'^\d{1,2}\s*/\s*30$'), threshold=0.8,
                             box=self.box_of_screen(0.89, 0.02, 0.95, 0.1), time_out=6,
                             raise_if_not_found=False)
        if not text:
            return None
        return self._first_int(text[0].name, 0)

    def _raid_page_visible(self, time_out=6):
        """突破页判定：页首标题模板失败时用 OCR 旁证兜底（滚动公告横幅会盖住标题，
        41b/43/129c 实测模板分跌到 0.36~0.48 且同框 OCR 读不到标题）。
        旁证一：同框 OCR「结界突破」（非遮挡帧 conf 0.999）；
        旁证二：右上票数 HUD「N/N」（41b/129c 实证横幅遮挡期间个人页仍稳定可读）；
        旁证三：右侧「个人」+「阴阳寮」页签组合（寮页无右上票数 HUD；横幅遮挡寮页标题时兜底，
        10/10 突破正样本 conf 0.999~1.0，跨页零误触）。"""
        title_box = self.box_of_screen(0.40, 0, 0.65, 0.25)
        # time_out<=0 是单帧探测：框架 wait_condition 会把 0 回退成 10 秒缺省，
        # 探索地图首进曾因此空烧 10 秒才点突破——非阻塞场景改走 find_one
        found = (self.wait_feature('RealmRaid_Feature', threshold=0.7, box=title_box,
                                   raise_if_not_found=False, time_out=time_out)
                 if time_out > 0 else
                 self.find_one('RealmRaid_Feature', threshold=0.7, box=title_box))
        if found:
            return True
        if self.ocr(match=re.compile('结界突破'), box=self.box_of_screen(0.40, 0, 0.65, 0.25),
                    threshold=0.6):
            self.log_info("标题模板未命中，OCR 旁证确认在突破页")
            return True
        if self.ocr(match=re.compile(r'\d+\s*/\s*\d+'), box=self.box_of_screen(0.89, 0.02, 0.95, 0.10),
                    threshold=0.6):
            self.log_info("标题疑被公告横幅遮挡，票数 HUD 旁证确认在突破页")
            return True
        tab_hits = self.ocr(box=self.box_of_screen(0.92, 0.34, 0.99, 0.68), threshold=0.6) or []
        tab_texts = [b.name for b in tab_hits]
        if any('个人' in t for t in tab_texts) and any('阴阳寮' in t for t in tab_texts):
            self.log_info("标题疑被公告横幅遮挡，右侧「个人/阴阳寮」页签旁证确认在突破页")
            return True
        return False

    def RealmRaid_page(self):
        self.invalidate_lineup_lock()
        if not self.into_explore():
            self.log_warning("未进入探索地图")
            return False

        def click_raid():
            if self.wait_click_feature('Exploration_RealmRaid', threshold=0.7,
                                       box=self.B('bottom'),
                                       raise_if_not_found=False, time_out=6, after_sleep=1):
                self.log_info("探索 RealmRaid")
            else:
                self.log_warning("找不到探索底栏突破入口")

        # 以突破页多重旁证确认到达（点击被吞补点一次）；单帧判据不内嵌阻塞等待，
        # 确认窗的节奏由 click_entry_confirm 轮询控制
        if self.click_entry_confirm(click_raid, lambda: self._raid_page_visible(0), window=6):
            self.info_set("步骤", "进入结界突破")
            self.log_info("进入突破页面")
            return True
        self.log_warning('找不到突破')
        return False

    # 个人突破 9 张卡头像左上角六边形等级徽章中心（纯数字无前缀，等级文本格式以 screenshots/ 素材为准）
    _LEVEL_BADGES = {
        1: (0.140, 0.259), 2: (0.398, 0.259), 3: (0.659, 0.259),
        4: (0.140, 0.447), 5: (0.398, 0.447), 6: (0.659, 0.447),
        7: (0.140, 0.634), 8: (0.398, 0.634), 9: (0.659, 0.634),
    }
    # 每徽章裁剪小正方形（中心偏移, 半宽）：默认 0.02 裁剪过大时 OCR 容易漏检小数字；
    # 第二档 0.026 更宽裁剪专救裂读（真值 58 曾被拆成单 '8' 过阈）
    _LEVEL_SQUARES = [(0.0, 0.02), (0.0, 0.026)]

    def _board_level_majority(self):
        """识别个人突破盘面上各对手的结界等级（头像左上角徽章纯数字，文本格式以 screenshots/ 素材为准）。
        逐徽章小方块裁剪 OCR，返回等级众数；全部读不到时返回 None。读盘期间暂挂协作邀请门禁。"""
        saved_gate = getattr(self, '_coop_gate_suspend', False)
        self._coop_gate_suspend = True
        try:
            frame = self.executor.next_frame()
            if frame is None:
                return None
            levels = []
            for bx, by in self._LEVEL_BADGES.values():
                # 个位数读值可疑（真值 58 裂读成 '8' 实证）：默认小框读出个位数时换更宽档重试，
                # 仍是个位数则丢弃不计票，防止多卡同帧裂读到同一错值翻盘众数门限
                read = None
                for off, half in self._LEVEL_SQUARES:
                    hits = self.ocr(match=re.compile(r'\d{1,2}'),
                                    x=bx + off - half, y=by - half,
                                    to_x=bx + off + half, to_y=by + half,
                                    threshold=0.6, frame=frame)
                    parts = []
                    for b in hits or []:
                        text = b.name.strip()
                        if re.fullmatch(r'\d{1,2}', text) and b.confidence >= 0.6:
                            parts.append((b.x + b.width / 2, text))
                    if parts:
                        # 两位数偶发被拆成两个单数字框，按 x 中心排序拼接恢复完整数值
                        parts.sort(key=lambda p: p[0])
                        value = int(''.join(t for _, t in parts))
                        if value >= 10:
                            read = value
                            break
                        if read is None:
                            read = value
                if read is not None and read >= 10:
                    levels.append(read)
            # 保存各卡读数明细，供爬升判定核验众数置信度
            self._last_level_reads = list(levels)
            if not levels:
                return None
            most = max(set(levels), key=levels.count)
            self.log_info(f"盘面结界等级识别：{sorted(set(levels))}（众数 {most}，{len(levels)}/9 张）")
            return most
        finally:
            self._coop_gate_suspend = saved_gate

    def _wait_raid_entry(self):
        """进攻后等待战斗或结算，超时后区分仍在卡片面板和未知画面。"""
        def observe():
            if self.ocr(match=self.CONTINUE_TIP_RE, box=self.box_of_screen(*self.CONTINUE_TIP_BOX)):
                return 'settled'
            return self.battle_entry_state()

        entry, _ = self.wait_battle_start(observe)
        if entry is None:
            # 过场短暂残留进攻按钮，给开战完整的等待窗口后才判定仍在卡片面板。
            box = self.box_of_screen(0.22, 0.18, 0.99, 0.98)
            if (self.find_one('RealmRaid_Attack', threshold=0.7, box=box)
                    or self.ocr(match=re.compile('^进攻$'), box=box)):
                return 'not_started'
        return entry

    def _raid_retreat_once(self, x, y):
        """进入指定卡片后立即退战（点卡 → 进攻 → 战斗返回 → 确定 → 失败结算），不消耗突破券。
        进攻模板未命中时补点一次并用 OCR 兜底；退战期间暂挂协作邀请门禁以减少退出确认延迟。
        返回 True 表示完成退战并见到失败结算，False 表示未进入战斗或退战未完成。"""
        saved_gate = getattr(self, '_coop_gate_suspend', False)
        self._coop_gate_suspend = True
        try:
            if not self._raid_page_visible():
                return False
            self._prepare_personal_lineup()
            self.click_relative(x, y, after_sleep=1)
            if not self.wait_click_feature('RealmRaid_Attack', threshold=0.7,
                                           box=self.box_of_screen(0.22, 0.42, 0.99, 0.98),
                                           raise_if_not_found=False, time_out=self._ATTACK_WAIT):
                self.log_info("没有识别到进攻，再点一次卡后用 OCR 找")
                self.click_relative(x, y, after_sleep=0.5)
                if not self.wait_click_ocr(match=re.compile('进攻'),
                                           box=self.box_of_screen(0.22, 0.42, 0.99, 0.98),
                                           raise_if_not_found=False, time_out=self._ATTACK_WAIT):
                    return False
            # 点「进攻」后立即检测每日上限提示，命中则置标记并提前结束，避免白等返回键与空转降级
            if self._raid_cap_hit('退战'):
                return False
            entry = self._wait_raid_entry()
            if entry == 'settled':
                return self.Find_finish(self.BattleTime) == 2
            if entry != 'battle':
                return False
            if not self.wait_click_feature('Battle_Back', threshold=0.7, box=self.box_of_screen(0, 0, 0.1, 0.1),
                                           raise_if_not_found=False, time_out=8, after_sleep=0.1):
                return False
            button = self.wait_until(self._exit_confirmation, time_out=3, settle_time=0,
                                     post_action=lambda: self.sleep(self.BATTLE_POLL_INTERVAL))
            if not button:
                return False
            self.click_box(button, after_sleep=0.5)
            if self.wait_click_feature('Battle_Failure', threshold=0.7, box=self.B('Battle_Failure'),
                                       raise_if_not_found=False, time_out=10, after_sleep=0.5):
                self._bump('retreat')
                return True
            return False
        finally:
            self._coop_gate_suspend = saved_gate

    def _judge_climb_only(self, target):
        """续盘入口的爬升判定：仅设置 self._raid_climb，不触发降级，无返回值。
        盘面众数等级低于 target 且读数可信（读数 ≥3、众数得票 ≥3 且过半）时置 self._raid_climb = True，
        本盘暂停退四打满升级；其余情况置 False 维持退四保级。"""
        lv = self._board_level_majority()
        if lv is None:
            self._raid_climb = False
            self.log_info("续盘判级读不到（画面可能未渲染完），本盘维持退四保级")
            return
        reads = getattr(self, '_last_level_reads', [])
        votes = reads.count(lv)
        confident = len(reads) >= 3 and votes >= 3 and votes * 2 >= len(reads)
        if lv < target and confident:
            self._raid_climb = True
            self.log_info(f"续盘判级 {lv} 低于目标 {target}（{votes}/{len(reads)} 张）→ 本盘不退四，杀完升级")
        else:
            self._raid_climb = False
            if lv < target:
                self.snapshot("等级读数分歧")  # 读数置信度不足时留证备查
            self.log_info(f"续盘判级 {lv}（目标 {target}，{votes}/{len(reads)} 张）→ 维持退四保级")

    def _personal_downgrade(self, target, state, max_pages=6):
        """判断盘面结界等级并按目标等级执行降级或设置爬升标记。
        当盘面众数高于 target 时，对未破卡逐张进入即退再刷新换盘（每页 -1 级，刷新冷却中原地等待、
        不绕寮以保持降级连续，退出时恢复原标志）；低于 target 且众数可信（读数 ≥3、众数得票 ≥3 且过半）
        时置 self._raid_climb = True（暂停退四打满升级），其余情况置 False 维持保级。
        返回 'ok'=已达目标/无需降级，'skip'=读不到等级，'stuck'=刷新不可用，'cap'=连降达上限，'capped'=命中每日上限。"""
        saved = self.ryou_may_have_work
        self.ryou_may_have_work = False
        try:
            for page in range(1, max_pages + 1):
                lv = self._board_level_majority()
                if lv is None:
                    self._raid_climb = False   # 读不到：不冒险，维持保级
                    self.log_warning("盘面结界等级读不到（画面可能被遮挡或盘面未渲染完），本盘不再重复判级，换新盘后再试")
                    return 'skip'
                if lv <= target:
                    if lv < target:
                        reads = getattr(self, '_last_level_reads', [])
                        votes = reads.count(lv)
                        # 要求读数 ≥3 且众数得票 ≥3 并过半，兼顾 OCR 偶发杂音与保级安全默认
                        confident = len(reads) >= 3 and votes >= 3 and votes * 2 >= len(reads)
                        self._raid_climb = confident
                        if confident:
                            self.log_info(f"结界等级 {lv} 低于目标 {target}"
                                          f"（{votes}/{len(reads)} 张读数为 {lv}）→ 本盘不退四，打满升级")
                        else:
                            self.snapshot("等级读数分歧")
                            self.log_info(f"结界等级 {lv} 低于目标 {target}，但众数得票不足"
                                          f"（{votes}/{len(reads)} 张：{sorted(set(reads))}）→ 维持退四保级")
                    else:
                        self._raid_climb = False
                        if page > 1:
                            self.log_info(f"结界等级已降到 {lv}（≤ 目标 {target}），恢复保级")
                    return 'ok'
                self._raid_climb = False   # 高于目标走降级流程，保级/爬升语义都退出
                self.log_info(f"盘面结界等级 {lv} 高于目标 {target}，降级第 {page} 页：未破卡逐张进入即退"
                              f"（每人退一次），退完刷新（-1 级/页）")
                retreats = 0
                # 只从完整新盘进入降级，刷新成功后也是新盘。
                for card, rect in self._PERSONAL_GROUP_ROWS.items():
                    x, y = self._rect_random_point(rect)
                    for _try in range(2):
                        if self._raid_retreat_once(x, y):
                            retreats += 1
                            self.log_info(f"降级退战 {retreats}：第 {card} 张")
                            break
                        self.log_info(f"第 {card} 张退战没完成，重试一次")
                        # 退战命中每日上限时立即中止，避免对剩余卡片无效重试
                        if self._daily_capped('突破'):
                            self.log_info("突破今日次数已达上限，降级中止")
                            return 'capped'
                self.log_info(f"本页共退 {retreats} 次，刷新换盘（冷却固定 5 分钟，冷却中原地等待）")
                if self._daily_capped('突破'):
                    # 命中每日上限后无法继续降级，提前中止交由调用方收尾
                    self.log_info("突破今日次数已达上限，降级中止")
                    return 'capped'
                if not self._try_refresh_board(state, allow_repeat=True):
                    self.log_warning("刷新不可用，提前结束降级")
                    return 'stuck'
            self.log_warning(f"连降 {max_pages} 页仍未到目标等级，停止降级（防等级识别卡死空转）")
            return 'cap'
        finally:
            self.ryou_may_have_work = saved

    # 个人突破 3×3 目标卡片点击区域与「破」角标搜索区域
    _PERSONAL_GROUP_ROWS = {
        1: (0.19, 0.22, 0.35, 0.36),
        2: (0.44, 0.22, 0.60, 0.35),
        3: (0.71, 0.22, 0.86, 0.35),
        4: (0.18, 0.41, 0.35, 0.54),
        5: (0.45, 0.41, 0.61, 0.54),
        6: (0.71, 0.42, 0.87, 0.54),
        7: (0.18, 0.60, 0.35, 0.73),
        8: (0.45, 0.60, 0.61, 0.72),
        9: (0.71, 0.60, 0.87, 0.73),
    }
    _PERSONAL_FINISH_BOX = (0.11, 0.20, 0.88, 0.73)
    _REFRESH_CONFIRM_BOX = (0.35, 0.54, 0.70, 0.72)  # 刷新确认弹窗按钮行（正文行在框外，锚定不串）

    def _scan_personal_broken(self):
        """扫描个人突破盘面的「破」角标，返回归位后的卡号集合（1~9）。"""
        hits = self.find_feature(
            "Real_Raid_Finish",
            box=self.box_of_screen(*self._PERSONAL_FINISH_BOX),
            threshold=0.7,
        )
        return {self._personal_card_of(b) for b in hits}

    def _try_refresh_board(self, state, allow_repeat=False):
        """棋盘无目标时点击「刷新」更换对手；刷新无效或转寮消冷却时返回 False。
        冷却中解析倒计时并按寮突破状态决定绕寮或原地等待，刷新成功后重置新盘状态。
        allow_repeat=True 用于降级流程逐页刷新，跳过常规循环的重复刷新护栏。"""
        if allow_repeat:
            state.refreshed_once = False
        if state.refreshed_once:
            self.log_warning("刷新后仍无可挑战目标，提前结束个人突破")
            return False
        state.refreshed_once = True
        self.log_warning("棋盘上已无可挑战目标，点击刷新更换对手")
        box = self.box_of_screen(0.70, 0.76, 0.92, 0.95)
        hit = self.wait_ocr(match=re.compile(r'刷新'), box=box, raise_if_not_found=False, time_out=4)
        if not hit:
            return False
        m = re.search(r'刷新\D*(\d{1,2})[:：分]\s*(\d{1,2})?', hit[0].name)
        if m:  # 冷却中：解析剩余 mm:ss（固定5分钟冷却，OCR 误读也不会等超过5分半）
            mm = int(m.group(1))
            ss = int(m.group(2)) if m.group(2) else 0
            if self.ryou_may_have_work and not self.ryou_detoured:
                # 寮突破还有可打的：转去打寮突破消耗冷却，每次冷却只转一次防空跑
                self.ryou_detoured = True
                self.log_info(f"刷新冷却约 {mm}分{ss}秒，先转寮突破，回头再刷新")
                return False
            wait_s = min(mm * 60 + ss + 15, 320)
            self.log_info(f"刷新冷却中，原地等待 {wait_s} 秒后自动刷新")
            self.sleep(wait_s)
        # 可用（或冷却已结束）：点击刷新（129b 冷却态 OCR 读作「刷新 04:59」带空格，负向前瞻须排 \s*）
        if not self.wait_click_ocr(match=re.compile(r'刷新(?!\s*[\d:])'), box=box,
                                   raise_if_not_found=False, time_out=4, after_sleep=1.2):
            return False
        # 点刷新后先弹确认弹窗，搜索框收紧到按钮行。锚定匹配必须 re.compile——框架
        # ocr/wait_ocr 对裸 str 是全等语义，'^确定$' 曾永不命中，弹窗在屏仍报「未见」
        confirm_box = self.box_of_screen(*self._REFRESH_CONFIRM_BOX)
        if self.wait_ocr(match=re.compile('^确定$'), box=confirm_box, raise_if_not_found=False, time_out=5):
            # 确定点击落空时弹窗仍悬在屏上，后续九宫格卡点击区（y0.22-0.73 与弹窗带重叠）
            # 会在弹窗上盲点：以按钮行「确定」消失（连续 2 轮）为放行条件，被吞补点一次
            if not self.click_entry_confirm(
                    lambda: self.ocr_and_click('^确定$', box=confirm_box, time_out=1),
                    lambda: not self.ocr(match=re.compile('^确定$'), box=confirm_box),
                    window=3, signal='gone', pre_check=False):
                self.ocr_and_click('^取消$', box=confirm_box, time_out=1)   # 模态别留给后续步骤
                self.log_warning("刷新确认弹窗未关闭，放弃本次刷新")
                return False
        else:
            # 弹窗可能迟到渲染：先点一次「取消」收场，再复核是否已进冷却倒计时
            # （冷却在场说明刷新已生效，直接按新盘落地），排除「未生效却误重置盘面」
            self.ocr_and_click('^取消$', box=confirm_box, time_out=1)
            if not self.wait_ocr(match=re.compile(r'刷新\D*\d{1,2}[:：分]'), box=box,
                                 raise_if_not_found=False, time_out=1.5):
                self.log_warning("点击刷新后未见到确认弹窗且未进入冷却，放弃本次刷新")
                return False
        state.reset_board()
        state.retry = 0
        state.empty_streak = 0
        self.count = 1
        self.forward = True
        self.ryou_detoured = False  # 新盘新冷却，转寮机会重置
        self.sleep(random.uniform(1.0, 1.5))
        return True

    def _prepare_personal_lineup(self):
        self._apply_pending_raid_team('personal')
        self.ensure_lineup_locked((0.50, 0.70, 0.70, 0.90), scope='personal')

    def _run_personal_level_check(self, state):
        """对完整新盘执行一次结界等级判定与降级，返回 False 表示命中每日上限。"""
        res = self._personal_downgrade(self._num_config("Raid Level", 0), state)
        # 本盘判级结束后锁定不再重复判级，待换新盘后重置
        if res in ('ok', 'stuck', 'cap', 'skip', 'capped'):
            state.dg_block = True
        return res != 'capped'

    def _init_raid_session(self, max_attacks):
        """核对票数、场数和初始盘面。没有可用场数时跳过判级与退战。"""
        self.personal_wait_refresh = False  # 整盘无目标且刷新冷却时置 True，供外层在寮突破后回头再试
        if self._daily_capped('突破'):
            return None
        tickets = self._personal_tickets()
        if tickets is None:
            tickets = self._personal_tickets()
        if tickets is None:
            self.log_warning("未读到个人突破券，跳过个人阶段")
            return None
        minimum = max(1, self.config["Tickets"])
        if tickets < minimum:
            self.log_info(f"个人突破券 {tickets} 张，至少需要 {minimum} 张，跳过个人阶段")
            return None
        attack_num = tickets if max_attacks is None else min(tickets, max_attacks)
        if attack_num <= 0:
            return None
        self.count = 1
        self.trigger_count = 1

        res = self.find_feature("Real_Raid_Finish", box=self.box_of_screen(*self._PERSONAL_FINISH_BOX), threshold=0.7)
        lens = len(res)
        if lens == 0:
            # 入口空扫等待 0.8s 复核一次，防止单帧遮挡或结算残留将续盘误判为全新盘
            self.sleep(0.8)
            res = self.find_feature("Real_Raid_Finish", box=self.box_of_screen(*self._PERSONAL_FINISH_BOX), threshold=0.7)
            lens = len(res)
            if lens > 0:
                self.log_info(f"入口空扫复核到 {lens} 个破标——单帧抖动，按续盘恢复")
        # 按已有破标纵向分布判定续打方向，新盘默认正向
        if lens > 0:
            ys = [b.y for b in res]
            self.log_info(f"ys: {ys}")
            self.forward = sum(ys) / len(ys) < self.frame.shape[0] * 0.43  # 偏上=正着，偏下=倒着
        else:
            self.forward = True

        self.log_info(f"个人突破券 {tickets} 张，已破 {lens} 张，本轮可打 {attack_num} 场")
        # 按当前破标数定位下一目标序号，取模防止 9 破时越界（卡片序号仅含 1~9）
        self.count = lens % 9 + 1
        state = _RaidSessionState(attack_num=attack_num, saw_broken=lens > 0)
        # 结界等级调控：完整新盘（无破标）执行判级与降级，续盘仅判爬升；每个新盘只判一次
        self._raid_climb = False
        target_level = self._num_config("Raid Level", 0)
        if target_level > 0:
            if lens == 0:
                if not self._run_personal_level_check(state):
                    return None  # 命中每日上限，直接交由调用方按标记收尾
            else:
                self.log_info(f"本盘已打过 {lens} 张（续盘），只在完整新盘降级——跳过降级，继续正常打")
                # 续盘不降级，仅判断是否需要爬升（暂停退四）
                self._judge_climb_only(target_level)
        return state

    def _sync_board_state(self, state):
        """同步当轮盘面状态：扫描破标、处理换盘重置与新盘判级、统计历史失败标记。
        返回 (broken_now, failed_now)；新盘降级命中每日上限时返回 (None, None)。"""
        broken_now = self._scan_personal_broken()
        if broken_now:
            state.saw_broken = True
        else:
            if state.saw_broken:
                # 由有破标变为无破标时等待 0.8s 复核，排除单帧抖动后确认换新盘并重置盘面状态
                self.sleep(0.8)
                broken_now = self._scan_personal_broken()
                if broken_now:
                    state.saw_broken = True  # 复核看到破标 → 刚才是抖动，不算换新盘
                else:
                    state.reset_board()
            # 新盘执行一次等级判定
            if not broken_now and not state.dg_block and self._num_config("Raid Level", 0) > 0:
                if not self._run_personal_level_check(state):
                    return None, None

        # 换盘判定落定后扫描历史失败标记：未在本会话交手过的标记卡每处按 2 败抵扣退四预算，
        # 且盘上仍有其他未败可打目标时先跳过（只剩标记卡时照打）
        failed_now = self._failed_marks(self._personal_card_of, self._PERSONAL_FAIL_BOX)
        new_marks = sorted(failed_now - state.marker_counted - state.touched)
        for mk in new_marks:
            state.marker_counted.add(mk)
            state.page_losses += 2
            self.log_info(f"第 {mk} 张卡带历史失败标记（此前已败，按 2 败计），本盘败数累计 {state.page_losses}")
        if new_marks and not RealmRaidTask._personal_fail_evidence_done:
            RealmRaidTask._personal_fail_evidence_done = True  # 首次识别到历史失败标记时留证一次
            self.snapshot("个人页-历史失败标记")
        return broken_now, failed_now

    def _pick_target_or_skip(self, state, broken_now, failed_now):
        """定位当前目标并判定是否跳过、刷新或绕盘换向。
        返回 ('fight', target) | ('continue', None) | ('break', None)。"""
        target = self.count if self.forward else (10 - self.count)
        skip_reason = None
        # 统计除当前目标外未破、未败且可点击的其他目标，用于决定是否延后历史失败标记卡
        viable_others = [
            c for c in self._PERSONAL_GROUP_ROWS
            if c != target and c not in broken_now
            and c not in state.dead_targets and c not in failed_now and c not in state.touched
            and c not in state.unattackable
        ]
        if target in state.dead_targets:
            skip_reason = "此前挑战失败"
        elif target in state.unattackable:
            skip_reason = "本盘无法挑战"
        elif target in broken_now:
            skip_reason = "已破"
        elif target in failed_now and target not in state.touched and viable_others:
            skip_reason = "历史战败标记（先打没败过的）"
        if not skip_reason:
            return 'fight', target

        deferred_mark = skip_reason.startswith("历史战败标记")
        state.retry = 0  # 切换目标时重置重试计数
        if deferred_mark:
            # 延后的历史标记卡仍可挑战，不计入连续不可挑战计数
            self.log_info(f"第 {target} 个{skip_reason}，稍后再打")
        else:
            state.empty_streak += 1
            self.log_info(f"第 {target} 个{skip_reason}，跳过（已连续 {state.empty_streak} 个目标无法挑战）")
            if state.empty_streak >= 9:
                if not self._try_refresh_board(state):
                    self.personal_wait_refresh = True
                    return 'break', None
                return 'continue', None  # 刷新成功：整盘换新，从第1个重新开始
        self._advance_raid_card(state)
        return 'continue', None

    def _run_retreat_four(self, state, target, x, y, broken_now):
        """满足最后一张可打目标且非爬升模式时执行退四保级。
        退战不消耗突破券，预算按 max(0, 4 - 本盘已败数) 扣减；命中每日上限返回 False。"""
        others_unbroken = [c for c in self._PERSONAL_GROUP_ROWS if c not in broken_now and c != target]
        if not (all(c in state.dead_targets or c in state.unattackable for c in others_unbroken)
                and not state.retreated and not self._raid_climb):
            return True
        state.retreated = True
        budget = max(0, 4 - state.page_losses)
        if budget:
            for i in range(budget):
                if self._raid_retreat_once(x, y):
                    # 退战计为一场战败并记入 touched，避免后续把退战产生的失败标记当作历史标记重复计败
                    state.touched.add(target)
                    state.page_losses += 1
                    self.log_info(f"保级退战第 {i + 1}/{budget} 次完成（本盘已败 {state.page_losses} 场）")
                else:
                    self.log_warning(f"保级退战第 {i + 1}/{budget} 次没完成（下一次继续尝试）")
                    if self._daily_capped('突破'):
                        return False  # 命中每日上限，中止退战并收尾
        else:
            self.log_info(f"本盘已败 {state.page_losses} 场，退战预算用完，直接击杀")
        return True

    def _enter_raid_target(self, state, target, x, y):
        """点击目标卡片并进攻，处理每日上限和首战的自动战斗设置。
        返回 'entered' | 'capped' | 'no_tickets' | 'not_started'。"""
        self._prepare_personal_lineup()
        if self._raid_page_visible():
            self.sleep(0.5)
            self.click_relative(x, y, after_sleep=0.5)
            self.log_info(f"click: {x}, {y}")
            self.log_info("进攻")
        started = self.wait_click_feature('RealmRaid_Attack', threshold=0.7,
                                          box=self.box_of_screen(0.22, 0.42, 0.99, 0.98),
                                          raise_if_not_found=False, time_out=self._ATTACK_WAIT)
        if not started:
            # 模板未命中「进攻」时补点一次卡片并用 OCR 兜底（处理页面过渡漏点或按钮识别失败）
            self.click_relative(x, y, after_sleep=0.5)
            started = bool(self.wait_click_ocr(match=re.compile("进攻"), time_out=self._ATTACK_WAIT,
                                               box=self.box_of_screen(0.22, 0.42, 0.99, 0.98)))
            if started:
                self.log_info("模板没认出进攻按钮，再点一次卡片后用 OCR 找到了")
        if not started:
            return 'not_started'

        self.log_info(f"点击第 {target} 个")
        # 点「进攻」后立即检测每日上限提示，命中则直接结束个人阶段
        if self._raid_cap_hit('个人阶段'):
            return 'capped'

        entry = self._wait_raid_entry()
        if entry == 'not_started':
            self.click_relative(*self._TAB_POINTS['personal'], after_sleep=0.5)
            if self._personal_tickets() == 0:
                self.log_info("个人突破券已用尽，结束个人阶段")
                return 'no_tickets'
            return 'not_started'
        state.empty_streak = 0
        state.touched.add(target)  # 后续不再按该目标的失败标记重复计败。
        if entry != 'battle':
            return 'entered'  # 进攻已点，由结算流程核对结果。
        self.apply_battle_controls(first_battle=not state.team_ready)
        state.team_ready = True
        return 'entered'

    def _handle_unattackable_target(self, state, target):
        """记录无法进入战斗的目标，连续满 9 个时尝试刷新换盘。
        返回 'advance' | 'continue' | 'break'。"""
        state.empty_streak += 1
        state.unattackable.add(target)
        state.retry = 0
        self.log_warning(f"第 {target} 个目标未能开战，跳过（已连续 {state.empty_streak} 个目标无法挑战）")
        if state.empty_streak >= 9:
            if not self._try_refresh_board(state):
                self.personal_wait_refresh = True
                return 'break'
            return 'continue'  # 刷新成功：整盘换新，从第1个重新开始
        return 'advance'

    def _settle_raid_battle(self, state, target):
        """等待战斗结算并更新失败标记、重试计数与退四预算。
        返回 'retry'（战败需重试同一目标）或 'done'（本场结算完成）。"""
        # 突破战斗失败不消耗挑战券也不占票数预算：先重试同一目标，重试用尽才跳过；
        # 超时重扫破标判胜负（目标已破=获胜，同样计入已耗票数）
        res = self.Find_finish(self.BattleTime)
        if res == 2:
            state.page_losses += 1  # 每战败一场计入本盘败数
            if state.retry < 1:
                state.retry += 1
                self.log_warning(f"第 {target} 个战斗失败，重试同一目标（第 {state.retry}/1 次）")
                return 'retry'
            state.dead_targets.add(target)
            state.retry = 0
            self.log_warning(f"第 {target} 个重试后仍失败，跳过")
        elif res == 3:
            # 「超时或结算未关闭」先清「点击屏幕继续」残留再重扫破标：残留浮层会盖住
            # 目标卡「破」角标（胜利误判为败），也会吞掉后续点卡（连续未能开战）；
            # helper 探测到 tip 才点击，战斗未结束不会误点
            self._dismiss_continue_screens(
                what=f"战斗超时结算残留(第{target}个)", probe_time_out=0.7)
            broken_rescan = self._scan_personal_broken()
            if target in broken_rescan:
                res = 1
                self.log_info(f"第 {target} 个战斗超时但目标已破（结算被遮挡拖到超时），按胜利计")
            else:
                state.page_losses += 1  # 超时且未破按 1 场战败计入本盘败数
                state.dead_targets.add(target)
                state.retry = 0
                self.log_warning(f"第 {target} 个战斗超时或结算未关闭，跳过")
        if res == 1:
            state.wins += 1  # 获胜才耗券：场数预算按已耗票数结算，战败不占预算
            state.retry = 0
            state.refreshed_once = False
            # 三连胜奖励弹窗打完即查（聚宝盆无按钮、底部同位「点击屏幕继续」、
            # 背景透明露出突破页右上红 X）——不按 count 预判第几胜：败场/保级退战会让
            # count 与连胜脱钩。首探 0.7s 耐性探测封「tip 空窗竞态」（结算点掉到弹窗
            # 渲染之间 tip_gone 可能抢跑判消，弹窗泄漏会毒化下一轮盘面扫描）；耗尽自动
            # 告警+留证（helper 内置）。普通胜多付 ~0.7s，换确定无泄漏
            self._dismiss_continue_screens(
                what=f"三连胜奖励弹窗(第{self.count}个)", probe_time_out=0.7)
        return 'done'

    def _advance_raid_card(self, state):
        """移到下一张卡，扫完九张后换向。"""
        if self.count == 9:
            # 打完第 9 个目标后翻面换向并重置本轮退四与连续跳过计数；死亡标记保留至刷新时清空
            self.forward = not self.forward
            state.retreated = False
            state.empty_streak = 0
        self.count = self.count % 9 + 1

    def realmraid_battle(self, max_attacks=None):
        state = self._init_raid_session(max_attacks)
        if state is None:
            return False

        # 预算按已耗票数（获胜场数）结算：战败和退战不耗券、不占预算，票不打完不收工
        while state.wins < state.attack_num:
            self.handle_coop_invite()
            self.remember_frame()  # 缓存当前帧供异常留证

            broken_now, failed_now = self._sync_board_state(state)
            if broken_now is None:
                return False

            action, target = self._pick_target_or_skip(state, broken_now, failed_now)
            if action == 'break':
                break
            if action == 'continue':
                continue

            x, y = self._rect_random_point(self._PERSONAL_GROUP_ROWS[target])
            if not self._run_retreat_four(state, target, x, y, broken_now):
                return False

            enter_status = self._enter_raid_target(state, target, x, y)
            if enter_status == 'capped':
                return False
            if enter_status == 'no_tickets':
                return True
            if enter_status == 'entered':
                if self._settle_raid_battle(state, target) == 'retry':
                    continue
                self.log_info(f"挑战第 {target} 个对手，本轮胜场 {state.wins}/{state.attack_num}")
                self._grind_rest("结界突破")
            else:
                miss_action = self._handle_unattackable_target(state, target)
                if miss_action == 'break':
                    break
                if miss_action == 'continue':
                    continue

            self._advance_raid_card(state)
        return True

    # 寮页左下「阵容」木牌按钮（金色挂锁图标 ≈0.17,0.86；搜索框覆盖整个按钮）
    _RYOU_LOCK_BOX = (0.12, 0.78, 0.30, 0.95)

    @staticmethod
    def _ryou_lock_mask(mat):
        """生成寮页阵容锁图标的菱形掩码，仅保留菱形内部挂锁区域参与模板匹配，
        屏蔽外围会随界面主题变化的面板底色。"""
        h, w = mat.shape[:2]
        ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
        keep = (np.abs(xs - w / 2) / (w * 0.4375) + np.abs(ys - h / 2) / (h * 0.4444)) <= 0.97
        out = np.zeros((h, w), np.uint8)
        out[keep] = 255
        return out

    def _ryou_lock_state(self, time_out=2.0, *, wait_for_lock=False):
        """识别寮页阵容锁状态，返回 ('locked' | 'unlocked' | None, 命中框)。
        使用已锁/未锁成对模板配合菱形掩码匹配（阈值 0.8）；两者均未命中时返回 (None, None)。"""
        def scan():
            hits = self.find_feature(['RealmRaid_Ryou_Lock', 'RealmRaid_Ryou_Not_Lock'], threshold=0.8,
                                     box=self.box_of_screen(*self._RYOU_LOCK_BOX),
                                     mask_function=self._ryou_lock_mask)
            hit = max(hits, key=lambda b: b.confidence, default=None)
            if hit and (not wait_for_lock or hit.name == 'RealmRaid_Ryou_Lock'):
                return hit

        hit = self.wait_until(scan, time_out=time_out, settle_time=0, raise_if_not_found=False)
        if hit is None:
            return None, None
        return ('locked' if hit.name == 'RealmRaid_Ryou_Lock' else 'unlocked'), hit

    _RYOU_COUNT_BOX = (0.10, 0.775, 0.18, 0.055)   # 寮页左下角「击败次数：x/6」：x, y, 宽, 高（相对坐标）

    def _ryou_attempts(self):
        """识别寮页左下角「击败次数：x/6」中的剩余可进攻次数，返回 int；读不到返回 None。
        调用 box_of_screen 时宽高需通过关键字参数 width/height 传入。"""
        try:
            x, y, w, h = self._RYOU_COUNT_BOX
            hits = self.ocr(match=re.compile(r'击败次数[:：]\s*\d\s*/\s*\d'),
                            box=self.box_of_screen(x, y, width=w, height=h)) or []
            for b in hits:
                m = re.search(r'(\d)\s*/\s*(\d)', b.name or '')
                if m:
                    return int(m.group(1))
        except Exception as e:
            self.log_warning(f"读取寮突破剩余次数失败: {e}")
        return None

    def _wait_ryou_attempts(self):
        for attempt in range(3):
            if attempt:
                self.sleep(0.6)
            remaining = self._ryou_attempts()
            if remaining is not None:
                return remaining
        return None

    def _ryou_reenter(self) -> bool:
        """卡片面板滞留时通过回主页再重进寮页来关闭面板。确认已在寮页签返回 True；
        重进或页签切换失败返回 False，调用方须结束寮阶段（个人页 3x3 盘面不能
        按寮页 2x4 归位解读）。"""
        self.log_info("回主页后重新进入寮突破页（关掉卡片面板）")
        self.Back_Home()
        if not self.RealmRaid_page():
            self.snapshot("寮页重进失败")
            self.log_warning("回主页重进突破页失败，结束寮阶段")
            return False
        # 「刷新」按钮仅个人页可见：页签点击落空滞留个人页时补点一次，防止寮流程用
        # 2x4 归位误读个人页 3x3 盘面（21 点后不限次窗口无「击败次数」HUD 可依赖，
        # 故以个人页独有锚的消失为准）
        for attempt in range(2):
            if not self.wait_ocr(match=re.compile(r'刷新'), box=self.box_of_screen(0.70, 0.76, 0.92, 0.95),
                                 raise_if_not_found=False, time_out=1.5):
                if attempt:
                    self.log_info("补点页签后已离开个人页")
                return True
            self.log_warning("仍在个人页签（「刷新」按钮可见），补点「阴阳寮」页签")
            self.click_relative(0.95, 0.6)  # 右侧「阴阳寮」页签
            self.sleep(0.5)
        self.snapshot("寮页签切换未确认")
        self.log_warning("未能确认切到寮页签，结束寮阶段")
        return False

    # ---------- 失败标记识别与寮突破失败名单 ----------
    # 寮突破结合当日失败名单（<配置目录>/ryou_failed.json，按 0 点换日，与游戏每日刷新一致）与画面失败标记跳过打输过的目标；
    # 个人突破复用同一失败标记模板统计重启前的历史败数，并优先跳过历史失败卡。
    _RYOU_FAIL_FEATURE = 'RealmRaid_Ryou_Fail'
    _RYOU_FAIL_BOX = (0.32, 0.16, 0.87, 0.92)       # 寮页失败标记搜索区域
    _PERSONAL_FAIL_BOX = (0.11, 0.15, 0.92, 0.76)   # 个人页失败标记搜索区域（右界留足余量以覆盖第 3 列）
    _personal_fail_evidence_done = False             # 进程内首次识别到历史失败标记时留证一次
    _RYOU_NAME_X = (0.395, 0.655)                    # 寮页两列卡片寮名区域 x 起点
    _RYOU_NAME_Y = (0.215, 0.405, 0.595, 0.78)       # 寮页四行卡片寮名区域 y 起点
    _RYOU_NAME_W, _RYOU_NAME_H = (0.135, 0.15), 0.07 # 寮名区域宽高（右列略宽以容纳长寮名）

    def _failed_marks(self, card_of, box):
        """画面上带失败标记的卡号集合。card_of(命中框) → 卡号；box = (x1, y1, x2, y2)。模板不在资产目录 → 空集。"""
        if not self.feature_exists(self._RYOU_FAIL_FEATURE):
            return set()
        return {card_of(b) for b in self.find_feature(self._RYOU_FAIL_FEATURE,
                                                      box=self.box_of_screen(*box), threshold=0.8)}

    def _personal_card_of(self, b):
        """个人突破页：把卡片右缘的标记命中（「破」标/失败标记，同一位置体系）按中心位置归到 3x3 网格的 1~9 号。"""
        bx = (b.x + b.width / 2) / self.frame.shape[1]
        by = (b.y + b.height / 2) / self.frame.shape[0]
        col = 0 if bx < 0.38 else (1 if bx < 0.66 else 2)
        row = 0 if by < 0.39 else (1 if by < 0.575 else 2)
        return row * 3 + col + 1

    def _ryou_card_of(self, b):
        """把卡片右上角的一个标记命中（「破」/失败）按中心位置归到 1~8 号卡（2 列 × 4 行）。"""
        bx = (b.x + b.width / 2) / self.frame.shape[1]
        by = (b.y + b.height / 2) / self.frame.shape[0]
        col = 0 if bx < 0.66 else 1
        row = 0 if by < 0.34 else (1 if by < 0.53 else (2 if by < 0.72 else 3))
        return row * 2 + col + 1

    def _ryou_card_name(self, card):
        """读第 card 张卡上的寮名（OCR，去掉空白）；读不到返回 ''。"""
        row, col = (card - 1) // 2, (card - 1) % 2
        try:
            # 宽高必须用关键字传（框架 box_of_screen 的第 3、4 个位置参数是终点坐标）
            hits = self.ocr(box=self.box_of_screen(self._RYOU_NAME_X[col], self._RYOU_NAME_Y[row],
                                                   width=self._RYOU_NAME_W[col], height=self._RYOU_NAME_H), threshold=0.6) or []
        except Exception:
            return ''
        if not hits:
            return ''
        return re.sub(r'\s+', '', max(hits, key=lambda b: b.confidence).name or '')

    def _ryou_failed_today(self):
        """今天（按 0 点换日）打输过的寮名；文件缺失/是别的日子的/损坏 → 空集
        （存取走基类 DailyStateMixin 按日状态文件单源，与狭间暗域账本共用）。"""
        data = self.load_day_state(self.day_state_path('ryou_failed.json'), self._game_day())
        return {str(n) for n in (data or {}).get('names') or []}

    def _ryou_failed_add(self, name):
        """把打输的寮名记进今日名单（名字为空就不记）。"""
        if not name:
            return
        try:
            names = self._ryou_failed_today()
            if name in names:
                return
            names.add(name)
            self.save_day_state(self.day_state_path('ryou_failed.json'),
                                {'names': sorted(names)}, self._game_day())
            self.log_info(f"已记入今日寮突破失败名单：{name}")
        except Exception as e:
            self.log_warning(f"写入寮突破失败名单失败: {e}")

    def _lock_ryou_lineup(self):
        state, box = self._ryou_lock_state()
        if state == 'locked':
            return True
        if state != 'unlocked':
            self.log_info("未识别到寮阵容锁，进入准备页时再开战")
            self.snapshot("寮页-锁图标未识别")
            return False
        self.click(box, after_sleep=0.8)
        if self._ryou_lock_state(time_out=3, wait_for_lock=True)[0] == 'locked':
            return True
        self.log_warning("未确认寮阵容上锁，进入准备页时再开战")
        return False

    def ryoutoppa_battle(self):
        self.ryou_certainly_done = False  # 战斗结束（对手全部打完）时置 True；次数耗尽/挑战失败保持 False 以便下轮再查恢复
        if self._daily_capped('突破'):
            return True
        self.count = 1
        self.trigger_count = 1
        # 8 张寮卡按 2 列 × 4 行排列
        group_rows = {
            1: (0.40, 0.20, 0.57, 0.35),
            2: (0.67, 0.21, 0.83, 0.35),
            3: (0.40, 0.40, 0.56, 0.53),
            4: (0.67, 0.39, 0.83, 0.53),
            5: (0.40, 0.59, 0.56, 0.72),
            6: (0.67, 0.59, 0.83, 0.72),
            7: (0.40, 0.775, 0.56, 0.895),
            8: (0.67, 0.775, 0.83, 0.895),
        }
        auto_checked = False

        # 寮突破策略：按破标归位 8 卡，跳过带失败标记或当日失败名单的寮；
        # 打赢继续打同一张，打输/超时重试一次（重试不受标记与名单限制），再输则本轮跳过并记入今日失败名单；
        # 点进攻未进入战斗时，有剩余次数则跳过该卡并重进关面板，无次数则结束寮阶段。
        skipped = set()
        retried = set()        # 本次会话里已经重试过一次的卡
        retry_target = 0       # 刚打输、正等着重试一次的卡号
        failed_today = self._ryou_failed_today()   # 之前别的会话里打输过的寮名：进页面就不再试
        while True:
            self.handle_coop_invite()
            self.remember_frame()
            if not self._raid_page_visible():
                self.log_warning("找不到突破页，结束寮阶段")
                return False
            stamps = self.find_feature("Real_Raid_Finish",
                                       box=self.box_of_screen(0.32, 0.18, 0.87, 0.92),
                                       threshold=0.7)
            broken = {self._ryou_card_of(b) for b in stamps}
            lens = len(broken)
            if lens == len(group_rows) or self.ocr(match=re.compile(r'^100(?:[.．]0+)?\s*[%％]$'),
                                                   box=self.box_of_screen(0.15, 0.515, 0.255, 0.57)):
                self.log_info("寮突破已全破")
                self.ryou_certainly_done = True
                self.snapshot("寮页-全破")
                return True
            if _in_ryou_limited_window():
                left_now = self._wait_ryou_attempts()
                if left_now is None:
                    self.log_warning("未读到寮突破剩余次数，跳过本轮寮阶段")
                    return False
                if left_now == 0:
                    self.log_info("次数耗尽结束战斗")
                    self.snapshot("寮页-次数耗尽")
                    return True
            if retry_target:
                # 上一场刚打输的那张卡：重试一次，不受失败标记/名单限制
                target, name = retry_target, self._ryou_card_name(retry_target)
                retry_target = 0
                self.log_info(f"重试第 {target} 个")
            else:
                failed_marks = self._failed_marks(self._ryou_card_of, self._RYOU_FAIL_BOX)  # 之前打输过的卡
                if failed_marks:
                    self.log_info(f"画面上带失败标记的卡：{sorted(failed_marks)}，不打")
                todo = [c for c in group_rows if c not in broken and c not in skipped and c not in failed_marks]
                if not todo:
                    self.log_warning(f"没有可挑战的寮突破对手（已破 {lens} 张，其余不可挑战）")
                    self.snapshot("寮页-无可挑战对手")
                    return False
                # 之前打输过的寮按名字跳过，不点（寮名读不出的卡照常打）
                target, name = 0, ''
                for c in todo:
                    n = self._ryou_card_name(c)
                    if n and n in failed_today:
                        self.log_info(f"第 {c} 个「{n}」今天已打输过，跳过")
                        skipped.add(c)
                        continue
                    target, name = c, n
                    break
                if not target:
                    self.log_warning(f"没有可挑战的寮突破对手（已破 {lens} 张，其余今天都打输过）")
                    self.snapshot("寮页-无可挑战对手")
                    return False
            self._apply_pending_raid_team('ryou')
            self.ensure_lineup_locked(self._RYOU_LOCK_BOX, scope='ryou', check=self._lock_ryou_lineup)
            x, y = self._rect_random_point(group_rows[target])
            self.sleep(1)
            self.click_relative(x, y, after_sleep=0.5)
            started = False
            if self.wait_click_feature('RealmRaid_Attack', threshold=0.7,
                                       box=self.box_of_screen(0.32, 0.18, 0.87, 0.92),
                                       raise_if_not_found=False, time_out=self._ATTACK_WAIT):
                self.log_info(f"挑战第 {target} 个")
                self.sleep(0.3)
                started = True
            else:
                self.click_relative(x, y, after_sleep=0.5)
                if self.wait_click_ocr(match=re.compile("进攻"),
                                       time_out=self._ATTACK_WAIT,
                                       box=self.box_of_screen(0.32, 0.18, 0.87, 0.92)):
                    self.log_info(f"挑战第 {target} 个")
                    started = True
            if not started:
                # 「进攻」按钮始终在卡片面板里——找不到说明未弹出面板，跳过该卡
                self.log_info(f"点了第 {target} 张卡没有弹出进攻面板，换下一张")
                self.snapshot(f"寮页-第{target}个未弹面板")
                skipped.add(target)
                continue
            # 点「进攻」后先检测每日上限提示（不限时段），命中即干净收尾
            if self._raid_cap_hit('寮阶段'):
                return True
            entry = self._wait_raid_entry()
            if entry == 'not_started':
                if _in_ryou_limited_window():
                    left = self._wait_ryou_attempts()
                    if left is None:
                        self.log_warning("未读到寮突破剩余次数，跳过本轮寮阶段")
                        return False
                    if left == 0:
                        self.log_info("次数耗尽结束战斗")
                        return True
                self.log_warning(f"第 {target} 个目标未能开战，换下一张")
                self.snapshot(f"寮页-第{target}个未开战")
                skipped.add(target)
                if not self._ryou_reenter():
                    return False   # 滞留个人页时不能按寮页盘面继续读卡
                continue
            if entry == 'battle':
                self.apply_battle_controls(first_battle=not auto_checked)
                auto_checked = True
            res = self.Find_finish(self.BattleTime)
            if res == 1:
                self.log_info(f"第{target}个 挑战成功，继续")
                self.count += 1
                self.trigger_count += 1
                self._grind_rest("寮突破")
            elif res in (2, 3):
                # 战败或超时的卡重试一次，再败则本轮跳过并记入今日失败名单
                why = "挑战失败" if res == 2 else "挑战超时"
                if res == 3:
                    # 结算未关闭的残留会吞掉重试点卡：先点掉「点击屏幕继续」再重试
                    self._dismiss_continue_screens(
                        what=f"寮页结算残留(第{target}个)", probe_time_out=0.7)
                self.trigger_count += 1
                if target not in retried:
                    retried.add(target)
                    retry_target = target
                    self.log_warning(f"第{target}个 {why}，重试一次")
                    continue
                skipped.add(target)
                self.snapshot(f"寮页-第{target}个失败")
                self.log_warning(f"第{target}个 重试仍{why}，本轮不再打" + (
                    f"，记入今日失败名单「{name}」" if name else "（寮名没读出，下次进页面没法按名字跳过）"))
                self._ryou_failed_add(name)
