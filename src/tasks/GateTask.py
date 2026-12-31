import re
import time

from src.task_settings import configure_preset_settings, order_settings
from src.tasks.BaseBattleTask import BaseBattleTask
from src.tasks.battle_readings import ConsecutiveThreshold

_TITLE_RE = re.compile('阴界之门')
# 提前退出和打满轮数共用结算页。
_SETTLE_RE = re.compile('共击退了|奖励将通过邮件')
_ROUND_RE = re.compile(r'^第\s*([1-9][0-9]?)\s*轮$')


class GateTask(BaseBattleTask):
    """从阴阳寮进入阴界之门，按设置选择起始轮和结束轮。"""

    TEAM_SESSION = True  # 协战房间多人玩法：休息/摸鱼不做（等待的抖动和走神停顿照做）

    README = """## 任务说明
阴界之门每周五至周日 17:00–23:00 开放，每天可挑战一次。
## 挑战设置
- 开启「预设换队」并填写队伍名后，在主界面应用该队伍和御魂。找不到指定队伍时停止。
- 开启「从寮进度开始」会从页面显示的开始轮数挑战，关闭后从第 1 轮开始。
- 「目标轮数」指最后要打完的轮次。例如从第 36 轮开始，目标填 36，只需打完一轮。设为 0 会持续挑战至游戏结算，上限为 70 轮。
- 开战后读取顶部轮次。连续两次读到大于目标的轮数才退出；目标为 0 或 70 时等待自然结算。"""

    FLOW_CHART = [
        ("start", "阴界之门"),
        ("step", "进入阴阳寮，在寮首页或神社排期中选择「阴界之门」"),
        ("step", "在活动地图点「阴界之门 攻打中」"),
        ("dec", "今天已挑战？", [
            ("是", [("step", "结束本次任务")]),
            ("否", [
                ("step", "已指定预设队伍时，先切换队伍和御魂"),
                ("step", "点「挑战」，按设置选择从寮进度或第 1 轮开始"),
                ("step", "在协战房间点「挑战」"),
                ("loop", "连战", [
                    ("step", "点击准备后，按战斗顶部的轮次确认进度"),
                    ("step", "打完目标轮后退出结算；目标为 0 或 70 时等待自然结算"),
                ]),
                ("step", "在结算页点屏幕继续"),
            ]),
        ]),
        ("step", "回主页"),
        ("end", "结束"),
    ]

    GATE_CARD_BOX = (0.05, 0.50, 0.50, 0.72)       # 神社排期板「阴界之门」卡
    MAP_BANNER_BOX = (0.85, 0.80, 1.0, 1.0)        # 寮活动地图右下「阴界之门 攻打中」横幅
    MAP_BANNER_FALLBACK_RECT = (0.94, 0.87, 0.96, 0.89)  # 横幅 OCR 未命中时的矩形随机兜底点
    MAIN_TITLE_BOX = (0.38, 0.03, 0.60, 0.16)      # 主界面标题「阴界之门」
    MAIN_CHALLENGE_BOX = (0.25, 0.81, 0.36, 0.90)  # 主界面「挑战」
    PRESET_ENTRY_BOX = (0.095, 0.80, 0.163, 0.93)  # 主界面「队伍预设」入口标签（框紧贴该标签，
                                                   # 排除右侧相邻的「式神录」，宽框会把两个标签
                                                   # 读成一块导致点中点落进式神录）
    PRESET_ENTRY_POINT = (0.130, 0.858)            # 「队伍预设」图标中心（点击固定走这里，
                                                   # 标签文字只是可见性校验，标签本身未必可点）
    POPUP_TEXT_BOX = (0.30, 0.38, 0.70, 0.48)      # 轮数确认弹窗正文
    POPUP_CANCEL_BOX = (0.34, 0.55, 0.48, 0.66)    # 弹窗「取消」（「确定」用基类通用 POPUP_OK_BOX）
    ROOM_TITLE_BOX = (0.04, 0.01, 0.20, 0.11)      # 房间「协战队伍」标题
    # 房间右下金色「挑战」徽记固定位（量测记录保留，点击已改走下方 ROOM_CHALLENGE_RECT）
    ROOM_CHALLENGE_POINT = (0.95, 0.86)
    ROOM_CHALLENGE_RECT = (0.93, 0.84, 0.97, 0.88)  # 同位矩形随机点击口径（中心=旧点；艺术字体
                                                    # OCR 读不出、模板也不同款，跳转成功由准备鼓出现校验兜底）
    READY_BOX = (0.84, 0.71, 0.99, 0.97)           # 准备鼓（与 matched_room 同位）
    ALREADY_BOX = (0.18, 0.75, 1.0, 0.98)          # 主界面「挑战/已挑战」状态同框检测（底部长条：
                                                   # 已挑战时按钮原位变为「今日已挑战」）
    CURRENT_ROUND_BOX = (0.408, 0.0, 0.505, 0.087)
    EXIT_TEXT_BOX = (0.34, 0.35, 0.66, 0.505)
    # 模式结算页锚文本带（「共击退了58轮妖怪」y0.360-0.446 /「奖励将通过邮件发送」
    # y0.597-0.647，实机 19:27）；左上退出按钮复用基类 BATTLE_EXIT_RECT +
    # _exit_via_topleft_confirm（与契灵结契战斗内退出同钮同弹窗版式）
    MODE_SETTLE_BOX = (0.30, 0.34, 0.92, 0.67)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-寮内-阴界之门"
        self.description = "寮内阴界之门，周五~周日 17:00-23:00 开放，每日一次；多人玩法全程不休息、不摸鱼"
        self.default_config.update({
            "Preset Enable": False,
            "Team Name": "",
            "Group Name": "",
            "Start From Progress": True,
            "Target Round": 0,
        })
        self.config_type.update({
            "Target Round": {"min": 0, "max": 70},
        })
        self.config_description.update({
            "Preset Enable": "预设换队：主界面「队伍预设」面板按「队伍名」选队出战（同时替换御魂和队伍），"
                             "换队失败即结束任务；该场景没有阵容锁定功能，预设出战后进挑战再手动准备",
            "Team Name": "要应用的队伍预设名称（游戏内「队伍预设」里的名字）；留空跳过换队，按当前阵容战斗",
            "Group Name": "队伍预设分组名（可选）：先定位到该分组再找队伍，留空则不切换分组、直接在当前分组里查找",
            "Start From Progress": "轮数确认弹窗的选择：开=点「确定」（从寮进度轮开打，如 36 轮）；"
                                   "关=点「取消」（从第 1 轮开始打）",
            "Target Round": "打完指定轮次后结束挑战。设为 0 会持续挑战至游戏结算。",
        })
        # 阴界之门单轮连战耗时较长，战斗超时默认提到 900 秒（基类默认 180 秒不够用）
        self.default_config["BattleTime"] = 900
        self.config_type["BattleTime"] = {"min": 60, "max": 1800}
        configure_preset_settings(self.config_type)
        self.config_description["BattleTime"] = (
            "等待下一轮或活动结算的最长时间，默认 900 秒。读到更高的轮数后重新计时。")
        # 每日一次连战，次数与时限记账都不适用；多人玩法永不触发伪装人类
        self._drop_config_keys("AttackNumber", "Time Limit",
                               "Humanize Enable", "Humanize Min", "Humanize Max")
        # 显示顺序：从进度开打/目标轮数 → 战斗参数 → 留证 → 换队预设
        order_settings(self.default_config,
                       "Start From Progress", "Target Round",
                       "BattleTime", "Green Enable", "Evidence Shots",
                       "Preset Enable", "Team Name", "Group Name", "翻页上限")

    def run(self):
        self._humanize_reset()
        t0 = time.time()
        try:
            self.in_home_and_back()

            if not self.gate_page():
                self.log_warning("没有进入阴界之门页面")
                self._back_home_after_task()
                return False
            return self.battle()
        finally:
            self.log_summary(t0, "阴界之门小结")

    def gate_page(self):
        """进阴阳寮并到达阴界之门主界面；落位可能是寮首页或神社页，两态都兼容
        （入口编排走 HomeNavMixin.enter_lodge_schedule_card 单源，与狭间暗域共用）。"""
        return self.enter_lodge_schedule_card(_TITLE_RE, self.GATE_CARD_BOX, self._to_gate_main)

    def _to_gate_main(self):
        """寮活动地图 → 点右下「阴界之门 攻打中」横幅 → 主界面（标题复核）。
        横幅点击走基类 click_entry_confirm 单源（转场 2-4s，确认窗 4s；被吞补点一次）。"""
        self.info_set("步骤", "寮活动地图")
        if not self.wait_ocr(match=re.compile('攻打中'), box=self.box_of_screen(*self.MAP_BANNER_BOX),
                             raise_if_not_found=False, time_out=8):
            self.log_warning("寮活动地图上没找到「阴界之门 攻打中」横幅", screenshot=True)
            return False
        def click():
            # 每次尝试（含补点）都重新定位横幅，不重放旧帧坐标；OCR 命中失败时
            # 按横幅带内固定点矩形随机兜底
            hit = self.ocr(match=_TITLE_RE, box=self.box_of_screen(*self.MAP_BANNER_BOX))
            if hit:
                self.click_box(hit[0], after_sleep=0.5)
            else:
                self.click_rect_random(self.MAP_BANNER_FALLBACK_RECT, after_sleep=0.5)
        if not self.click_entry_confirm(
                click,
                lambda: bool(self.wait_ocr(match=_TITLE_RE,
                                           box=self.box_of_screen(*self.MAIN_TITLE_BOX),
                                           raise_if_not_found=False, time_out=0.3)),
                window=4.0):
            self.log_warning("点了入口横幅但没等到主界面标题", screenshot=True)
            return False
        self.log_info("进入阴界之门主界面")
        return True

    def battle(self):
        """进入连战并等待结算；进场后失去画面时保留现场。"""
        return_home = True
        try:
            # 「挑战/已挑战」同框等待：可挑战时字样一出现即走挑战分支（零空等），
            # 已挑战即时判定收工；wait_ocr 同时覆盖落位转场的出现延迟。
            # 已挑战时按钮原位文案是「今日已挑战」，靠 re.search 子串语义命中「已挑战」
            hit = self.wait_ocr(match=re.compile('已挑战|挑战'),
                                box=self.box_of_screen(*self.ALREADY_BOX),
                                raise_if_not_found=False, time_out=4)
            if not hit:
                self.log_warning("主界面没等到「挑战」或「已挑战」", screenshot=True)
                return False
            if any('已挑战' in h.name for h in hit):
                self.log_info("今日阴界之门已挑战，无需再打")
                return True
            self.info_set("步骤", "主界面准备")
            target = int(self.config.get("Target Round") or 0)
            start_from_progress = bool(self.config.get("Start From Progress"))
            if team_name := self._preset_swap_team():
                if not self.switch_team_by_page_panel(
                        team_name,
                        str(self.config.get("Group Name") or "").strip(),
                        entry_box=self.PRESET_ENTRY_BOX,
                        entry_point=self.PRESET_ENTRY_POINT,
                        # 分组列 x 0.029-0.116（文字 0.046-0.098 / 0.286-0.383，这一版只有
                        # 默认分组/分组2）；卡片列 x 0.131-0.427（队名文字 0.169-0.387 / 0.269-0.704）
                        group_box=(0.029, 0.266, 0.116, 0.742),
                        name_box=(0.131, 0.266, 0.427, 0.705),
                        go_box=(0.23, 0.70, 0.33, 0.79),
                        # 卡列右缘滑槽：暗红轨道 cx 0.4412（用户裁片定 x），螺母（滑块）中心
                        # 0.298、槽到 0.707，行程下锚=槽尾-半螺母 0.682
                        scrollbar=(0.436, 0.447, 0.298, 0.68)):
                    self.log_warning("阴界之门「队伍预设」面板换队失败（找不到队伍或面板未响应），结束任务")
                    return False
            if not self.wait_click_ocr(match=re.compile('挑战'), box=self.box_of_screen(*self.MAIN_CHALLENGE_BOX),
                                       raise_if_not_found=False, time_out=2, after_sleep=1):
                self.log_warning("找不到主界面「挑战」按钮", screenshot=True)
                return False
            # 轮数确认弹窗（寮进度>1 时出现）：按配置点 确定/取消，两者都会进组队
            hit = self.wait_ocr(match=re.compile('战斗开始进行挑战'), box=self.box_of_screen(*self.POPUP_TEXT_BOX),
                                raise_if_not_found=False, time_out=3)
            if hit:
                button, area = ('确定', self.POPUP_OK_BOX) if start_from_progress else ('取消', self.POPUP_CANCEL_BOX)
                if not self.wait_click_ocr(match=button, box=self.box_of_screen(*area),
                                           raise_if_not_found=False, time_out=3, after_sleep=1):
                    self.log_warning("未能选择阴界之门的起始轮数", screenshot=True)
                    return False
            # 协战队伍房间 → 点右下挑战徽记（固定位点击，靠准备鼓出现验证跳转成功）
            if not self.wait_ocr(match=re.compile('协战队伍'), box=self.box_of_screen(*self.ROOM_TITLE_BOX),
                                 raise_if_not_found=False, time_out=8):
                self.log_warning("没进到协战队伍房间", screenshot=True)
                return False
            self.log_info("协战队伍房间就位，点挑战进入准备")
            return_home = False
            self.click_rect_random(self.ROOM_CHALLENGE_RECT, after_sleep=2)
            return_home = self._ready_loop(target)
            return return_home
        finally:
            if return_home:
                self._back_home_after_task()
            else:
                # 进了房没确认打完（失去画面、超时、中途出错）：人可能还在战斗里，保留现场给人工处理
                self._keep_scene = True

    def _ready_loop(self, target=0):
        """准备鼓用于开战。目标轮取自战斗顶栏，打满 70 轮则等游戏自然结算。"""
        state, _ = self.wait_battle_start(self._gate_battle_state, timeout=18, rect=self.READY_BOX)
        if state == 'settled':
            return self._settle_click_through()
        if state != 'battle':
            self.log_warning("未确认阴界之门已开战或结算", screenshot=True)
            return False
        self.change_auto()
        return self._watch_target(target)

    def _gate_battle_state(self):
        if self.ocr(match=_SETTLE_RE, box=self.box_of_screen(*self.MODE_SETTLE_BOX)):
            return 'settled'
        if self._current_round() is not None:
            return 'battle'

    def _current_round(self):
        hits = self.ocr(match=_ROUND_RE, box=self.box_of_screen(*self.CURRENT_ROUND_BOX))
        if len(hits) == 1:
            number = int(_ROUND_RE.fullmatch(hits[0].name).group(1))
            if number <= 70:
                return number
        return None

    def _watch_target(self, target):
        rounds = ConsecutiveThreshold(1, frames=2)
        settle_box = self.box_of_screen(*self.MODE_SETTLE_BOX)
        highest = 0
        deadline = time.monotonic() + self.BattleTime

        def observe():
            nonlocal highest, deadline
            number = self._current_round()
            if rounds.observe(number):
                # 用两帧共同支持的轮次刷新超时，单帧误读到高层不能盖过后续进度。
                if rounds.confirmed > highest:
                    highest = rounds.confirmed
                    deadline = time.monotonic() + self.BattleTime
                if 0 < target < 70 and rounds.confirmed > target:
                    return 'settled' if self.ocr(match=_SETTLE_RE, box=settle_box) else 'target'
            if number is None:
                if self.ocr(match=_SETTLE_RE, box=settle_box):
                    return 'settled'
                if self.ready_drum_button(self.READY_BOX):
                    state, _ = self.wait_battle_start(self._gate_battle_state, timeout=18, rect=self.READY_BOX)
                    if state != 'battle':
                        return state or 'timeout'
            if time.monotonic() >= deadline:
                return 'settled' if self.ocr(match=_SETTLE_RE, box=settle_box) else 'timeout'
            return None

        state = self.wait_until(observe, time_out=60 * 60, settle_time=0,
                                post_action=lambda: self.sleep(0.4))
        if state == 'settled':
            return self._settle_click_through()
        if state != 'target':
            self.log_warning("等待阴界之门轮次或结算超时", screenshot=True)
            return False
        self.log_info(f"已确认至少进入第 {rounds.confirmed} 轮，目标第 {target} 轮已打完")
        self.click_rect_random(self.BATTLE_EXIT_RECT, after_sleep=0.3)

        def exit_or_settlement():
            frame = self.frame
            if frame is None:
                return None
            if self.ocr(match=_SETTLE_RE, box=settle_box, frame=frame):
                return 'settled' if self.frame is frame else None
            prompt = ''.join(hit.name for hit in self.ocr(box=self.box_of_screen(*self.EXIT_TEXT_BOX), frame=frame))
            if '退出后根据当前消灭数立即结算' in prompt and '无法再参与阴界之门' in prompt:
                buttons = self.ocr(match='确定', box=self.box_of_screen(*self.POPUP_OK_BOX), frame=frame)
                if buttons and self.frame is frame:
                    return buttons[0]

        result = self.wait_until(exit_or_settlement, time_out=5, settle_time=0)
        if not result:
            self.log_warning("未能确认阴界之门的退出结算弹窗", screenshot=True)
            return False
        if result != 'settled':
            self.click_box(result, after_sleep=0.5)
        return self._settle_click_through()

    def _settle_click_through(self):
        """确认模式结算页后，点屏幕继续并等待回到主界面。"""
        if not self.wait_ocr(match=_SETTLE_RE, box=self.box_of_screen(*self.MODE_SETTLE_BOX),
                             raise_if_not_found=False, time_out=12):
            self.log_warning("未确认阴界之门结算", screenshot=True)
            return False
        self.log_info("模式结算页确认，点屏幕继续")
        self.click_rect_random((0.30, 0.80, 0.72, 0.98), after_sleep=1)
        if self.wait_ocr(match=_TITLE_RE, box=self.box_of_screen(*self.MAIN_TITLE_BOX),
                         raise_if_not_found=False, time_out=8):
            self.log_info("已回主界面，连战收工")
            return True
        self.log_warning("结算后未确认已回到阴界之门主界面", screenshot=True)
        return False
