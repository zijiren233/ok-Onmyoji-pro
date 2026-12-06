import re
import time
from datetime import date, timedelta

from src.tasks.BaseBattleTask import BaseBattleTask

class BondlingTask(BaseBattleTask):
    """契灵探查、式盘选择与结契挑战。"""

    README = """## 选择模式
「只刷探查」在目标地域战斗，积攒契灵球。选择低级、中级或高级盘子会进入结契，分别使用百物、千咒或万象式盘。
## 队伍与消耗
- 探查和结契可以各用一套预设。队伍名留空时沿用当前阵容，指定的队伍无法应用时停止。
- 有目标契灵时先结契。目标槽位空时，「直接结束」收工，「探查」搜一场再检查目标槽位。「鸣契石召唤」每次召唤一只，无法召唤时结束。「优先召唤再探查」在无法召唤时转探查。
- 开启「允许购买鸣契石」后，缺石时每次用 30 契忆购买 1 个，每周最多 10 个。契忆不足可在下一场后再买，本周售罄则等下周。
- 式盘用完时，只有开启该档式盘的购买选项且游戏允许购买，才会购买一个。
- 百物和千咒式盘可以开启「连续使用式盘」。关闭时，捕捉失败会放弃本次结契并重新挑战。手动选盘画面持续 4 秒时退出。"""

    FLOW_CHART = [
        ("start", "从探索进入契灵之境，选择目标地域"),
        ("dec", "运行模式", [
            ("只刷探查", [
                ("step", "点「探查」进入战斗", "首次可用探查预设出战，战败可重试一次。"),
                ("end", "球槽已满、达到每日上限或用完设定次数、时间时结束"),
            ]),
            ("使用式盘", [
                ("step", "打开目标契灵的球槽", "空槽时按召唤模式结束、鸣契或探查。允许购石时每次购买 1 个。"),
                ("step", "确认式盘余量和结契设置", "缺盘时按购买开关处理。指定的式盘选不中时停止。"),
                ("step", "应用术印和结契队伍设置，开始挑战"),
                ("dec", "捕捉结果", [
                    ("成功", [("step", "领取奖励，回到探查页选择下一只")]),
                    ("失败", [("step", "按设置继续用盘或放弃本次结契，重新挑战")]),
                ]),
                ("end", "达到次数、时限或每日上限，或式盘用尽时结束"),
            ]),
        ]),
    ]

    COUNT_DRIVEN = True
    SUMMON_MODES = ("鸣契石召唤", "直接结束", "探查", "优先召唤再探查")

    # ── 契灵类型 → 地域（平安京 / 逢魔之原） ──
    CLASS_AREA = {
        "镇墓兽": "平安京", "茨球": "平安京", "小黑": "平安京", "火灵": "平安京",
        "针女": "逢魔之原", "薙魂": "逢魔之原", "月魔兔": "逢魔之原", "狐火": "逢魔之原",
    }
    # 契灵类型 → 探查首页 4 槽固定下标（0=针女/镇墓兽, 1=薙魂/茨球, 2=月魔兔/小黑, 3=狐火/火灵）
    CLASS_SLOT = {
        "镇墓兽": 0, "茨球": 1, "小黑": 2, "火灵": 3,
        "针女": 0, "薙魂": 1, "月魔兔": 2, "狐火": 3,
    }
    SUMMON_TITLE_BOX = (0.35, 0.06, 0.65, 0.16)  # 「请选择鸣契的契灵数量」标题框
    SUMMON_BTN_BOX = (0.42, 0.83, 0.58, 0.94)    # 「1 鸣契」按钮框
    SUMMON_STOCK_BOX = (0.891, 0.007, 0.954, 0.077)  # 鸣契面板右上鸣契石 x/30
    SUMMON_STONE_PLUS_BOX = (0.945, 0.009, 0.988, 0.082)
    SUMMON_CLOSE_BOX = (0.717, 0.090, 0.738, 0.120)
    STONE_SHOP_TITLE = (0.45, 0.156, 0.55, 0.215)
    STONE_SHOP_LEFT = (0.441, 0.20, 0.56, 0.27)
    STONE_SHOP_QUANTITY = (0.429, 0.62, 0.516, 0.716)
    STONE_SHOP_PRICE = (0.505, 0.765, 0.547, 0.837)
    STONE_SHOP_FUNDS = (0.722, 0.007, 0.813, 0.078)
    STONE_SHOP_NOTICE = (0.40, 0.290, 0.60, 0.375)
    STONE_LIMIT_RE = re.compile(r'超过每周限购|本周(?:已达购买上限|已售罄)')
    STONE_REMAINING = r'[（(]?剩余\s*(\d+)\s*个[）)]?'

    # ── 界面定位框（box_of_screen 端点坐标约定） ──
    EXPAND_ARROW_BOX = (0.562, 0.940, 0.580, 0.970)  # 底栏收起时的 » 展开箭头（框偏左会误点地域鬼王，取窄框）
    BONDLING_ICON_BOX = (0.75, 0.84, 0.88, 0.97)  # 底栏展开后「契灵之境」图标（模板匹配，不随镜头移动）
    EXPAND_BAR_BOX = (0.55, 0.84, 0.90, 1.0)      # 底栏展开后文字行兜底 OCR 紧框
    AREA_BTN_BOX = (0.03, 0.84, 0.11, 0.98)   # 探查界面左下「地域」按钮
    AREA_BOXES = {                            # 地域选择页两个竖排招牌（仅用于 OCR 确认，招牌本身不可点）
        "平安京": (0.34, 0.30, 0.45, 0.58),
        "逢魔之原": (0.66, 0.08, 0.77, 0.38),
    }
    AREA_CLICK_RECTS = {                      # 招牌旁边的岛屿地面（点文字招牌无效）
        "平安京": (0.46, 0.42, 0.56, 0.52),
        "逢魔之原": (0.52, 0.18, 0.62, 0.28),
    }
    SEARCH_BTN_BOX = (0.86, 0.76, 0.99, 0.96)  # 探查按钮（右下）
    FIRE_BOX = (0.85, 0.74, 1.0, 0.97)         # 结契「挑战」按钮（右下）
    LOCK_BOX = (0.52, 0.88, 0.70, 0.98)        # 结契页(x≈0.565)与探查首页(x≈0.655)底栏「阵容」锁
    # 顶部盘子计数与 + 购买按钮
    PLATE_BOXES = {
        "低级盘子": (0.40, 0.01, 0.51, 0.08),
        "中级盘子": (0.56, 0.01, 0.66, 0.08),
        "高级盘子": (0.71, 0.01, 0.81, 0.08),
    }
    PLATE_PLUS_POS = {
        "低级盘子": (0.518, 0.041),
        "中级盘子": (0.667, 0.041),
        "高级盘子": (0.817, 0.042),
    }
    PLATE_PLUS_BOXES = {                      # + 号模板检测框（无 + 号=已达购买上限）
        "低级盘子": (0.495, 0.015, 0.540, 0.070),
        "中级盘子": (0.645, 0.015, 0.690, 0.070),
        "高级盘子": (0.795, 0.015, 0.840, 0.070),
    }
    BUY_PLATE_KEY = {
        "低级盘子": "Buy Low Plate",
        "中级盘子": "Buy Mid Plate",
        "高级盘子": "Buy High Plate",
    }
    STONE_BOX = (0.67, 0.01, 0.75, 0.08)       # 探查首页顶部鸣契石 x/30（避开体力位置）
    # 结契页「队伍预设」入口与「结契设置」面板
    # 入口行 协战/契灵录/队伍预设/式神录 实测 y≈0.80-0.885（44b 面板展开图），「队伍预设」文字 x≈0.583-0.643
    PRESET_BTN_BOX = (0.52, 0.78, 0.73, 0.88)
    PRESET_BTN_POS = (0.618, 0.81)               # 「队伍预设」图标中心，OCR 框偏低点图标不点文字
    SETTINGS_BTN_BOX = (0.03, 0.59, 0.12, 0.67)
    # 顶部两个开关（开启时左半滑槽为暖橙 RGB≈[223,150,56]）
    SETTINGS_MINIMAL_TRACK = (0.599, 0.226, 0.616, 0.246)
    SETTINGS_MINIMAL_POS = (0.618, 0.236)
    SETTINGS_AUTO_TRACK = (0.599, 0.286, 0.616, 0.306)
    SETTINGS_AUTO_POS = (0.618, 0.296)
    # 选择默认结契式盘：点的是每个盘子右上角的圆圈单选钮（非盘体；
    # 圆心实测 144a/144b/144c/145 四帧一致 ≈(0.420/0.529/0.637, 0.418)，点半径 25px）
    SETTINGS_PLATE_POS = {
        "低级盘子": (0.420, 0.418),            # 百物式盘
        "中级盘子": (0.529, 0.418),            # 千咒式盘
        "高级盘子": (0.637, 0.418),            # 万象式盘
    }
    SETTINGS_PLATE_INSUFFICIENT_BOX = (0.30, 0.27, 0.80, 0.40)  # 「XX式盘不足」toast 带（y≈0.30-0.36）
    SETTINGS_CONT_YES = (0.411, 0.675)         # 连续使用式盘(最多10次)至结契成功：是
    SETTINGS_CONT_NO = (0.569, 0.675)          # 连续使用式盘至结契成功：否（百物最多10次/千咒最多5次/万象无此项）
    SETTINGS_BOND_YES = (0.411, 0.805)         # 优先连接羁绊式神：是
    SETTINGS_BOND_NO = (0.569, 0.805)          # 优先连接羁绊式神：否
    SETTINGS_OK_BOX = (0.51, 0.85, 0.64, 0.94)
    # 术印联结按钮与 6 位阴阳师/英杰头像中心
    SPELL_LINK_BTN_BOX = (0.88, 0.66, 0.99, 0.75)
    SPELL_LINK_POS = {
        "神乐": (0.11, 0.35),
        "源博雅": (0.22, 0.56),
        "晴明": (0.40, 0.66),
        "八百比丘尼": (0.60, 0.66),
        "源赖光": (0.78, 0.56),
        "藤原道长": (0.87, 0.35),
    }
    # 结契页「队伍预设」面板几何（44b_契灵_结契页_队伍预设面板打开 实测 1920x1080）：
    # 分组列 x≈0.328-0.411；卡名列（⑬麒麟/⑭金币/⑮月魔兔）x≈0.476-0.529；出战 (0.536-0.622, 0.676-0.722)；
    # 确认弹窗沿用全游戏同版式取消/确定（05/09/40/43 实证）
    _PRESET_GO_BOX = (0.52, 0.65, 0.64, 0.73)
    _PRESET_NAME_BOX = (0.43, 0.20, 0.62, 0.65)
    _PRESET_GROUP_BOX = (0.33, 0.21, 0.42, 0.68)
    _PRESET_CONFIRM_BOX = (0.38, 0.55, 0.72, 0.70)
    # 探查首页（契灵之境）「队伍预设」面板几何（实测 1920x1080，面板整体
    # 比结契页偏右）：分组列 x≈0.465-0.555；卡名列（①葛叶土单…行名文字 0.602-0.672）
    # 右缘 0.85（滑槽 0.867-0.885 实测差分，R3 真图自适应命中 cx 0.876）；出战
    # (0.694-0.733, 0.666-0.707)；底栏入口文字条「契灵录队伍预设式神录」(0.656-0.849,
    # 0.829-0.866)（OCR 为合并条，子串命中后点固定图标中心防点偏）
    _EXPLORE_PRESET_ENTRY_BOX = (0.65, 0.80, 0.87, 0.88)
    _EXPLORE_PRESET_ENTRY_POINT = (0.752, 0.795)
    _EXPLORE_PRESET_GROUP_BOX = (0.46, 0.21, 0.56, 0.70)
    _EXPLORE_PRESET_NAME_BOX = (0.565, 0.20, 0.85, 0.70)
    _EXPLORE_PRESET_GO_BOX = (0.67, 0.64, 0.76, 0.72)
    # 探查首页 4 个契灵槽位中心
    BALL_SLOTS = [(0.19, 0.72), (0.35, 0.75), (0.55, 0.69), (0.74, 0.70)]
    MANUAL_PLATE_BOX = (0.42, 0.50, 0.60, 0.78)
    CAP_RESULT_BOX = (0.20, 0.30, 0.96, 0.94)  # 结契失败（放弃/再次结契）与结契成功展示页（联结成功/升至 N 级解锁）合并框

    # 结契结算合并正则（覆盖：成功展示页/失败放弃/式盘不足）
    CAP_RESULT_RE = re.compile('结契成功|捕获成功|升至10级解锁|升至20级解锁|联结成功|结契失败|捕获失败|再次结契|放弃结契|放弃|获得奖励|式盘不足')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.name = "战斗-契灵之境"
        self.default_config.update({
            "Bondling Mode": "只刷探查",
            "Bondling Class": "镇墓兽",
            "Minimal Mode": True,
            "Continuous Catch": False,
            "Priority Bond": False,
            "Summon Mode": "探查",
            "Buy Summon Stone": False,
            "Buy Low Plate": False,
            "Buy Mid Plate": False,
            "Buy High Plate": False,
            "Preset Enable": False,
            "Group Name": "",
            "Team Name": "",
            "Explore Preset Enable": False,
            "Explore Group Name": "",
            "Explore Team Name": "",
            "Spell Link": "不切换",
            "Summary Notify": True,
        })
        self.config_description.update({
            "Bondling Mode": "只刷探查=只打探查战斗攒球不结契；低/中/高级盘子=自动在游戏「结契设置」"
                             "中选择对应的百物/千咒/万象式盘进行结契",
            "Bondling Class": "目标契灵（决定进入哪个地域：镇墓兽/茨球/小黑/火灵=平安京，"
                              "针女/薙魂/月魔兔/狐火=逢魔之原）",
            "Continuous Catch": "对应游戏「结契设置」的「连续使用式盘至结契成功」（百物最多10次/千咒最多5次，"
                                "万象必定成功无此项）：关=每次只抓一次；开=游戏内连续使用至成功",
            "Minimal Mode": "对应游戏「结契设置」的「结契极简模式」（默认开）；「自动结契」由任务强制开启",
            "Priority Bond": "对应游戏「结契设置」的「优先连接羁绊式神」（是/否）",
            "Summon Mode": "目标槽位空时生效。鸣契石召唤每次使用 1 个石头，无法召唤时结束。"
                           "优先召唤再探查会在无法召唤时探查一场，再检查目标槽位。",
            "Buy Summon Stone": "缺少鸣契石时用 30 契忆购买 1 个，每周最多 10 个。契忆不足时跳过本次购买。",
            "Buy Low Plate": "低级盘子（百物式盘）用完时自动点 + 购买 1 个（独立开关防切换模式误买）",
            "Buy Mid Plate": "中级盘子（千咒式盘）用完时自动点 + 购买 1 个（独立开关防切换模式误买）",
            "Buy High Plate": "高级盘子（万象式盘）用完时自动点 + 购买 1 个（独立开关防切换模式误买）",
            "Preset Enable": "预设换队：开启后进入结契页时在底栏「队伍预设」面板按「队伍名」选队出战"
                             "（同时替换御魂和队伍）；换队失败直接结束结契，不按当前阵容硬打。"
                             "只刷探查模式不使用预设",
            "Group Name": "结契页队伍预设分组名（留空则不切换分组，直接在当前分组里找队伍）",
            "Team Name": "结契页队伍预设名字（开启预设换队后按此名字在「队伍预设」面板选队并出战；留空跳过换队，按当前阵容战斗）",
            "Explore Preset Enable": "探索预设换队开关：开启后探查阶段在契灵之境「队伍预设」面板按「探索队伍名」选队"
                                     "并出战（完整周期补全）；关/留空探索队伍名=不换队按当前阵容点「探查」",
            "Explore Group Name": "探索分组名（探查阶段契灵之境「队伍预设」面板的分组，留空则不切换分组）",
            "Explore Team Name": "探索队伍名（完整周期）：探查阶段在契灵之境「队伍预设」面板按此"
                                 "名字选队并点「出战」（出战=直接以该队开战，替代本轮点「探查」）；留空=不换队"
                                 "按当前阵容点「探查」。换队失败按失败收尾（与结契换队同口径，不拿当前阵容硬打）",
            "Spell Link": "术印联结目标（35% 概率 UP）：不切换=保持游戏当前选择；"
                          "选具体角色时首进结契页自动切换，已选则不重复点击以防取消",
            "Summary Notify": "任务结束时推送运行小结通知（战绩/用时/休息等）",
        })
        self.config_type.update({
            "Bondling Mode": {
                "type": "drop_down",
                "options": ["只刷探查", "低级盘子", "中级盘子", "高级盘子"],
                "sub_configs": {mode: ["Summon Mode"] for mode in self.PLATE_BOXES},
            },
            "Summon Mode": {
                "type": "drop_down",
                "options": list(self.SUMMON_MODES),
                "sub_configs": {mode: ["Buy Summon Stone"] for mode in ("鸣契石召唤", "优先召唤再探查")},
            },
            "Bondling Class": {
                "type": "drop_down",
                "options": ["镇墓兽", "茨球", "小黑", "火灵", "针女", "薙魂", "月魔兔", "狐火"],
            },
            "Spell Link": {
                "type": "drop_down",
                "options": ["不切换", "神乐", "源博雅", "晴明", "八百比丘尼", "源赖光", "藤原道长"],
            },
        })

    # ---------- 编排 ----------

    def run(self):
        self._humanize_reset()
        t0 = time.time()
        try:
            return self._run_impl()
        finally:
            # 契灵全程不开加成，无需收尾关加成；回主页由 _run_impl 成功路径自行完成
            self.log_summary(t0, "契灵小结", notify=bool(self.config.get("Summary Notify", True)))

    def _run_impl(self):
        if self._daily_capped('契灵'):
            self.log_info("契灵今日次数已达上限，任务结束")
            return True
        self.in_home_and_back()
        self.count = 1
        self.trigger_count = 1  # 跨次运行复用实例时重置战斗计数，确保首战自动检测正常触发
        self._catch_settings_applied = False
        self._spell_link_applied = False
        self._bondling_team_ready = None
        self._explore_team_ready = None
        self._plate_few_popup_handled = False  # 式盘较少弹窗门闸（勾选今日不再提示后当日不再弹）
        # 换队统一在结契页「队伍预设」面板按 Group Name / Team Name 执行，不走式神录编号
        if not self.Bondling_page():
            self.log_warning("进不了契灵之境（入口/标题识别失败），已留证", screenshot=True)
            return False
        if not self._goto_area():
            self.log_warning("选不了地域（平安京/逢魔之原识别失败），已留证", screenshot=True)
            return False
        mode = self.config["Bondling Mode"]
        if mode == "只刷探查":
            ok = self._run_search()
        else:
            ok = self._run_catch_mode()
        if self._daily_capped('契灵'):
            self.log_info("契灵今日次数已达上限，任务结束（明天恢复后再跑）")
        if ok:
            self.Back_Home()
        return ok

    # ---------- 页面导航 ----------

    def Bondling_page(self):
        """主页 → 探索大地图 → 底栏「契灵之境」：
        ①底栏已展开时直接模板匹配点击 Exploration_Bondling（图标不随地图镜头移动）；
        ②未展开则点 » 展开底栏，再模板匹配；
        ③模板未命中时用紧框 EXPAND_BAR_BOX OCR 兜底（按命中框内字符比例偏移点击，防误点相邻入口）。"""
        self.into_explore()
        icon_box = self.box_of_screen(*self.BONDLING_ICON_BOX)
        if not self.wait_click_feature('Exploration_Bondling', threshold=0.8, box=icon_box,
                                       raise_if_not_found=False, time_out=1.5, after_sleep=1.5):
            # 底栏收起时优先模板匹配点 » 展开，未命中再兜底坐标，随后模板匹配契灵图标
            if not self.wait_click_feature('Exploration_Expand', threshold=0.8,
                                           box=self.box_of_screen(0.54, 0.91, 0.61, 0.99),
                                           raise_if_not_found=False, time_out=1.5, after_sleep=0.8):
                self.click_rect_random(self.EXPAND_ARROW_BOX, after_sleep=0.8)
            if not self.wait_click_feature('Exploration_Bondling', threshold=0.8, box=icon_box,
                                           raise_if_not_found=False, time_out=3, after_sleep=1.5):
                hits = self.wait_ocr(match=re.compile('契灵之境'),
                                     box=self.box_of_screen(*self.EXPAND_BAR_BOX),
                                     raise_if_not_found=False, time_out=3)
                if not hits:
                    self.snapshot("契灵-找不到入口（模板+底栏OCR都未命中）")
                    return False
                b = hits[0]
                name = getattr(b, 'name', '') or '契灵之境'
                idx = name.find('契灵之境')
                frac = (idx + 2.0) / max(len(name), 1) if idx >= 0 else 0.5
                cx = int(getattr(b, 'x', 0) + getattr(b, 'width', 0) * frac)
                cy = int(getattr(b, 'y', 0) + getattr(b, 'height', 0) * 0.5)
                if cx > 0 and cy > 0:
                    # 传 name：框架对带 name 的点击输出日志，便于排查；
                    # 走 click_relative 让拟人层加落点抖动（像素直点没有坐标偏移）
                    self.click_relative(cx / self.width, max(1, cy - 25) / self.height,
                                        after_sleep=1.5, name="契灵之境入口(OCR偏移)")
                else:
                    self.click_box(b, after_sleep=1.5)
        return self._bondling_ui_confirm()

    def _bondling_ui_confirm(self):
        """进契灵之境后的落点确认：「探查/挑战/地域」任一可读即算到位（主界面/探查/结契三种落点都接受，
        后续 _goto_area/_ensure_* 会把状态收敛到探查界面）。"""
        if self.wait_ocr(match=re.compile('探查|挑战|开战|地域'),
                         box=self.box_of_screen(0.0, 0.5, 1.0, 1.0),
                         raise_if_not_found=False, time_out=8):
            self.log_info("进入契灵之境")
            return True
        self.snapshot("契灵-进了但界面没认出")
        return False

    def _goto_area(self):
        """打开地域图，点击目标招牌旁的岛屿地面，确认回到探查页。"""
        area = self.CLASS_AREA.get(self.config["Bondling Class"], "平安京")
        for attempt in range(2):
            if attempt and self.wait_ocr(match=re.compile(area),
                                         box=self.box_of_screen(*self.AREA_BOXES[area]),
                                         raise_if_not_found=False, time_out=1):
                break  # 二次迭代先查招牌：首击可能已进地域页（103 态底栏被暗幕，「地域」必读不到）
            if not self.wait_ocr(match=re.compile('地域'),
                                 box=self.box_of_screen(*self.AREA_BTN_BOX),
                                 raise_if_not_found=False, time_out=4 if attempt == 0 else 2):
                self.snapshot("契灵-找不到地域按钮")
                return False
            # 点底部文字（y≈1035）会被吞，改点「地域」图标中心
            self.click_relative(0.065, 0.905, after_sleep=1.2)
            if self.wait_ocr(match=re.compile(area),
                             box=self.box_of_screen(*self.AREA_BOXES[area]),
                             raise_if_not_found=False, time_out=3):
                break
        else:
            self.snapshot(f"契灵-找不到地域{area}")
            return False
        # 点文字招牌本身无效，点招牌旁边的岛屿地面才能进入该地域
        self.click_rect_random(self.AREA_CLICK_RECTS[area], after_sleep=1.5)
        self.log_info(f"进入{area}地域（{self.config['Bondling Class']}）")
        return self._ensure_search_ui(recover=False)

    def _ensure_search_ui(self, recover=True):
        """探查页左下有「地域」入口。球槽满时右下的「探查」按钮会消失。"""
        if self.wait_ocr(match=re.compile('^地域$'),
                         box=self.box_of_screen(*self.AREA_BTN_BOX),
                         raise_if_not_found=False, time_out=4):
            return True
        if not recover:
            return False
        if self.Back_Home() and self.Bondling_page():
            if self._goto_area():
                return True
        self.snapshot("契灵-不在探查界面")
        return False

    def _ensure_catch_ui(self):
        """确认在结契界面（右下「挑战」按钮可读）。"""
        return bool(self.wait_ocr(match=re.compile('挑战|开战'),
                                  box=self.box_of_screen(*self.FIRE_BOX),
                                  raise_if_not_found=False, time_out=4))

    # ---------- 资源计数（读取失败返回 None，调用方按保守策略处理） ----------

    def _plate_left(self):
        mode = self.config["Bondling Mode"]
        box = self.PLATE_BOXES.get(mode)
        if box is None:
            return None
        hits = self.wait_ocr(match=re.compile(r'\d'), box=self.box_of_screen(*box),
                             raise_if_not_found=False, time_out=2)
        text = ''.join(b.name for b in (hits or []))
        return self._first_int(text)

    def _stone_count(self):
        hits = self.wait_ocr(match=re.compile(r'\d'), box=self.box_of_screen(*self.STONE_BOX),
                             raise_if_not_found=False, time_out=2)
        text = ''.join(b.name for b in (hits or []))
        return self._first_int(text)

    # ---------- 探查（普通战斗攒球） ----------

    def _run_search(self, *, refill=False):
        """只刷探查时持续开战。结契补球时每打一场就重新检查目标槽位。"""
        self.log_info("契灵探查开始")
        retried = False
        empty = 0
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if not self._ensure_search_ui(recover=empty == 0):
                self.log_warning("未能返回契灵探查页，结束任务")
                return False
            button = self.wait_ocr(match=re.compile("探查"), box=self.box_of_screen(*self.SEARCH_BTN_BOX),
                                   time_out=4, raise_if_not_found=False)
            if not button:
                empty += 1
                if empty >= 3:
                    self.log_info("探查页没有可用的探查按钮，结束探查")
                    return True
                continue
            team = str(self.config.get("Explore Team Name") or "").strip()
            group = str(self.config.get("Explore Group Name") or "").strip()
            if (self.config.get("Explore Preset Enable") and team
                    and self._explore_team_ready != (group, team)):
                if self.switch_team_by_page_panel(
                        team, group,
                        entry_box=self._EXPLORE_PRESET_ENTRY_BOX,
                        entry_point=self._EXPLORE_PRESET_ENTRY_POINT,
                        group_box=self._EXPLORE_PRESET_GROUP_BOX,
                        name_box=self._EXPLORE_PRESET_NAME_BOX,
                        go_box=self._EXPLORE_PRESET_GO_BOX):
                    self._explore_team_ready = (group, team)
                    self._bondling_team_ready = None
                    self.log_info(f"探索页「队伍预设」已换队「{team}」并出战")
                else:
                    self.log_warning(f"探索页「队伍预设」换队失败（找不到「{team}」或面板未响应），结束任务")
                    return False
            else:
                self.click_box(button[0], after_sleep=1)
            empty = 0
            # 上限 toast 探测：探查被拒时战斗不会开启，需立即识别避免死等 BattleTime
            if self._cap_hit('契灵', '探查阶段'):
                return True
            if self.trigger_count == 1:
                self.Lock_team(self.LOCK_BOX)   # 上锁直进最稳
                self.log_info("首战自动检测")
                self.change_auto()
            else:
                self.click_green()
            res = self.Find_finish(self.BattleTime)
            self.trigger_count += 1
            if res == 2:
                self.log_warning("探查战斗失败，重试一次")
                if not retried:
                    retried = True
                    continue
                self.snapshot("契灵-探查战败")
                return False
            retried = False
            if res == 3:
                self.log_warning("探查战斗超时，跳过本场")
            self.count += 1
            self._grind_rest("契灵探查")
            if refill:
                return True
        return True

    # ---------- 结契（捕捉） ----------

    def _run_catch_mode(self):
        """低/中/高盘子模式：探查首页点球槽进结契 → 自动配结契设置/术印联结/队伍预设 → 捕捉循环。
        注意：盘子余量与抓捕剩余(x/99)只在结契页显示（探查首页顶部同位置是探查券计数），
        因此在探查首页不读 _plate_left，进结契页后在 _run_catch 内检查；
        点不进球槽（台上没球）时按配置转探查补球或鸣契石召唤。
        探查零推进（次数/时限耗尽）时有出口不会空转；入口不拿「探查按钮」当门检（5 球满时它本就不在）。"""
        first = True
        while True:
            if self._time_up():
                self.log_info("时间将尽，结契收尾")
                return True
            if 0 < self.AttackNumber < self.count:
                self.log_info("已达挑战次数上限，结契收尾")
                return True
            if not self._ensure_search_ui(recover=first):
                self.log_warning("未能确认探查页，结束结契")
                return False
            first = False
            slot_res = self._click_ball_slot()
            if slot_res == 'empty':
                if self._summon_mode() in ("探查", "优先召唤再探查") and not self._daily_capped('契灵'):
                    self.log_info(f"目标契灵「{self.config['Bondling Class']}」当前无球，转探查补球")
                    before = self.count
                    if not self._run_search(refill=True):
                        return False
                    if self.count == before or self._daily_capped('契灵'):
                        self.log_info("探查已结束，停止结契")
                        return True
                    continue
                self.log_info(f"目标契灵「{self.config['Bondling Class']}」当前无球，结束结契")
                return True
            if slot_res != 'catch':
                self.snapshot("契灵-点不进球槽")
                return False
            # slot_res=='catch' 的唯一来源是 _click_ball_slot 双信号轮询刚在 FIRE_BOX 读到
            # 「挑战/开战」（102/44 实证同框文案），结契页已就地确认，不再重复等一次同信号
            # 一进结契页 fast-path：盘子为 0 且不可自动购买（未开开关或已无 + 号上限）→ 直接提前结束；
            # 开了购盘开关且可买 → 先买 1 个再配设置：结契设置选盘子要求余量 > 0，
            # 0 个会被「式盘不足」toast 拒选（见 _select_default_plate）
            plate = self._plate_left()
            if plate == 0 and not self._can_buy_plate():
                self.log_warning(f"{self.config['Bondling Mode']}盘子已用完且不可自动购买（未开启或已达上限），提前结束结契")
                return True
            if plate == 0 and not self._try_buy_plate():
                self.log_warning(f"{self.config['Bondling Mode']}盘子为 0 且自动购买失败，提前结束结契")
                return True
            # 结契设置配置失败（按钮/面板/选盘任一步）→ 失败收尾，不允许按旧配置硬打
            if not self._apply_catch_settings():
                return False
            self._apply_spell_link()
            group_name = str(self.config.get("Group Name") or "").strip()
            if team_name := self._preset_swap_team():
                # 结契页「队伍预设」出战会同时替换御魂和队伍；应用失败按失败收尾，
                # 不允许按当前阵容硬打（未开开关/未填名=不换队直接打）
                team_key = (group_name, team_name)
                if self._bondling_team_ready != team_key:
                    if not self._switch_bondling_preset(team_name, group_name=group_name):
                        self.log_warning(f"结契页「队伍预设」换队失败（找不到「{team_name}」或面板未响应），结束结契")
                        return False
                    self._bondling_team_ready = team_key
                    self._explore_team_ready = None
            res = self._run_catch()
            if res != 'next':
                return res == 'done'
            if self._daily_capped('契灵'):
                return True
            first = True  # 捕获后回到探查页，允许重新导航一次。

    def _summon_mode(self):
        mode = self.config.get("Summon Mode", "探查")
        if mode in self.SUMMON_MODES:
            return mode
        self.log_warning(f"未知召唤模式 {mode!r}，目标槽位空时直接结束")
        return "直接结束"

    def _stone_purchase_week(self):
        today = date.fromisoformat(self._game_day())
        return (today - timedelta(days=today.weekday())).isoformat()

    def _stone_purchase_capped(self):
        state = self.load_day_state(self.day_state_path('bondling_stone_limit.json'), self._stone_purchase_week())
        return bool(state and state.get('capped') is True)

    def _mark_stone_purchase_capped(self, week=None):
        try:
            self.save_day_state(self.day_state_path('bondling_stone_limit.json'), {'capped': True},
                                week or self._stone_purchase_week())
        except OSError as exc:
            self.log_warning(f"鸣契石已达本周限购，未能保存限购记录：{exc}")

    def _is_toggle_on(self, track_rect):
        """检测结契设置滑槽开关是否开启（开启时左半滑槽为暖橙 RGB≈[223,150,56]）。"""
        frame = getattr(self, "frame", None)
        if frame is None:
            return None
        h, w = frame.shape[:2]
        x1, y1, x2, y2 = track_rect
        patch = frame[int(y1 * h):int(y2 * h), int(x1 * w):int(x2 * w)]
        if patch.size == 0:
            return None
        b, g, r = patch.mean(axis=(0, 1))
        return bool(r > 180 and g > 110 and (r - b) > 100)

    def _is_circle_checked(self, pos):
        """检测结契设置盘子右上角圆圈单选钮是否选中：
        选中态=蓝底白勾（B>R+40 且 B>90 的像素占比高），未选中=纯深棕圆（实测蓝像素为 0，
        144a 选中 vs 145 未选中同位对比）。取圆心 ±10px patch 判定，frame 缺失返回 None（未知）。"""
        frame = getattr(self, "frame", None)
        if frame is None:
            return None
        h, w = frame.shape[:2]
        cx, cy = int(pos[0] * w), int(pos[1] * h)
        patch = frame[cy - 10:cy + 10, cx - 10:cx + 10].astype(int)
        if patch.size == 0:
            return None
        b, r = patch[..., 0], patch[..., 2]
        return bool(((b > r + 40) & (b > 90)).mean() > 0.15)

    def _select_default_plate(self, mode):
        """选择默认结契式盘（点右上角圆圈），并复核真的选中了：
        - 已选中（圆圈蓝勾）直接返回 True，不重复点击；
        - 点击后若弹「XX式盘不足」toast（对应盘子数量为 0 时游戏拒选、原选中不变）
          或复核圆圈仍非蓝勾 → 返回 False。调用方必须按失败收尾，
          严禁带着旧盘子静默开打。"""
        pos = self.SETTINGS_PLATE_POS.get(mode)
        if pos is None:
            return True
        if self._is_circle_checked(pos):
            return True
        self.click_relative(*pos, after_sleep=0.6)
        if self.wait_ocr(match=re.compile('式盘不足'),
                         box=self.box_of_screen(*self.SETTINGS_PLATE_INSUFFICIENT_BOX),
                         raise_if_not_found=False, time_out=1):
            return False
        # toast 扫描会顺带刷新 self.frame，紧随其后的像素复核用的是当前帧
        return bool(self._is_circle_checked(pos))

    def _apply_catch_settings(self):
        """进入结契界面后自动配置游戏自带「结契设置」（每轮运行只配一次）：
        1) 结契极简模式按 Minimal Mode 开关对齐；
        2) 「自动结契」未开启时强制开启；
        3) 选择默认结契式盘（低=百物 / 中=千咒 / 高=万象）：点右上角圆圈并复核选中态，
           数量为 0 会被「式盘不足」toast 拒选（原选中不变）→ 失败收尾；
        4) 连续使用式盘至结契成功：百物/千咒按 Continuous Catch 选「是/否」，万象必定成功无此项跳过；
        5) 优先连接羁绊式神按 Priority Bond 选「是/否」；
        6) 点「确定」保存关闭。
        配置失败返回 False（调用方结束结契，不带着未配置/旧盘子的状态硬打）；成功或无需配置返回 True。"""
        if getattr(self, '_catch_settings_applied', False):
            return True
        mode = self.config.get("Bondling Mode", "低级盘子")
        if mode not in self.SETTINGS_PLATE_POS:
            return True
        if not self.wait_click_ocr(match=re.compile('结契设置'),
                                   box=self.box_of_screen(*self.SETTINGS_BTN_BOX),
                                   raise_if_not_found=False, time_out=3, after_sleep=0.8):
            self.log_warning("未找到「结契设置」按钮，配置中止")
            return False
        if not self.wait_ocr(match=re.compile('选择默认结契式盘|结契极简模式'),
                             box=self.box_of_screen(0.30, 0.15, 0.70, 0.42),
                             raise_if_not_found=False, time_out=3):
            self.log_warning("「结契设置」面板未打开，配置中止")
            return False
        # 1) 结契极简模式：按 Minimal Mode 开关对齐
        want_minimal = bool(self.config.get("Minimal Mode", True))
        cur_minimal = self._is_toggle_on(self.SETTINGS_MINIMAL_TRACK)
        if cur_minimal is not None and cur_minimal != want_minimal:
            self.click_relative(*self.SETTINGS_MINIMAL_POS, after_sleep=0.4)
        # 2) 自动结契：未开启则强制点开
        cur_auto = self._is_toggle_on(self.SETTINGS_AUTO_TRACK)
        if cur_auto is False:
            self.click_relative(*self.SETTINGS_AUTO_POS, after_sleep=0.4)
            self.log_info("检测到「自动结契」未开启，已自动开启")
        # 3) 选默认式盘（点右上角圆圈；不足弹 toast 拒选必须复核，失败留证收尾）
        if not self._select_default_plate(mode):
            self.snapshot(f"契灵-{mode}在结契设置中选不中（式盘不足或未响应）")
            return False
        # 4) 连续使用式盘：万象式盘(高级盘子)必定成功，无此单选，跳过不点
        want_cont = bool(self.config.get("Continuous Catch", False))
        if mode != "高级盘子":
            cont_pos = self.SETTINGS_CONT_YES if want_cont else self.SETTINGS_CONT_NO
            self.click_relative(cont_pos[0], cont_pos[1], after_sleep=0.4)
        # 5) 优先连接羁绊式神（三种盘子均有）
        want_bond = bool(self.config.get("Priority Bond", False))
        bond_pos = self.SETTINGS_BOND_YES if want_bond else self.SETTINGS_BOND_NO
        self.click_relative(bond_pos[0], bond_pos[1], after_sleep=0.4)
        # 6) 确定保存
        if not self.wait_click_ocr(match=re.compile('^确定$'),
                                   box=self.box_of_screen(*self.SETTINGS_OK_BOX),
                                   raise_if_not_found=False, time_out=3, after_sleep=0.8):
            self.log_warning("「结契设置」未找到确定按钮")
            return False
        self._catch_settings_applied = True
        cont_txt = "无须" if mode == "高级盘子" else ("是" if want_cont else "否")
        self.log_info(f"已自动配置结契设置：{mode} / 连续={cont_txt} / 优先羁绊={'是' if want_bond else '否'}")
        return True

    def _apply_spell_link(self):
        """首进结契界面按配置切换「术印联结」（每轮运行只切一次）：
        「不切换」直接跳过；选具体角色时打开面板 → 检查目标头像周边是否已有「已选/再次点击/取消选择」
        标记（已在就不点，防止重复点击取消选择）；不在才点目标 → 点顶部空白收起面板。"""
        if getattr(self, '_spell_link_applied', False):
            return True
        target = str(self.config.get("Spell Link") or "不切换").strip()
        pos = self.SPELL_LINK_POS.get(target)
        if not pos:
            self._spell_link_applied = True
            return True
        if not self.wait_click_ocr(match=re.compile('术印联结'),
                                   box=self.box_of_screen(*self.SPELL_LINK_BTN_BOX),
                                   raise_if_not_found=False, time_out=3, after_sleep=0.8):
            self.log_warning("未找到「术印联结」按钮，跳过切换")
            return False
        if not self.wait_ocr(match=re.compile('术印联结|选择一位阴阳师'),
                             box=self.box_of_screen(0.25, 0.10, 0.75, 0.35),
                             raise_if_not_found=False, time_out=3):
            self.log_warning("「术印联结」面板未打开，跳过切换")
            return False
        tx, ty = pos
        local_box = self.box_of_screen(max(0.0, tx - 0.08), max(0.0, ty - 0.14),
                                       min(1.0, tx + 0.08), min(1.0, ty + 0.14))
        if self.wait_ocr(match=re.compile('已选|再次点击|取消选择'),
                         box=local_box, raise_if_not_found=False, time_out=0.6):
            self.log_info(f"术印联结已是「{target}」，不重复点击（防取消）")
        else:
            self.click_relative(tx, ty, after_sleep=0.6)
            self.log_info(f"已切换术印联结：{target}")
        # 点右上角关闭叉收起面板（模板优先，避开左上角误点神乐）
        if not self.wait_click_feature('Bondling_SpellLink_Close', threshold=0.75,
                                       box=self.box_of_screen(0.88, 0.04, 0.96, 0.16),
                                       raise_if_not_found=False, time_out=1.5, after_sleep=0.6):
            self.click_rect_random((0.910, 0.085, 0.928, 0.105), after_sleep=0.6)
        self._spell_link_applied = True
        return True

    def _switch_bondling_preset(self, team_name, group_name=""):
        """在结契页底栏「队伍预设」面板按名称选队并点「出战」（同时替换御魂和队伍）。
        可选先按 group_name 切分组，再翻页查找 team_name；任一步失败返回 False 并收起面板，
        由调用方按失败收尾（不允许按当前阵容继续结契）。"""
        return self.switch_team_by_page_panel(
            team_name, group_name,
            entry_box=self.PRESET_BTN_BOX, entry_point=self.PRESET_BTN_POS,
            group_box=self._PRESET_GROUP_BOX, name_box=self._PRESET_NAME_BOX,
            go_box=self._PRESET_GO_BOX, confirm_box=self._PRESET_CONFIRM_BOX)

    def _stone_screen(self):
        # 购买和奖励弹窗叠在鸣契页上，底下的标题、按钮仍可能被 OCR 读到。
        for screen, text, rect in (
                ('reward', '获得奖励', self.REWARD_SCROLL_BOX),
                ('shop', '鸣契石', self.STONE_SHOP_TITLE),
                ('summon', '请选择鸣契的契灵数量', self.SUMMON_TITLE_BOX),
                ('catch', re.compile('^(挑战|开战)$'), self.FIRE_BOX),
                ('search', '地域', self.AREA_BTN_BOX)):
            if self.ocr(match=text, box=self.box_of_screen(*rect)):
                return screen
        return None

    def _wait_stone_screen(self, *screens):
        def probe():
            state = self._stone_screen()
            return state if state in screens else None
        return self.wait_until(probe, time_out=4, settle_time=0)

    def _stone_field(self, rect, pattern):
        hits = self.ocr(box=self.box_of_screen(*rect))
        if len(hits) == 1 and (match := re.fullmatch(pattern, hits[0].name.strip())):
            return int(match.group(1))
        return None

    def _close_stone_shop(self):
        self.click_rect_random((0.15, 0.20, 0.23, 0.28), after_sleep=0.4)
        return self._wait_stone_screen('summon') == 'summon'

    def _leave_empty_slot(self):
        self.click_rect_random(self.SUMMON_CLOSE_BOX, after_sleep=0.4)
        return 'empty' if self._wait_stone_screen('search') else 'error'

    def _click_one_summon(self):
        button = self.ocr(match=re.compile(r'^1\s*鸣契$'), box=self.box_of_screen(*self.SUMMON_BTN_BOX))
        if button:
            self.click_box(button[0], after_sleep=0.4)
        return bool(button)

    def _open_stone_shop(self):
        week = self._stone_purchase_week()
        plus = self.find_one('Bondling_Plate_Plus', box=self.box_of_screen(*self.SUMMON_STONE_PLUS_BOX),
                             threshold=0.85)
        if plus:
            self.click_box(plus, after_sleep=0.2)
        elif not self._click_one_summon():
            return 'error'

        def opened():
            if self.ocr(match='鸣契石', box=self.box_of_screen(*self.STONE_SHOP_TITLE)):
                return 'shop'
            if self.ocr(match=self.STONE_LIMIT_RE, box=self.box_of_screen(*self.STONE_SHOP_NOTICE)):
                return 'capped'
            return None

        state = self.wait_until(opened, time_out=3, settle_time=0)
        if state == 'shop':
            return self._buy_one_summon_stone()
        if state == 'capped':
            self._mark_stone_purchase_capped(week)
        if self._stone_screen() == 'summon' and self._stone_field(self.SUMMON_STOCK_BOX, r'(\d+)/30') == 0:
            self.log_info("鸣契石购买入口未开放，当前库存为 0")
            return 'empty'
        return 'error'

    def _buy_one_summon_stone(self):
        """从空槽的缺石购买页购买一颗，回到鸣契页后核对库存。"""
        stock = self._stone_field(self.SUMMON_STOCK_BOX, r'(\d+)\s*/\s*30')
        if stock is None or stock > 30:
            self.log_warning("购买页未能核实鸣契石库存，结束结契")
            return 'error'
        if stock:
            if self._close_stone_shop():
                current = self._stone_field(self.SUMMON_STOCK_BOX, r'(\d+)\s*/\s*30')
                if current is not None and 0 < current <= 30:
                    return 'ready'
            return 'error'
        remaining = self._stone_field(self.STONE_SHOP_LEFT, self.STONE_REMAINING)
        week = self._stone_purchase_week()
        notice_box = self.box_of_screen(*self.STONE_SHOP_NOTICE)
        capped = bool(self.ocr(match=self.STONE_LIMIT_RE, box=notice_box))
        if not capped and remaining == 0:
            # 周记录会影响此后数日。跨一帧同时复核购买页和零余量，避免单帧误读。
            capped = self.wait_until(
                lambda: self._stone_screen() == 'shop' and self._stone_field(self.STONE_SHOP_LEFT, self.STONE_REMAINING) == 0,
                time_out=2, settle_time=0)
            if not capped:
                self.log_warning("未能复核鸣契石本周剩余数量，结束结契")
                return 'error'
        if capped:
            self._mark_stone_purchase_capped(week)
            self.log_info("本周鸣契石购买名额已用完")
            return 'empty' if self._close_stone_shop() else 'error'
        quantity = self._stone_field(self.STONE_SHOP_QUANTITY, r'(\d+)')
        funds = self._stone_field(self.STONE_SHOP_FUNDS, r'(\d+)\s*/\s*4000')
        prices = self.ocr(match='30', box=self.box_of_screen(*self.STONE_SHOP_PRICE))
        if remaining is None or remaining > 10 or quantity != 1 or len(prices) != 1 or funds is None or funds > 4000:
            self.log_warning("未能核对鸣契石余量、购买数量、价格或契忆余额，结束结契")
            return 'error'
        if funds < 30:
            self.log_info(f"契忆剩余 {funds}，购买一颗鸣契石需要 30")
            return 'empty' if self._close_stone_shop() else 'error'

        self.click_box(prices[0], after_sleep=0.3)

        def purchase_state():
            if self.ocr(match='获得奖励', box=self.box_of_screen(*self.REWARD_SCROLL_BOX)):
                return 'reward'
            if self.ocr(match=self.STONE_LIMIT_RE, box=notice_box):
                return 'capped'
            if self.ocr(match='契忆不足', box=notice_box):
                return 'insufficient'
            return None

        result = self.wait_until(purchase_state, time_out=4, settle_time=0)
        if result in ('insufficient', 'capped'):
            if result == 'capped':
                self._mark_stone_purchase_capped(week)
                self.log_info("本周鸣契石购买名额已用完")
            else:
                self.log_info("购买鸣契石时游戏提示契忆不足")
            return 'empty' if self._close_stone_shop() else 'error'
        if result != 'reward' or not self.dismiss_reward_scroll():
            self.log_warning("未确认鸣契石购买结果，结束结契")
            return 'error'
        # 还有配额时奖励下方是购买页，买完最后一个名额则直接回鸣契页。
        screen = self._wait_stone_screen('shop', 'summon')
        if not screen or (screen == 'shop' and not self._close_stone_shop()):
            return 'error'
        if self._stone_field(self.SUMMON_STOCK_BOX, r'(\d+)\s*/\s*30') != 1:
            self.log_warning("购买后未核实鸣契石从 0 增至 1，结束结契")
            return 'error'
        if remaining == 1 and screen == 'summon':
            self._mark_stone_purchase_capped(week)
        return 'ready'

    def _click_ball_slot(self):
        """打开目标槽位。返回 catch、已回探查页的 empty 或未确认页面的 error。"""
        cls = self.config.get("Bondling Class", "镇墓兽")
        if cls not in self.CLASS_SLOT:
            self.log_warning(f"未识别契灵类型「{cls}」")
            return 'error'
        x, y = self.BALL_SLOTS[self.CLASS_SLOT[cls]]
        rect = (x - 0.03, y - 0.03, x + 0.03, y + 0.03)
        self.click_rect_random(rect, after_sleep=0.8)
        screen = self._wait_stone_screen('catch', 'summon')
        if screen != 'summon':
            return 'catch' if screen == 'catch' else 'error'
        if self._summon_mode() not in ('鸣契石召唤', '优先召唤再探查'):
            return self._leave_empty_slot()
        stones = self._stone_field(self.SUMMON_STOCK_BOX, r'(\d+)\s*/\s*30')
        if stones is None or stones > 30:
            self.log_warning("未能确认鸣契石库存，结束结契")
            return 'error'
        if stones == 0:
            if self.config.get('Buy Summon Stone') is not True or self._stone_purchase_capped():
                return self._leave_empty_slot()
            bought = self._open_stone_shop()
            if bought != 'ready':
                return self._leave_empty_slot() if bought == 'empty' else 'error'
        if not self._click_one_summon():
            self.log_warning("未找到消耗 1 颗鸣契石的召唤按钮")
            return 'error'
        screen = self._wait_stone_screen('catch', 'search')
        if screen == 'search':
            self.click_rect_random(rect, after_sleep=0.8)
            screen = self._wait_stone_screen('catch')
        if screen == 'catch':
            self.log_info(f"已召唤「{cls}」，进入结契页")
            return 'catch'
        return 'error'

    def _can_buy_plate(self):
        """判断当前盘子是否「开启了自动购买且顶部仍有 + 按钮可买」（已达购买上限时无 + 号）。"""
        mode = self.config.get("Bondling Mode", "低级盘子")
        cfg_key = self.BUY_PLATE_KEY.get(mode)
        plus_box = self.PLATE_PLUS_BOXES.get(mode)
        if not cfg_key or not plus_box or not self.config.get(cfg_key, False):
            return False
        return bool(self.find_feature('Bondling_Plate_Plus',
                                      box=self.box_of_screen(*plus_box), threshold=0.8))

    def _try_buy_plate(self):
        """当前模式对应的独立购盘开关开启时，点顶部 + 购买 1 个式盘：
        - 没弹出购买框 = 已达购买上限无 + 号 → 返回 False；
        - 点购买后出现「获得奖励」= 购买成功 → 点左上空白关奖励卷轴 + 关购买框 → 复核余量 → 返回 True；
        - 出现「契忆不足」或未见奖励 = 失败 → 点左上空白关购买框 → 返回 False。"""
        mode = self.config.get("Bondling Mode", "低级盘子")
        cfg_key = self.BUY_PLATE_KEY.get(mode)
        plus_pos = self.PLATE_PLUS_POS.get(mode)
        if not cfg_key or not plus_pos or not self.config.get(cfg_key, False):
            return False
        self.click_relative(plus_pos[0], plus_pos[1], after_sleep=0.8)
        if not self.wait_ocr(match=re.compile('百物式盘|千咒式盘|万象式盘|剩余'),
                             box=self.box_of_screen(0.40, 0.14, 0.60, 0.32),
                             raise_if_not_found=False, time_out=2):
            self.log_warning(f"{mode}没有购买弹窗（可能已达购买上限无 + 号）")
            return False
        # 默认数量为 1，直接点底部购买按钮
        self.click_rect_random((0.44, 0.76, 0.56, 0.84), after_sleep=0.8)
        if self.dismiss_reward_scroll(time_out=2.5) is not None:
            # 「获得奖励」卷轴已点左上空白关掉（基类单源）；再点一次关闭购买框回结契页
            self.click_rect_random((0.15, 0.18, 0.25, 0.28), after_sleep=0.6)
            after = self._plate_left()
            if after == 0:
                self.log_warning(f"购买{mode}后复核余量仍为 0，结束结契")
                return False
            self.log_info(f"已自动购买 1 个{mode}（当前余量：{after if after is not None else '未知'}）")
            return True
        # 契忆不足或购买失败：点左上空白主动关闭购买弹窗回结契页
        self.click_rect_random((0.15, 0.18, 0.25, 0.28), after_sleep=0.6)
        self.log_warning(f"购买{mode}失败（契忆不足或已达上限），已返回结契页")
        return False

    def _run_catch(self):
        """结契循环：失败→点「放弃结契」→同一只 boss 再挑战；成功→球被消耗，返回 'next' 回探查换下一球；
        盘子/抓捕剩余用完或次数/时限/上限到达返回 'done' 正常结束整个结契任务；异常返回 'error'。"""
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            # 页面判别单帧合一：结契「挑战/开战」与探查「探查」是右下同一按钮区的两种文案
            # （SEARCH_BTN_BOX (0.86,0.76,0.99,0.96) 完整落在 FIRE_BOX (0.85,0.74,1.0,0.97) 内，
            # 102/44 实证两页文案零交叉，_click_ball_slot 双信号同构先例），一次合并 OCR 同帧区分。
            # 捕获成功后游戏回探查首页，旧结构先烧满 _ensure_catch_ui 的 4s 超时才落到
            # _ensure_search_ui——每球固定多等 ~3.5s（5-20 球/任务），现 ~0.3s 内落分支；
            # 同帧既读到「挑战/开战」又读到「探查」时按结契页处理（与旧 ensure 只认「挑战|开战」一致）
            in_catch = None  # True=结契页 / False=探查页 / None=两页皆未确认（走原恢复链）
            deadline = time.time() + 4
            while time.time() < deadline:
                frame = self.executor.next_frame()
                if frame is None:
                    break
                hits = self.ocr(match=re.compile('挑战|开战|探查'),
                                box=self.box_of_screen(*self.FIRE_BOX), frame=frame)
                if hits:
                    texts = ''.join(b.name for b in hits)
                    # 「挑战/开战」优先：同帧混杂时按结契页处理（与旧 ensure 只认「挑战|开战」一致）
                    in_catch = '挑战' in texts or '开战' in texts
                    break
                self.sleep(0.3)
            if not in_catch:
                # 探查页在=正常换球收口；两页皆未确认（页面过渡/抓帧异常）沿用原恢复链
                #（原 ensure 失败分支：_ensure_search_ui 成功→'next'，失败→留证报错）
                if in_catch is False or self._ensure_search_ui():
                    self.log_info("已回到探查界面，本轮结契结束")
                    return 'next'
                self.snapshot("契灵-结契界面丢失")
                return 'error'
            plate = self._plate_left()
            if plate == 0 and (not self._can_buy_plate() or not self._try_buy_plate()):
                self.log_warning("盘子用完，结契结束")
                return 'done'
            if not self.wait_click_ocr(match=re.compile('挑战|开战'),
                                       box=self.box_of_screen(*self.FIRE_BOX),
                                       raise_if_not_found=False, time_out=4, after_sleep=1):
                self.snapshot("契灵-找不到挑战按钮")
                return 'error'
            # 式盘较少(<10)时点挑战会弹「所需式盘较少，是否继续挑战?」→ OCR 勾今日不再提示 + 点继续挑战；
            # 勾选后当日不再弹（游戏持久语义），两步点击全中才设门闸跳过后续轮次的 0.8s 探针，
            # 未全中不设门闸，下轮继续探测兜底
            if not getattr(self, '_plate_few_popup_handled', False):
                if self.wait_ocr(match=re.compile('继续挑战'),
                                 box=self.box_of_screen(0.50, 0.55, 0.68, 0.67),
                                 raise_if_not_found=False, time_out=0.8):
                    ok_check = self.wait_click_ocr(match=re.compile('今日不再提示'),
                                                   box=self.box_of_screen(0.40, 0.46, 0.62, 0.55),
                                                   raise_if_not_found=False, time_out=1, after_sleep=0.3)
                    ok_go = self.wait_click_ocr(match=re.compile('继续挑战'),
                                                box=self.box_of_screen(0.50, 0.55, 0.68, 0.67),
                                                raise_if_not_found=False, time_out=2, after_sleep=1)
                    if ok_check and ok_go:
                        self._plate_few_popup_handled = True
                    self.log_info("检测到式盘较少提示弹窗，已勾选今日不再提示并继续挑战")
            if self._cap_hit('契灵', '结契阶段'):
                return 'done'
            if self.trigger_count == 1:
                self.Lock_team(self.LOCK_BOX)   # 上锁直进
                self.log_info("首战自动检测")
                self.change_auto()
            else:
                self.click_green()
            self._plate_exhausted = False
            win = self._catch_battle_wait()
            if win is None:
                return 'error'
            played = self.count
            self.trigger_count += 1
            self.count += 1
            if getattr(self, '_plate_exhausted', False):
                self.log_warning("战斗内检测到式盘不足已退出，结束结契")
                return 'done'
            if win:
                self.log_info(f"捕获成功（第 {played} 场）")
            else:
                self.log_warning(f"捕获失败（第 {played} 场）——拿挑战奖励后重刷同一只")
            self._grind_rest("契灵结契")
        return 'done'

    def _exit_no_plate(self, exhausted=True):
        """退出结契并关闭失败页。点到退出确认后才记录式盘耗尽。"""
        if not self._exit_via_topleft_confirm(confirm_box=(0.50, 0.54, 0.66, 0.66)):
            self.log_warning("未找到退出结契的确认按钮，任务停止")
            self.snapshot("契灵-未确认退出结契")
            return False
        self._plate_exhausted = exhausted
        # 确认后弹出失败结算页，点空白退出回到结契页
        for _ in range(3):
            if not (self.find_one('Battle_Failure', threshold=0.85, box=self.B('Battle_Failure'))
                    or self.wait_ocr(match=re.compile('失败|点击屏幕继续|再次挑战'),
                                     box=self.box_of_screen(0.25, 0.15, 0.80, 0.98),
                                     raise_if_not_found=False, time_out=1.5)):
                break
            self.click_rect_random((0.10, 0.15, 0.22, 0.28), after_sleep=0.6)
        return True

    def _catch_battle_wait(self):
        """等待结契结果。捕获成功返回 True，失败或已退出返回 False，无法确认退出返回 None。"""
        result_box = self.box_of_screen(*self.CAP_RESULT_BOX)
        win = False
        cap_again = bool(self.config.get("Continuous Catch", False))
        again_left = 10
        plate_box = self.box_of_screen(*self.MANUAL_PLATE_BOX)
        plate_since = None
        plate_misses = None  # 首次出现前不计漏检。出现后连续消失两帧，本场停止查选盘。

        def check():
            nonlocal win, again_left, plate_since, plate_misses
            # 单帧探测：内层等待会把外层 wait_until 的 0.2s 节流击穿到 ~83% 满速占空比
            hits = self.ocr(match=self.CAP_RESULT_RE, box=result_box)
            text = ''.join(b.name for b in (hits or []))
            if any(k in text for k in ('结契成功', '捕获成功', '升至10级解锁', '升至20级解锁', '联结成功')):
                win = True
                self.click_rect_random((0.05, 0.15, 0.15, 0.28))   # 点左上空白关展示页
                return True
            if '再次结契' in text and cap_again and again_left > 0:
                plate_since = None
                plate_misses = None
                again_left -= 1
                self.click_rect_random((0.53, 0.83, 0.70, 0.91))   # 「再次结契」按钮
                self.log_info(f"再次结契（剩余 {again_left} 次）")
                return False
            if '放弃' in text:
                win = False
                self.click_rect_random((0.30, 0.83, 0.48, 0.91))   # 「放弃结契」按钮
                return True
            if '式盘不足' in text:
                win = False if self._exit_no_plate() else None
                return True
            if self.find_one('Battle_Success', threshold=0.9, box=self.B('Battle_Success')):
                win = True  # 通用胜利兜底同样置 win，避免把胜利当失败并跳过成功横幅清理
                self.click_rect_random((0.1, 0.1, 0.9, 0.47))
                return True
            if self.find_one('Battle_Failure', threshold=0.9, box=self.B('Battle_Failure')):
                self.click_rect_random((0.1, 0.1, 0.9, 0.47))
                win = False
                return True
            if self.dismiss_reward_scroll(tap_rect=(0.2, 0.2, 0.3, 0.3)) is not None:
                return True     # 禁点屏幕中心（会弹物品详情），点左上空白
            if '失败' in text:
                plate_since = None  # 失败标题先于按钮出现，等下一帧的「再次结契」或「放弃」。
                return False
            if plate_misses != 2:
                if self.find_one('Bondling_ManualPlate', threshold=0.82, box=plate_box):
                    plate_misses = 0
                    now = time.monotonic()
                    if plate_since is None:
                        plate_since = now
                    elif now - plate_since >= 4:
                        self.log_warning("手动选盘画面已持续 4 秒，退出本场结契")
                        win = False if self._exit_no_plate() else None
                        return True
                elif plate_misses is not None:
                    plate_since = None
                    plate_misses += 1
            return False

        if self.wait_until(check, time_out=self.BattleTime, settle_time=0,
                           raise_if_not_found=False, post_action=lambda: self.sleep(0.2)):
            if win is None:
                return None
            self._bump('win' if win else 'lose')
            # 成功与失败收尾拆分，避免无效空等：
            # - 成功：展示页已点 → 等「结契成功」横幅主动点掉 → 等奖励碗「点击屏幕继续」点掉
            # - 失败：「放弃结契」已点 → 直接等奖励碗「点击屏幕继续」点掉（不再扫横幅）
            if win:
                if self.wait_ocr(match=re.compile('结契成功|捕获成功'), box=result_box,
                                 raise_if_not_found=False, time_out=3):
                    self.click_rect_random((0.72, 0.82, 0.88, 0.92), after_sleep=0.4)
            # 奖励碗逐屏收尾走基类共享实现（首轮 2.5s 耐性探测，收不到即超时兜底）
            self._dismiss_continue_screens(max_rounds=3, probe_time_out=2.5, what="奖励碗")
            return win
        self.log_warning("结契战斗结束超时（可能无盘子卡在选盘界面，尝试左上角退出）")
        self._bump('timeout_fight')
        return False if self._exit_no_plate(exhausted=False) else None
