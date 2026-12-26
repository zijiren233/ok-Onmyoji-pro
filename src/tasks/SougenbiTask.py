"""业原火：御魂页的单人副本（贪之阵/嗔之阵/痴之阵三选一），每次挑战消耗 1 张对应之卷。

页面没有「组队」入口（同页的八岐大蛇、日轮之陨都有），所以只有单人一种身份。
进御魂页、点「挑战」、结算与退出复用 SoulPageSoloMixin，本类只写差异：
页签与选阵、入场券余量、挑战钮位置、锁定阵容。
"""
import re

from src.task_settings import order_settings
from src.tasks.BaseTeamDungeonTask import BaseTeamDungeonTask
from src.tasks.mixins.soul_page_solo import SoulPageSoloMixin


class SougenbiTask(SoulPageSoloMixin, BaseTeamDungeonTask):
    SUMMARY_TITLE = "业原火小结"
    PRESET_PAGE_NAME = "业原火"

    README = """## 业原火
御魂页的单人副本，可选贪之阵、嗔之阵或痴之阵。每次挑战消耗 1 张对应之卷。
## 流程
- 任务开头在庭院开启所选加成，经探索进入御魂总览页，点「业原火」塔卡并选中所选之阵。
- 开启预设换队时，先在页面「队伍预设」面板按队伍名选队出战（同时更换队伍和御魂），换队失败即结束任务。
- 锁定阵容后连续挑战，直到达到次数、时限或体力不足。
- 顶部对应之卷余量为 0，或挑战时提示之卷不足，都按完成结束。"""
    FLOW_CHART = [
        ("start", "从庭院开启已选加成"),
        ("step", "进入探索，打开御魂页，点「业原火」塔卡"),
        ("step", "选中所选之阵：贪之阵 / 嗔之阵 / 痴之阵"),
        ("dec", "开启预设换队？", [
            ("是", [("step", "在「队伍预设」面板按队伍名选队出战", "换队失败即结束任务")]),
            ("否", [("step", "沿用当前阵容")]),
        ]),
        ("loop", "按挑战次数和时限连战", [
            ("dec", "对应之卷还有余量？", [
                ("否", [("step", "结束挑战")]),
                ("是", [
                    ("step", "锁定阵容，点击「挑战」"),
                    ("step", "开启自动战斗，完成结算，关闭出现的宝藏弹窗"),
                ]),
            ]),
        ]),
        ("end", "返回庭院，关闭加成"),
    ]

    # 持久化配置键（显示名走 gettext）
    ZONE_KEY = "Sougenbi Zone"
    LAYERS = ("贪之阵", "嗔之阵", "痴之阵")

    # 探索底栏「御魂」落在总览页：一排塔卡（实帧 29/342），「业原火」塔卡面板 x 0.32-0.49、y 0.10-0.76，
    # 点面板中部进入。进入后左列才有竖排页签（OCR 可直读「业原火」）：落点已是某个塔页时点页签切换。
    CARD_RECT = (0.345, 0.30, 0.465, 0.55)
    TAB_BOX = (0.01, 0.10, 0.07, 0.60)
    # 右侧标题是「是否已切到业原火」的判据：总览页与八岐大蛇/日轮之陨页同框读不到（实帧复核）
    TITLE_BOX = (0.70, 0.12, 0.90, 0.26)
    # 三个之阵固定行位（不滚动）：点击区。选中态是行内红色笔刷底，未选中无红像素
    # （实帧选中占比 0.186、未选中 0.000，阈 0.08 两侧留量；贪/嗔选中态待真机复核）
    LAYER_RECTS = {
        "贪之阵": (0.07, 0.14, 0.19, 0.21),
        "嗔之阵": (0.07, 0.285, 0.19, 0.355),
        "痴之阵": (0.07, 0.43, 0.19, 0.50),
    }
    LAYER_RED = {"b": (0, 110), "g": (0, 110), "r": (150, 255)}
    LAYER_RED_RATIO = 0.08
    # 顶栏「贪/嗔/痴」之卷余量数字区（x0 起于卷轴图标右缘，避开图标上的字）
    TICKET_BOXES = {
        "贪之阵": (0.462, 0.02, 0.55, 0.09),
        "嗔之阵": (0.594, 0.02, 0.675, 0.09),
        "痴之阵": (0.741, 0.02, 0.80, 0.09),
    }
    # 之卷不足时点「挑战」的屏幕提示，原文
    # 「需要痴念之卷才能进行挑战，痴念之卷可以在御魂副本的挑战中获得」。
    # 与「才可以再次进入」同槽位（文字行 y 0.31-0.36），只是整行更宽（x 0.17-0.85）
    NO_TICKET_TOAST_RE = re.compile('之卷才能进行挑战')
    NO_TICKET_TOAST_BOX = (0.16, 0.29, 0.86, 0.37)
    # 「挑战」钮：无「组队」钮时左移，八岐大蛇的框（x0 0.87）只罩到「战」字右缘读不出
    SOLO_CHALLENGE_BOX = (0.78, 0.78, 0.96, 0.92)
    SOLO_LOCK_BOX = (0.53, 0.90, 0.59, 0.97)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "战斗-业原火"
        self.description = ("业原火挂机：可选 贪之阵/嗔之阵/痴之阵（单人副本），每次挑战消耗 1 张对应之卷，"
                            "按挑战次数与时限连战，之卷用完自动结束")
        self.default_config[self.ZONE_KEY] = "痴之阵"
        self.config_description.update({
            self.ZONE_KEY: "选择挑战的业原火之阵：贪之阵/嗔之阵/痴之阵，"
                           "每次挑战消耗 1 张对应的之卷（贪念之卷/嗔念之卷/痴念之卷）",
            "Preset Enable": "预设换队：进入业原火页后在底部「队伍预设」面板按队伍名选队出战"
                             "（同时替换御魂和队伍），换队失败即结束任务；"
                             "未开启或队伍名留空时按当前锁定阵容挑战",
            "Team Name": "要应用的队伍预设名称（游戏内「队伍预设」里的名字）；留空跳过换队，按当前锁定阵容战斗",
        })
        self.config_type[self.ZONE_KEY] = {"type": "drop_down", "options": list(self.LAYERS)}
        # 纯单人副本：身份、等好友与默认邀请配置不出现
        self._drop_config_keys("UserStatus", "Friend 1", "Friend 1 Tab", "Friend 2", "Friend 2 Tab",
                               "FindMode", "Team Wait", "Default Invite")
        # 显示顺序：打哪个之阵 → 场数/时限 → 战斗/加成参数 → 拟人留证 → 换队预设
        order_settings(self.default_config,
                       self.ZONE_KEY,
                       "AttackNumber", "Time Limit", "BattleTime", "Green Enable",
                       "Humanize Enable", "Humanize Min", "Humanize Max", "Evidence Shots",
                       "Buff Enable",
                       "Preset Enable", "Team Name", "Group Name", "翻页上限")

    @property
    def _layer(self):
        return self.config[self.ZONE_KEY]

    @property
    def _ticket(self):
        """对应之卷的正式名：提示原文写作「痴念之卷」（实帧），贪/嗔按同一构词。"""
        return f"{self._layer[0]}念之卷"

    # ---------- 进入页面 ----------

    def dungeon_page(self):
        return self.Sougenbi_page()

    def Sougenbi_page(self):
        """探索 → 御魂总览页 → 「业原火」塔卡 → 所选之阵。"""
        if not self._enter_soul_page():
            return False

        def click_sougenbi():
            if tabs := self.ocr(match=re.compile("业原火"), box=self.box_of_screen(*self.TAB_BOX)):
                self.click_box(tabs[0], after_sleep=1)                 # 落点已是某个塔页：点左列页签
            else:
                self.click_rect_random(self.CARD_RECT, after_sleep=1)  # 总览页：点「业原火」塔卡

        if self.click_entry_confirm(
                click_sougenbi,
                lambda: self.ocr(match=re.compile("业原火"), box=self.box_of_screen(*self.TITLE_BOX)),
                window=4):
            self.log_info("进入业原火页")
        else:
            self.log_warning("未确认业原火页标题", screenshot=True)
            return False
        layer = self._layer
        if self.click_entry_confirm(
                lambda: self.click_rect_random(self.LAYER_RECTS[layer], after_sleep=0.8),
                self._layer_selected, window=2.5):
            self.log_info(f"已选择{layer}")
            return True
        self.log_warning(f"选不中{layer}", screenshot=True)
        return False

    def _layer_selected(self):
        """所选之阵处于选中态（行内红色笔刷底）。"""
        return self.calculate_color_percentage(
            self.LAYER_RED, box=self.box_of_screen(*self.LAYER_RECTS[self._layer])) > self.LAYER_RED_RATIO

    def _sougenbi_ready(self):
        """单帧判定：右侧标题为「业原火」且所选之阵处于选中态。"""
        return bool(self.ocr(match=re.compile("业原火"), box=self.box_of_screen(*self.TITLE_BOX))
                    and self._layer_selected())

    # ---------- 入场券 ----------

    def _sougenbi_tickets(self):
        """顶栏所选之阵的之卷余量。

        读数区须是纯数字才算数：夹着其他字符（图标边缘、火焰被认成字）一律当作读不到，
        返回 None 不据此拦截——宁可多点一次「挑战」交给提示否决，也不因误读成 0 提前收工。"""
        hits = self.ocr(box=self.box_of_screen(*self.TICKET_BOXES[self._layer])) or []
        text = ''.join(hit.name for hit in sorted(hits, key=lambda hit: hit.x))
        return int(text) if text.isascii() and text.isdigit() else None

    def _solo_entry_veto(self):
        if hits := self.ocr(match=self.NO_TICKET_TOAST_RE,
                            box=self.box_of_screen(*self.NO_TICKET_TOAST_BOX)):
            return f"{self._ticket}不足（{hits[0].name}）"
        return None

    # ---------- 单场 ----------

    def _alone_round(self):
        """每圈先确认仍在业原火页且之阵选中（结算后被送离页面时重新进入），
        再查之卷余量，最后锁定阵容交给共享的单人挑战。"""
        if self.count > 1 and not self.wait_until(self._sougenbi_ready, time_out=3, settle_time=0,
                                                  raise_if_not_found=False,
                                                  post_action=lambda: self.sleep(0.3)):
            self.log_info("结算后不在业原火页，重新进入")
            if not self.dungeon_page():
                return False
        if self._sougenbi_tickets() == 0:
            self.log_info(f"{self._ticket}已用完，结束挑战")
            return 'done'
        self.ensure_lineup_locked(self.SOLO_LOCK_BOX, scope='solo')
        return super()._alone_round()
