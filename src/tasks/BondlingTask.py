import re
import time
from datetime import date, timedelta

from ok import TaskDisabledException

from src.task_settings import order_settings, show_when
from src.tasks.BaseBattleTask import BaseBattleTask
from src.tasks.bondling_stop import _return_action
from src.tasks.stop_navigation import queue_return_home

class BondlingTask(BaseBattleTask):
    """契灵探查、式盘选择与结契挑战。"""

    README = """## 选择模式
「只刷探查」在目标地域战斗，积攒契灵球。选择低级、中级或高级盘子会进入结契，分别使用百物、千咒或万象式盘。
## 队伍与消耗
- 探查和结契可以各用一套预设。队伍名留空时沿用当前阵容，指定的队伍无法应用时停止。
- 有目标契灵时先结契。目标槽位空时，「直接结束」收工，「探查」搜一场再检查目标槽位。「鸣契石召唤」每次召唤一只，无法召唤时结束。「优先召唤再探查」在无法召唤时转探查。
- 开启「允许购买鸣契石」后，缺石时每次用 30 契忆购买 1 个，每周最多 10 个。契忆不足可在下一场后再买，本周售罄则等下周。
- 式盘用完时，只有开启该档式盘的购买选项且游戏允许购买，才会购买一个。
- 百物和千咒式盘可以开启「连续使用式盘」。关闭时，捕捉失败会放弃本次结契并重新挑战。手动选盘画面持续 4 秒时退出。
- 手动停止后返回庭院。在战斗中停止会退出当前挑战。"""

    FLOW_CHART = [
        ("start", "从探索进入契灵之境，选择目标地域"),
        ("dec", "运行模式", [
            ("只刷探查", [
                ("step", "使用探查队伍开战", "换队后若仍在首页，点「探查」。败北也计入挑战次数，有剩余次数时可重试一次。"),
                ("end", "球槽已满、体力不足、达到每日上限或用完设定次数、时间时结束"),
            ]),
            ("使用式盘", [
                ("step", "打开目标契灵的球槽", "空槽时按召唤模式结束、鸣契或探查。允许购石时每次购买 1 个。"),
                ("step", "确认式盘余量和结契设置", "缺盘时按购买开关处理。指定的式盘选不中时停止。"),
                ("step", "应用术印和结契队伍设置，开始挑战"),
                ("dec", "捕捉结果", [
                    ("成功", [("step", "领取奖励。仍在目标详情时继续挑战，回到探查页时重新检查槽位。")]),
                    ("失败", [("step", "按设置继续用盘或放弃本次结契，重新挑战")]),
                ]),
                ("end", "达到次数、时限或每日上限，或式盘用尽时结束"),
            ]),
        ]),
    ]

    COUNT_DRIVEN = True
    SUMMON_MODES = ("鸣契石召唤", "直接结束", "探查", "优先召唤再探查")
    REFILL_MODES = ("探查", "优先召唤再探查")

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
    # 竖排名条实测（44b「月魔兔」）：名条 x0.245-0.318，三字 y0.305-0.535（旧底 0.475 切「兔」上半）；
    # 「首领技」徽记 0.55 起，框到 0.545 为止
    TARGET_NAME_BOX = (0.248, 0.275, 0.325, 0.545)  # 鸣契/结契页契灵左侧的竖排名称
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
    # 页面标题暗条+字实测（102/44b 连通域）：暗条 x0.109-0.268/y0.018-0.082，「契灵之境」
    # 字 x0.121-0.245/y0.030-0.074——旧框 (0.04,0.002,0.26,0.074) 左半罩在返回珠上、右缘切「境」
    PAGE_TITLE_BOX = (0.10, 0.015, 0.27, 0.09)
    PANEL_TITLE_BOX = (0.335, 0.072, 0.67, 0.40)
    PANEL_ACTION_BOX = (0.50, 0.55, 0.76, 0.73)  # 预设出战、式盘较少提示和确认弹窗
    AREA_LINK_BOXES = ((0.02, 0.34, 0.15, 0.48), (0.85, 0.34, 0.98, 0.48))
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
    PLATE_ITEM_NAMES = {"低级盘子": "百物式盘", "中级盘子": "千咒式盘", "高级盘子": "万象式盘"}
    PLATE_SHOP_PRICE = (0.48, 0.76, 0.56, 0.85)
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
    # 分组列 x 0.333-0.418（文字 0.346-0.402 / 0.229-0.679）；卡片列 x 0.430-0.727
    # （队名文字 0.451-0.522）；出战 (0.536-0.622, 0.676-0.722)；
    # 确认弹窗沿用全游戏同版式取消/确定（05/09/40/43 实证）
    _PRESET_GO_BOX = (0.52, 0.65, 0.64, 0.73)
    _PRESET_NAME_BOX = (0.430, 0.206, 0.727, 0.644)
    _PRESET_GROUP_BOX = (0.333, 0.213, 0.418, 0.724)
    _PRESET_CONFIRM_BOX = (0.38, 0.55, 0.72, 0.70)
    # 卡列右缘滑槽：暗红轨道 cx 0.7435（用户裁片定 x），螺母（滑块）中心 0.263、
    # 槽到 0.652，行程下锚=槽尾-半螺母 0.627
    _PRESET_SCROLLBAR = (0.738, 0.749, 0.263, 0.63)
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
    # 结契失败（放弃/再次结契）与结契成功展示页（联结成功/升至 N 级解锁）合并框。
    # 145 帧实测提示横幅字 y0.282 起（旧顶 0.30 切掉横幅上半），顶部提到弹窗上缘 0.245
    CAP_RESULT_BOX = (0.20, 0.245, 0.96, 0.94)
    CAP_ABANDON_BOX = (0.27, 0.77, 0.51, 0.95)
    CAP_ABANDON_RE = re.compile(r'^(?:放弃结契|放弃)$')

    # 结契结算合并正则（覆盖：成功展示页/失败放弃/式盘不足）
    CAP_RESULT_RE = re.compile(r'结契成功|捕获成功|升至\s*(?:10|20)\s*级解锁|联结成功|结契失败|捕获失败|'
                               r'再次结契|放弃|获得奖励|式盘不足|连续结契|\d+\s*[/／]\s*\d+\s*次|'
                               r'选择默认结契式盘|连续使用式盘|优先连接羁绊式神')
    CAP_WIN_TITLE = re.compile(r'^[·・—\s]*(?:结契成功|捕获成功|联结成功)[·・—\s]*$')
    CAP_PROGRESS = re.compile(r'连续结契中\s*[:：]?\s*(\d+)\s*[/／]\s*(\d+)\s*次')
    CAP_OVERLAY_RE = re.compile(r'^(?:结契成功|捕获成功|联结成功)$|结契失败|捕获失败|放弃结契|再次结契|'
                                r'升至\s*(?:10|20)\s*级解锁|选择默认结契式盘|优先连接羁绊式神')
    SPELL_PANEL_BOX = (0.17, 0.045, 0.84, 0.35)
    SPELL_PANEL_RE = re.compile('(?:术|不)印联结|选择一位阴阳师|结契获得其术印概率')
    SPELL_CLOSE_BOX = (0.88, 0.04, 0.96, 0.16)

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
            "Preset Enable": "在结契详情页应用指定的队伍和御魂。队伍名留空时使用当前阵容。",
            "Group Name": "结契页队伍预设分组名（留空则不切换分组，直接在当前分组里找队伍）",
            "Team Name": "结契页队伍预设名字（开启预设换队后按此名字在「队伍预设」面板选队并出战；留空跳过换队，按当前阵容战斗）",
            "Explore Preset Enable": "在探查前应用指定的队伍和御魂。队伍名留空时使用当前阵容。",
            "Explore Group Name": "探索分组名（探查阶段契灵之境「队伍预设」面板的分组，留空则不切换分组）",
            "Explore Team Name": "探查使用的游戏内队伍预设名称。指定的队伍无法应用时结束任务。",
            "Spell Link": "术印联结目标（35% 概率 UP）：不切换=保持游戏当前选择；"
                          "选具体角色时首进结契页自动切换，已选则不重复点击以防取消",
            "Summary Notify": "任务结束时推送运行小结通知（战绩/用时/休息等）",
        })
        self.config_type.update({
            "Bondling Mode": {
                "type": "drop_down",
                "options": ["只刷探查", "低级盘子", "中级盘子", "高级盘子"],
                # 换队开关仅盘子捕捉模式可用，留在子项里跟随模式显隐；
                # 放在子项末尾，让「队伍名/分组名」子行紧跟其后成组
                "sub_configs": {
                    mode: ["Summon Mode", "Minimal Mode", "Priority Bond", "Spell Link", buy]
                          + (["Continuous Catch"] if mode != "高级盘子" else [])
                          + ["Preset Enable"]
                    for mode, buy in self.BUY_PLATE_KEY.items()
                },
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
            "Preset Enable": {"sub_configs": {True: ["Team Name", "Group Name"]}},
            "Explore Preset Enable": {"sub_configs": {True: ["Explore Team Name", "Explore Group Name"]}},
        })

        def can_explore(config):
            mode = config.get("Bondling Mode")
            return mode == "只刷探查" or (mode in BondlingTask.PLATE_BOXES
                                      and config.get("Summon Mode") in BondlingTask.REFILL_MODES)

        def can_search_preset(config):
            catch = (config.get("Bondling Mode") in BondlingTask.PLATE_BOXES and config.get("Preset Enable")
                     and str(config.get("Team Name") or "").strip())
            explore = (can_explore(config) and config.get("Explore Preset Enable")
                       and str(config.get("Explore Team Name") or "").strip())
            return bool(catch or explore)

        show_when(self.config_type, "Explore Preset Enable", "Bondling Mode", "Summon Mode", condition=can_explore)
        for prefix in ("", "Explore "):
            team = prefix + "Team Name"
            show_when(self.config_type, prefix + "Group Name", team,
                      condition=lambda config, key=team: bool(str(config.get(key) or "").strip()))
        show_when(self.config_type, "翻页上限", "Bondling Mode", "Summon Mode", "Preset Enable", "Team Name",
                  "Explore Preset Enable", "Explore Team Name", condition=can_search_preset)
        # 显示顺序：打哪个契灵 → 战斗/拟人参数 → 模式细节块 → 两段换队 → 共享翻页上限 → 小结推送
        order_settings(self.default_config,
                       "Bondling Class",
                       "AttackNumber", "Time Limit", "BattleTime", "Green Enable",
                       "Humanize Enable", "Humanize Min", "Humanize Max", "Evidence Shots",
                       "Bondling Mode", "Summon Mode", "Buy Summon Stone",
                       "Minimal Mode", "Priority Bond", "Spell Link",
                       "Buy Low Plate", "Continuous Catch", "Buy Mid Plate", "Buy High Plate",
                       "Preset Enable", "Team Name", "Group Name",
                       "Explore Preset Enable", "Explore Team Name", "Explore Group Name",
                       "翻页上限",
                       "Summary Notify")

    # ---------- 编排 ----------

    def run(self):
        self._humanize_reset()
        t0 = time.time()
        owner = self.executor.current_task
        try:
            return self._run_impl()
        except TaskDisabledException:
            queue_return_home(self, owner, _return_action, '契灵')
            raise
        finally:
            self.log_summary(t0, "契灵小结", notify=bool(self.config.get("Summary Notify", True)))

    def _run_impl(self):
        mode = self.config.get("Bondling Mode")
        if mode not in self.config_type["Bondling Mode"]["options"]:
            self.log_warning(f"未知契灵模式 {mode!r}，请重新选择探查或式盘档位")
            return False
        if self.config.get("Bondling Class") not in self.config_type["Bondling Class"]["options"]:
            self.log_warning("无法识别目标契灵，请重新选择")
            return False
        if self._daily_capped('契灵'):
            self.log_info("契灵今日次数已达上限，任务结束")
            return True
        if not self.in_home_and_back():
            return False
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
        if mode == "只刷探查":
            ok = self._run_search()
        else:
            ok = self._run_catch_mode()
        if self._daily_capped('契灵'):
            self.log_info("契灵今日次数已达上限，任务结束（明天恢复后再跑）")
        return bool(ok and self.Back_Home())

    # ---------- 页面导航 ----------

    def Bondling_page(self):
        """主页 → 探索大地图 → 底栏「契灵之境」：
        ①底栏已展开时直接模板匹配点击 Exploration_Bondling（图标不随地图镜头移动）；
        ②未展开则点 » 展开底栏，再模板匹配；
        ③模板未命中时用紧框 EXPAND_BAR_BOX OCR 兜底（按命中框内字符比例偏移点击，防误点相邻入口）。"""
        if not self.into_explore():
            self.log_warning("未进入探索地图")
            return False
        icon_box = self.box_of_screen(*self.BONDLING_ICON_BOX)
        if not self.wait_click_feature('Exploration_Bondling', threshold=0.8, box=icon_box,
                                       raise_if_not_found=False, time_out=1.5, after_sleep=1.5):
            self.wait_click_feature('Exploration_Expand', threshold=0.8,
                                    box=self.box_of_screen(0.54, 0.91, 0.61, 0.99),
                                    raise_if_not_found=False, time_out=1.5, after_sleep=0.8)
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
                    self.click_relative(cx / self.width, cy / self.height - 0.023,
                                        after_sleep=1.5, name="契灵之境入口(OCR偏移)")
                else:
                    self.click_box(b, after_sleep=1.5)
        return self._bondling_ui_confirm()

    def _bondling_ui_confirm(self):
        """确认探查首页或契灵地域图已在前台。"""
        if self._wait_stone_screen('search', 'area'):
            self.log_info("进入契灵之境")
            return True
        self.snapshot("契灵-进了但界面没认出")
        return False

    def _goto_area(self):
        """选定地域后核对探查页的切换入口；入口不可读时打开目标槽位验名。"""
        target = self.config.get("Bondling Class")
        area = self.CLASS_AREA.get(target)
        if not area:
            return False
        for _ in range(2):
            screen = self._wait_stone_screen('search', 'area')
            if screen == 'search':
                self.click_relative(0.065, 0.905, after_sleep=1.2)
                screen = self._wait_stone_screen('area')
            if screen != 'area':
                return False
            if not self.wait_ocr(match=area, box=self.box_of_screen(*self.AREA_BOXES[area]),
                                 raise_if_not_found=False, time_out=3):
                return False
            self.click_rect_random(self.AREA_CLICK_RECTS[area], after_sleep=1.5)
            if not self._ensure_search_ui(recover=False):
                continue
            destinations = {hit.name for box in self.AREA_LINK_BOXES
                            for hit in self.ocr(match=re.compile('^(平安京|逢魔之原)$'), box=self.box_of_screen(*box))}
            if destinations:
                if len(destinations) == 1 and area not in destinations:
                    self.log_info(f"进入{area}地域（{target}）")
                    return True
                continue
            # 切换箭头未显示时，槽位预览的物种也可确认地域。预览不召唤、不购买、不挑战。
            self.click_relative(*self.BALL_SLOTS[self.CLASS_SLOT[target]], after_sleep=0.8)
            preview = self._wait_stone_screen('summon', 'catch')
            if not preview:
                return False
            matched = self._target_matches()
            if preview == 'summon':
                self.click_rect_random(self.SUMMON_CLOSE_BOX, after_sleep=0.5)
            else:
                self.click_relative(0.031, 0.048, after_sleep=0.5)
            if not self._ensure_search_ui(recover=False):
                return False
            if matched:
                self.log_info(f"已通过目标槽位确认{area}地域（{target}）")
                return True
        self.snapshot(f"契灵-未确认目标地域{area}")
        return False

    def _ensure_search_ui(self, recover=True):
        """探查页必须位于前台；球槽满时右下的「探查」按钮会消失。"""
        if self._wait_stone_screen('search'):
            return True
        if not recover:
            return False
        self.invalidate_lineup_lock()
        if self.Back_Home() and self.Bondling_page():
            if self._goto_area():
                return True
        self.snapshot("契灵-不在探查界面")
        return False

    def _ensure_catch_ui(self):
        """确认可挑战的结契详情页位于前台。"""
        return bool(self._wait_stone_screen('catch'))

    # ---------- 资源计数（读取失败返回 None，调用方按保守策略处理） ----------

    def _plate_left(self):
        box = self.PLATE_BOXES.get(self.config["Bondling Mode"])
        if box is None or self._stone_screen() != 'catch':
            return None
        values = self.ocr(match=re.compile(r'^\s*[0-9]{1,3}\s*/\s*200\s*$'), box=self.box_of_screen(*box))
        if len(values) == 1:
            count = int(values[0].name.split('/')[0])
            if count <= 200:
                return count
        return None

    def _stone_count(self):
        hits = self.wait_ocr(match=re.compile(r'\d'), box=self.box_of_screen(*self.STONE_BOX),
                             raise_if_not_found=False, time_out=2)
        text = ''.join(b.name for b in (hits or []))
        return self._first_int(text)

    # ---------- 探查（普通战斗攒球） ----------

    def _wait_battle_entry(self, after_preset=False, capture=False):
        """区分战斗、快速结算和准备页。应用探查预设后也可能仍在首页。"""
        def state():
            if self._stamina_recent():
                return 'stopped'
            return self.battle_entry_state()

        def other_page(clicked_ready):
            if capture and (self.find_one('Bondling_ManualPlate', threshold=0.82,
                                          box=self.box_of_screen(*self.MANUAL_PLATE_BOX)) or self.ocr(
                    match=[self.CAP_WIN_TITLE, re.compile(r'^(?:放弃结契|再次结契|升至(?:10|20)级解锁)$')],
                    box=self.box_of_screen(*self.CAP_RESULT_BOX))):
                return 'result'
            if after_preset and not clicked_ready and self._stone_screen() == 'search':
                return 'search'

        screen, _ = self.wait_battle_start(state, on_unknown=other_page if capture or after_preset else None)
        if screen:
            return 'result' if screen == 'settled' else screen
        self.log_warning("未能确认契灵挑战已开始，停止任务", screenshot=True)
        return 'error'

    def _battle_controls(self, screen):
        if screen == 'battle':
            self.apply_battle_controls(first_battle=self.trigger_count == 1)

    def _run_search(self, *, refill=False):
        """只刷探查时持续开战。结契补球时每打一场就重新检查目标槽位。"""
        self.log_info("契灵探查开始")
        retried = False
        empty = 0
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if self._stamina_recent():
                return self._stamina_quit("契灵探查")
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
            self.ensure_lineup_locked(self.LOCK_BOX, scope='探查')
            screen = 'search'
            if (self.config.get("Explore Preset Enable") and team
                    and self._explore_team_ready != (group, team)):
                if not self.switch_team_by_page_panel(
                        team, group,
                        entry_box=self._EXPLORE_PRESET_ENTRY_BOX,
                        entry_point=self._EXPLORE_PRESET_ENTRY_POINT,
                        group_box=self._EXPLORE_PRESET_GROUP_BOX,
                        name_box=self._EXPLORE_PRESET_NAME_BOX,
                        go_box=self._EXPLORE_PRESET_GO_BOX):
                    self.log_warning(f"无法应用探查队伍「{team}」，结束任务")
                    return False
                self._explore_team_ready = (group, team)
                self._bondling_team_ready = None
                if self._cap_hit('契灵', '探查阶段'):
                    return True
                screen = self._wait_battle_entry(after_preset=True)
            if screen == 'search':
                clicked = self.wait_click_ocr(match='探查', box=self.box_of_screen(*self.SEARCH_BTN_BOX),
                                              time_out=2, raise_if_not_found=False, after_sleep=0.4)
                if clicked and self._cap_hit('契灵', '探查阶段'):
                    return True
                # 预设出战的转场可能在两次识别间发生，按钮消失后按实际战斗画面接续。
                screen = self._wait_battle_entry()
            empty = 0
            if screen == 'stopped':
                return self._stamina_quit("契灵探查")
            if screen == 'error':
                return False
            self._battle_controls(screen)
            res = self.Find_finish(self.BattleTime)
            if res == 3:
                if self._stamina_recent():
                    return self._stamina_quit("契灵探查")
                self.log_warning("未确认探查结算，停止任务")
                return False
            self.trigger_count += 1
            self.count += 1
            if res == 2:
                self.log_warning("探查战败，已计入挑战次数")
                if not retried:
                    retried = True
                    continue
                self.snapshot("契灵-探查战败")
                return False
            retried = False
            self._grind_rest("契灵探查")
            if refill:
                return True
        return True

    # ---------- 结契（捕捉） ----------

    def _run_catch_mode(self):
        """选择目标球槽。空槽按配置结束、召唤或完成一场探查后再检查。"""
        first = True
        while True:
            if self._stamina_recent():
                return self._stamina_quit("契灵结契")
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
                if self._summon_mode() in self.REFILL_MODES and not self._daily_capped('契灵'):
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
            res = self._run_catch()
            if res != 'next':
                return res == 'done'
            if self._daily_capped('契灵'):
                return True
            first = True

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
            return False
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
        mode = self.config.get("Bondling Mode", "低级盘子")
        if mode not in self.SETTINGS_PLATE_POS:
            self.log_warning(f"无法选择式盘档位 {mode!r}")
            return False
        if getattr(self, '_catch_settings_applied', False):
            return True
        if not self._open_catch_panel('结契设置', self.SETTINGS_BTN_BOX, (0.075, 0.602),
                                      re.compile('选择默认结契式盘|结契极简模式'), (0.30, 0.15, 0.70, 0.42)):
            return False
        want_minimal = bool(self.config.get("Minimal Mode", True))
        for track, pos, wanted in ((self.SETTINGS_MINIMAL_TRACK, self.SETTINGS_MINIMAL_POS, want_minimal),
                                   (self.SETTINGS_AUTO_TRACK, self.SETTINGS_AUTO_POS, True)):
            current = self._is_toggle_on(track)
            if current is None:
                self.snapshot("契灵-结契开关状态不明")
                return False
            if current != wanted:
                self.click_relative(*pos, after_sleep=0.4)
        if not self._select_default_plate(mode):
            self.snapshot(f"契灵-{mode}在结契设置中选不中（式盘不足或未响应）")
            return False
        want_cont = bool(self.config.get("Continuous Catch", False))
        want_bond = bool(self.config.get("Priority Bond", False))
        circles = [self.SETTINGS_BOND_YES if want_bond else self.SETTINGS_BOND_NO]
        if mode != "高级盘子":
            circles.append(self.SETTINGS_CONT_YES if want_cont else self.SETTINGS_CONT_NO)
        for pos in circles:
            if not self._is_circle_checked(pos):
                self.click_relative(*pos, after_sleep=0.4)

        def settings_match():
            return (self._is_toggle_on(self.SETTINGS_MINIMAL_TRACK) == want_minimal
                    and self._is_toggle_on(self.SETTINGS_AUTO_TRACK)
                    and self._is_circle_checked(self.SETTINGS_PLATE_POS[mode])
                    and all(self._is_circle_checked(pos) for pos in circles))

        if not self.wait_until(settings_match, time_out=2, settle_time=0):
            self.snapshot("契灵-结契设置未生效")
            return False
        if not self.wait_click_ocr(match=re.compile('^确定$'),
                                   box=self.box_of_screen(*self.SETTINGS_OK_BOX),
                                   raise_if_not_found=False, time_out=3, after_sleep=0.8):
            self.log_warning("「结契设置」未找到确定按钮")
            return False
        if (not self._ensure_catch_ui()
                or self.ocr(match=re.compile('结契极简模式|选择默认结契式盘'),
                            box=self.box_of_screen(0.30, 0.15, 0.70, 0.42))):
            self.snapshot("契灵-结契设置未关闭")
            return False
        self._catch_settings_applied = True
        cont_txt = "无须" if mode == "高级盘子" else ("是" if want_cont else "否")
        self.log_info(f"已自动配置结契设置：{mode} / 连续={cont_txt} / 优先羁绊={'是' if want_bond else '否'}")
        return True

    def _open_catch_panel(self, name, entry_box, icon, title, title_box):
        """入口文字确认位置，点击其上方图标。仅在结契详情仍在前台时补点。"""
        def opened():
            return self.ocr(match=title, box=self.box_of_screen(*title_box))

        def click():
            frame = self.frame
            if (self._stone_screen(frame) == 'catch'
                    and not self.find_one('Bondling_SpellLink_Close', threshold=0.8,
                                          box=self.box_of_screen(*self.SPELL_CLOSE_BOX), frame=frame)
                    and self.ocr(match=name, box=self.box_of_screen(*entry_box), frame=frame)
                    and self.frame is frame):
                self.click_relative(*icon, after_sleep=0.4)

        if self.click_entry_confirm(click, opened, window=3):
            return True
        self.log_warning(f"未确认打开「{name}」面板")
        self.snapshot(f"契灵-{name}面板未确认")
        return False

    def _apply_spell_link(self):
        """首进结契界面按配置切换「术印联结」（每轮运行只切一次）：
        「不切换」直接跳过；选具体角色时打开面板 → 目标头像周边已有「已选/再次点击/取消选择」
        标记就不点（防取消选择）。游戏规则：点未选中的头像会选中并自动关闭面板回到结契页
        （点已选中的才保持面板打开），所以点完不能在原地找标记——面板已关=选中生效，重开面板
        复核目标真的被选中（防点中相邻头像）；面板没关=点的本就是已选头像，直接确认标记收起。"""
        if getattr(self, '_spell_link_applied', False):
            return True
        target = str(self.config.get("Spell Link") or "不切换").strip()
        pos = self.SPELL_LINK_POS.get(target)
        if target == '不切换':
            self._spell_link_applied = True
            return True
        if not pos:
            self.log_warning(f"未知术印联结目标「{target}」")
            return False
        panel = self.box_of_screen(*self.SPELL_PANEL_BOX)
        if not self._open_catch_panel('术印联结', self.SPELL_LINK_BTN_BOX, (0.928, 0.638),
                                      self.SPELL_PANEL_RE, self.SPELL_PANEL_BOX):
            return False
        tx, ty = pos
        local_box = self.box_of_screen(max(0.0, tx - 0.08), max(0.0, ty - 0.14),
                                       min(1.0, tx + 0.08), min(1.0, ty + 0.14))
        selected = re.compile('已选|再次点击|取消选择')
        already = self.wait_ocr(match=selected, box=local_box, raise_if_not_found=False, time_out=0.6)
        if not already:
            self.click_relative(tx, ty, after_sleep=0.6)
            if self.ocr(match=self.SPELL_PANEL_RE, box=panel):
                # 面板没关：点中的是已选头像（标记此前没渲染出来），不能再点（点了会取消选择）
                already = self.wait_ocr(match=selected, box=local_box, raise_if_not_found=False, time_out=1.5)
            else:
                # 面板已自动关闭=选中生效。重开面板复核目标真的被选中（防点中相邻头像）。
                if not self._open_catch_panel('术印联结', self.SPELL_LINK_BTN_BOX, (0.928, 0.638),
                                              self.SPELL_PANEL_RE, self.SPELL_PANEL_BOX):
                    self.snapshot("契灵-术印联结面板重开失败")
                    return False
                already = self.wait_ocr(match=selected, box=local_box, raise_if_not_found=False, time_out=1.5)
        if not already:
            self.snapshot(f"契灵-术印联结未选中{target}")
            return False
        # 点右上角关闭叉收起面板（模板优先，避开左上角误点神乐）
        if not self.wait_click_feature('Bondling_SpellLink_Close', threshold=0.75,
                                       box=self.box_of_screen(*self.SPELL_CLOSE_BOX),
                                       raise_if_not_found=False, time_out=1.5, after_sleep=0.6):
            self.click_rect_random((0.910, 0.085, 0.928, 0.105), after_sleep=0.6)
        if not self._ensure_catch_ui() or self.ocr(match=self.SPELL_PANEL_RE, box=panel):
            self.snapshot("契灵-术印联结未关闭")
            return False
        self.log_info(f"术印联结已选中「{target}」")
        self._spell_link_applied = True
        return True

    def _switch_bondling_preset(self, team_name, group_name=""):
        """在结契页底栏「队伍预设」面板按名称选队并点「出战」（同时替换御魂和队伍）。
        可选先按 group_name 切分组，再翻页查找 team_name；任一步失败返回 False（面板原样留着），
        由调用方按失败收尾（不允许按当前阵容继续结契）。"""
        return self.switch_team_by_page_panel(
            team_name, group_name,
            entry_box=self.PRESET_BTN_BOX, entry_point=self.PRESET_BTN_POS,
            group_box=self._PRESET_GROUP_BOX, name_box=self._PRESET_NAME_BOX,
            go_box=self._PRESET_GO_BOX, confirm_box=self._PRESET_CONFIRM_BOX,
            scrollbar=self._PRESET_SCROLLBAR)

    def _stone_screen(self, frame=None):
        """同帧读取前景标题，奖励、购买和设置层优先于下方页面。"""
        if frame is None:
            frame = self.frame
        if frame is None:
            return None
        panels = self.ocr(box=self.box_of_screen(*self.PANEL_TITLE_BOX), frame=frame)
        names = {hit.name.strip() for hit in panels}
        if '获得奖励' in names:
            return 'reward'
        titles = {hit.name.strip() for hit in panels
                  if self.STONE_SHOP_TITLE[1] <= (hit.y + hit.height / 2) / self.height <= self.STONE_SHOP_TITLE[3]}
        if '鸣契石' in titles:
            return 'shop'
        if titles.intersection(self.PLATE_ITEM_NAMES.values()):
            return 'plate_shop'
        if any(re.search(self.STONE_REMAINING, text) for text in names):
            return 'unknown_shop'
        if '请选择鸣契的契灵数量' in names:
            return 'summon'
        if names.intersection(('结契设置', '结契极简模式', '自动结契', '选择默认结契式盘')):
            return 'settings'
        if any(self.SPELL_PANEL_RE.search(text) for text in names):
            return 'spell_link'
        if '默认分组' in names:
            return 'preset'

        pages = self.ocr(box=self.box_of_screen(*self.PAGE_TITLE_BOX), frame=frame)
        titles = {hit.name.strip(' ！!') for hit in pages}
        if '地域' in titles and self.ocr(match='逢魔之原', box=self.box_of_screen(*self.AREA_BOXES['逢魔之原']), frame=frame):
            return 'area'
        if not titles.intersection(('契灵之境', '契灵结契')):
            return None
        actions = {hit.name.strip() for hit in self.ocr(box=self.box_of_screen(*self.PANEL_ACTION_BOX), frame=frame)}
        if '出战' in actions:
            return 'preset'
        if actions.intersection(('继续挑战', '确认', '确定')):
            return 'confirm'
        if '契灵结契' in titles and self.ocr(match=re.compile('^(挑战|开战)$'), box=self.box_of_screen(*self.FIRE_BOX), frame=frame):
            return 'catch'
        if '契灵之境' in titles and self.ocr(match=re.compile('^地域$'), box=self.box_of_screen(*self.AREA_BTN_BOX), frame=frame):
            return 'search'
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

    def _target_matches(self):
        hits = self.ocr(box=self.box_of_screen(*self.TARGET_NAME_BOX))
        name = ''.join(''.join(hit.name.split()) for hit in hits)
        # 名条下缘随名字长度浮动、鸣契页名条下端还有放大镜图标：框放大后 OCR 常混入
        # 一两个杂字。类名互不为子串，按「读到串包含完整类名」判同，不再要求全等
        target = self.config.get('Bondling Class')
        return bool(name) and bool(target) and target in name

    def _click_one_summon(self):
        if self._stone_screen() != 'summon' or not self._target_matches():
            return False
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

        if self._stone_screen() != 'shop' or not self._target_matches():
            self.log_warning("鸣契石购买页无法核对目标契灵，结束结契")
            return 'error'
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
        if screen and not self._target_matches():
            self.log_warning(f"未能核对契灵「{cls}」的名牌，结束结契")
            return 'error'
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
            # 探查地图会先于召唤动画结束出现。固定等满 3 秒，再用新帧确认页面。
            self.executor.sleep(3)
            screen = self._wait_stone_screen('catch', 'search')
            if screen == 'search':
                self.click_rect_random(rect, after_sleep=0.8)
                screen = self._wait_stone_screen('catch')
        if screen == 'catch' and self._target_matches():
            self.log_info(f"已召唤「{cls}」，进入结契页")
            return 'catch'
        return 'error'

    def _try_buy_plate(self):
        """所选式盘为 0 时再确认库存并购买一个。返回 bought、exhausted 或 error。"""
        mode = self.config.get("Bondling Mode")
        cfg_key = self.BUY_PLATE_KEY.get(mode)
        if not cfg_key:
            return 'error'
        if self.config.get(cfg_key) is not True:
            return 'exhausted'
        if not self.wait_until(lambda: self._plate_left() == 0 and self._target_matches(), time_out=2, settle_time=0):
            self.log_warning("未确认目标契灵的所选式盘余量为零，结束结契")
            return 'error'
        plus = self.find_one('Bondling_Plate_Plus', box=self.box_of_screen(*self.PLATE_PLUS_BOXES[mode]), threshold=0.8)
        if not plus:
            self.log_info(f"{mode}余量为 0，当前没有购买入口")
            return 'exhausted'
        self.click_box(plus, after_sleep=0.4)
        item = self.PLATE_ITEM_NAMES[mode]
        if (not self._wait_stone_screen('plate_shop')
                or not self.ocr(match=item, box=self.box_of_screen(*self.STONE_SHOP_TITLE))):
            self.log_warning(f"未确认「{item}」购买页，结束结契")
            return 'error'
        remaining = self._stone_field(self.STONE_SHOP_LEFT, self.STONE_REMAINING)
        def close_shop():
            self.click_rect_random(self.REWARD_SCROLL_TAP_RECT, after_sleep=0.4)
            return self._wait_stone_screen('catch') and self._target_matches()

        if remaining == 0:
            self.log_info(f"「{item}」购买名额已用完")
            return 'exhausted' if close_shop() else 'error'
        quantity = self._stone_field(self.STONE_SHOP_QUANTITY, r'([0-9]+)')
        prices = self.ocr(match=re.compile(r'^[1-9][0-9]*$'), box=self.box_of_screen(*self.PLATE_SHOP_PRICE))
        if remaining is None or quantity != 1 or len(prices) != 1:
            self.log_warning(f"未确认「{item}」可购买一个及其价格，结束结契")
            return 'error'
        self.click_box(prices[0], after_sleep=0.3)

        def result():
            if self._stone_screen() == 'reward':
                return 'reward'
            if self.ocr(match='契忆不足', box=self.box_of_screen(*self.STONE_SHOP_NOTICE)):
                return 'exhausted'
            return None

        state = self.wait_until(result, time_out=4, settle_time=0)
        if state == 'exhausted':
            return 'exhausted' if close_shop() else 'error'
        if state != 'reward' or self.dismiss_reward_scroll() is not True:
            self.log_warning(f"未确认「{item}」购买并关闭奖励页，结束结契")
            return 'error'
        screen = self._wait_stone_screen('plate_shop', 'catch')
        if screen == 'plate_shop':
            screen = 'catch' if close_shop() else None
        if screen != 'catch' or not self._target_matches() or self._plate_left() != 1:
            self.log_warning(f"购买后未核实「{item}」库存从 0 增至 1，结束结契")
            return 'error'
        self.log_info(f"已购买 1 个「{item}」")
        return 'bought'

    def _prepare_catch(self):
        if not self._apply_catch_settings() or not self._apply_spell_link():
            return False
        group = str(self.config.get("Group Name") or "").strip()
        team = self._preset_swap_team()
        if team and self._bondling_team_ready != (group, team):
            if not self._switch_bondling_preset(team, group_name=group):
                self.log_warning(f"无法应用结契队伍「{team}」，结束任务")
                return False
            self._bondling_team_ready = (group, team)
            self._explore_team_ready = None
        return True

    def _confirm_low_plates(self):
        box = self.box_of_screen(0.50, 0.55, 0.68, 0.67)
        if self._plate_few_popup_handled or not self.wait_ocr(
                match='继续挑战', box=box, raise_if_not_found=False, time_out=0.8):
            return True
        checked = self.wait_click_ocr(match='今日不再提示', box=self.box_of_screen(0.40, 0.46, 0.62, 0.55),
                                      raise_if_not_found=False, time_out=1, after_sleep=0.3)
        if not self.wait_click_ocr(match='继续挑战', box=box, raise_if_not_found=False,
                                   time_out=2, after_sleep=0.4):
            self.log_warning("少盘提示未能确认继续挑战，结束任务")
            return False
        self._plate_few_popup_handled = bool(checked)
        return True

    def _run_catch(self):
        """结契后按前台落点继续。回到首页时交给上层重新选择目标槽位。"""
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if self._stamina_recent():
                self._stamina_quit("契灵结契")
                return 'done'
            screen = self._wait_stone_screen('catch', 'search')
            if screen == 'search':
                self.invalidate_lineup_lock()
                return 'next'
            if screen != 'catch' or not self._target_matches():
                self.log_warning("未确认目标契灵详情，结束结契", screenshot=True)
                return 'error'
            plate = self._plate_left()
            if plate is None:
                self.log_warning("未读到目标式盘库存，结束结契", screenshot=True)
                return 'error'
            if plate == 0:
                purchase = self._try_buy_plate()
                if purchase != 'bought':
                    return 'done' if purchase == 'exhausted' else 'error'
            if not self._prepare_catch():
                return 'error'
            if not self._ensure_catch_ui() or not self._target_matches():
                self.log_warning("挑战前未确认目标契灵详情", screenshot=True)
                return 'error'
            self.ensure_lineup_locked(self.LOCK_BOX, scope='结契')
            if not self.wait_click_ocr(match=re.compile('^(挑战|开战)$'), box=self.box_of_screen(*self.FIRE_BOX),
                                       raise_if_not_found=False, time_out=3, after_sleep=0.4):
                self.snapshot("契灵-找不到挑战按钮")
                return 'error'
            if not self._confirm_low_plates():
                return 'error'
            if self._cap_hit('契灵', '结契阶段'):
                return 'done'
            screen = self._wait_battle_entry(capture=True)
            if screen == 'stopped':
                self._stamina_quit("契灵结契")
                return 'done'
            if screen == 'error':
                return 'error'
            self._battle_controls(screen)
            self._plate_exhausted = False
            win = self._catch_battle_wait()
            if win is None:
                return 'error'
            played = self.count
            self.trigger_count += 1
            self.count += 1
            if self._plate_exhausted:
                self.log_warning("战斗内缺少可用式盘，已退出结契")
                return 'done'
            if win == 'settled':
                self.log_info(f"已领取第 {played} 场奖励，未识别捕获结果")
            elif win:
                self.log_info(f"捕获成功（第 {played} 场）")
            else:
                self.log_info(f"本场未捕获契灵（第 {played} 场）")
            self._grind_rest("契灵结契")
        return 'done'

    def _exit_no_plate(self, exhausted=True):
        """退出结契并关闭失败页。点到退出确认后才记录式盘耗尽。"""
        if not self._exit_via_topleft_confirm(confirm_box=(0.50, 0.54, 0.66, 0.66)):
            self.log_warning("未找到退出结契的确认按钮，任务停止")
            self.snapshot("契灵-未确认退出结契")
            return False
        # 退战后可能出现带操作按钮的结契失败页，也可能出现通用失败横幅。
        for _ in range(3):
            if self.ocr(match=self.CAP_ABANDON_RE, box=self.box_of_screen(*self.CAP_ABANDON_BOX)):
                if not self._leave_failed_catch():
                    return False
                break
            if not (self.find_one('Battle_Failure', threshold=0.85, box=self.B('Battle_Failure'))
                    or self.wait_ocr(match=re.compile('失败|点击屏幕继续|再次挑战'),
                                     box=self.box_of_screen(0.25, 0.15, 0.80, 0.98),
                                     raise_if_not_found=False, time_out=1.5)):
                break
            self.click_rect_random((0.10, 0.15, 0.22, 0.28), after_sleep=0.6)
        if not self._finish_catch_screens():
            return False
        self._plate_exhausted = exhausted
        return True

    @classmethod
    def _capture_success(cls, labels):
        return (any(cls.CAP_WIN_TITLE.fullmatch(label) for label in labels)
                or {'升至10级解锁', '升至20级解锁'}.issubset({''.join(s.split()) for s in labels}))

    def _catch_settlement_page(self):
        frame = self.frame
        if self.ocr(match=self.CONTINUE_TIP_RE, box=self.box_of_screen(*self.CONTINUE_TIP_BOX), frame=frame):
            return 'bowl', frame
        screen = self._stone_screen(frame=frame)
        if screen == 'reward':
            return screen, frame
        if screen not in (None, 'catch', 'search'):
            return None
        hits = self.ocr(match=self.CAP_RESULT_RE, box=self.box_of_screen(*self.CAP_RESULT_BOX), frame=frame)
        labels = [hit.name.strip() for hit in hits]
        if self._capture_success(labels):
            return 'showcase', frame
        if (screen and not any(self.CAP_OVERLAY_RE.search(label) for label in labels)
                and not any(self.find_one(name, threshold=0.9, box=self.B(name), frame=frame)
                            for name in ('Battle_Failure', 'Battle_Success'))):
            return screen, frame
        return None

    def _finish_catch_screens(self):
        """每次转场后重新确认前景。只在回到结契详情或探查页后完成本场。"""
        # 成功展示动画可能吞下首点；奖励碗也可能在展示页关闭后才出现。
        showcase_taps = 0
        for _ in range(7):
            page = self.wait_until(self._catch_settlement_page, time_out=5, settle_time=0,
                                   post_action=lambda: self.sleep(0.2))
            if not page:
                break
            screen, frame = page
            if self.frame is not frame:
                continue
            if screen in ('catch', 'search'):
                return True
            if screen == 'showcase':
                if showcase_taps >= 3:
                    self.log_warning("已点击三次，捕获展示页仍未关闭")
                    break
                if self._click_on_frame(frame, self.click_rect_random, (0.05, 0.15, 0.15, 0.28), after_sleep=0.8):
                    showcase_taps += 1
            elif screen == 'bowl':
                if not self._dismiss_continue_screens(what="奖励碗", first_click_delay=0.35):
                    break
            elif self.dismiss_reward_scroll() is False:
                break
        self.snapshot("契灵-结算界面未关闭")
        return False

    def _leave_failed_catch(self):
        box = self.box_of_screen(*self.CAP_ABANDON_BOX)

        def visible():
            return self.ocr(match=self.CAP_ABANDON_RE, box=box)

        def click():
            if buttons := visible():
                self.click_box(buttons[0], after_sleep=0.35)

        if self.click_entry_confirm(click, lambda: not visible(), signal='disappear', pre_check=False):
            return True
        self.log_warning("未能确认「放弃结契」按钮已关闭，停止结契", screenshot=True)
        return False

    def _catch_battle_wait(self):
        """胜负返回布尔值。仅见奖励时返回 settled；不能确认结算或退出时返回 None。"""
        result_box = self.box_of_screen(*self.CAP_RESULT_BOX)
        win = False
        cap_again = self.config.get("Bondling Mode") != "高级盘子" and self.config.get("Continuous Catch", False)
        retried_step = 0
        retry_visible = False
        exited = False
        plate_box = self.box_of_screen(*self.MANUAL_PLATE_BOX)
        plate_since = None
        plate_misses = None  # 首次出现前不计漏检。出现后连续消失两帧，本场停止查选盘。

        def check():
            nonlocal win, retried_step, retry_visible, plate_since, plate_misses, exited
            # 单帧探测：内层等待会把外层 wait_until 的 0.2s 节流击穿到 ~83% 满速占空比
            hits = self.ocr(match=self.CAP_RESULT_RE, box=result_box)
            labels = [box.name.strip() for box in (hits or [])]
            text = ''.join(labels)
            if any(key in text for key in ('选择默认结契式盘', '连续使用式盘', '优先连接羁绊式神')):
                self.snapshot("契灵-战斗中仍在结契设置")
                win = None
                return True
            retry_visible = '再次结契' in labels
            if self._capture_success(labels):
                win = True
                return True
            if retry_visible and cap_again:
                # 失败页渲染和退场都有延迟，同一个已用次数只点一次。
                progress = self.CAP_PROGRESS.search(text)
                if not progress:
                    return False
                used, limit = map(int, progress.groups())
                if not (1 <= used <= limit <= 10):
                    return False
                if used < limit:
                    if used > retried_step:
                        retried_step = used
                        plate_since = plate_misses = None
                        self.click_rect_random((0.53, 0.83, 0.70, 0.91))
                        self.log_info(f"再次结契（已用 {used}/{limit} 次）")
                    return False
            if any(label in ('放弃', '放弃结契') for label in labels):
                win = False if self._leave_failed_catch() else None
                return True
            if '式盘不足' in text:
                exited = self._exit_no_plate()
                win = False if exited else None
                return True
            if self.find_one('Battle_Success', threshold=0.9, box=self.B('Battle_Success')):
                win = True  # 通用胜利兜底同样置 win，避免把胜利当失败并跳过成功横幅清理
                self.click_rect_random((0.1, 0.1, 0.9, 0.47))
                return True
            if self.find_one('Battle_Failure', threshold=0.9, box=self.B('Battle_Failure')):
                self.click_rect_random((0.1, 0.1, 0.9, 0.47))
                win = False
                return True
            reward = self.dismiss_reward_scroll(tap_rect=(0.2, 0.2, 0.3, 0.3))
            if reward is not None:
                win = 'settled' if reward else None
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
                        exited = self._exit_no_plate()
                        win = False if exited else None
                        return True
                elif plate_misses is not None:
                    plate_since = None
                    plate_misses += 1
            return False

        if self.wait_until(check, time_out=self.BattleTime, settle_time=0,
                           raise_if_not_found=False, post_action=lambda: self.sleep(0.2)):
            if win is None:
                return None
            if not exited and not self._finish_catch_screens():
                return None
            if win != 'settled':
                self._bump('win' if win else 'lose')
            return win
        if retry_visible:
            self.snapshot("契灵-再次结契进度未更新")
            return None
        if self._stone_screen() or not (self.battle_controls_visible()
                                       or self.find_one('Bondling_ManualPlate', threshold=0.82, box=plate_box)):
            self.snapshot("契灵-战斗超时且不在战场")
            return None
        self.log_warning("结契战斗结束超时（可能无盘子卡在选盘界面，尝试左上角退出）")
        self._bump('timeout_fight')
        return False if self._exit_no_plate(exhausted=False) else None
