import re
import time

import numpy as np

from ok import TaskDisabledException

from src.task_settings import configure_preset_settings, order_settings, show_when
from src.tasks.BaseBattleTask import BaseBattleTask
from src.tasks.mixins.daily_state import DailyStateMixin
from src.tasks.stop_navigation import default_return_action, queue_return_home


class AreaBossTask(BaseBattleTask):
    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
地域鬼王每日挑战：先点开左侧「今日挑战」数还剩几个「未选择」的槽位，一个不剩就直接收尾；否则在配置的
筛选页签（悬赏/热门/最新/征服/收藏）里从上往下挑规则没被「排除规则」筛掉、今天还没打过的鬼王，
进详情页调好难度，锁定阵容打一场；打赢回到详情页把底部亮着的挑战奖励领掉，再回列表换下一只，
直到槽位用完、挑战次数用完，或游戏提示今天能挑战的鬼王已经用完（「每日最多挑战N个鬼王」）。卡片上「挑战」是金红色的才点得进去（没打过的能打，
今天打过的也能再进）；黑灰色的是今天打不了（次数用完或声望不够），不点。每只鬼王打过一场、奖励领掉就换下一只，
当天再跑也不再打。建议锁定阵容（打鬼王限定式神）。
## 要点
- 筛选页已开时直点配置页签；没开 → 点「筛选」按钮（模板优先、OCR 兜底）再点页签。
- 挑战奖励：档位（6000/12000/20000）看的是全服通关人数，自己打赢了也不一定有得领。打赢回到详情页，底部亮着的达摩
  （外圈一圈青色光晕）是没领的奖励，领掉再走；不亮的（没到档位、已领）不动。
- 今天打没打过：挑鬼王时读详情页上自己的评分，大于 0 就是今天打过——不再打，亮着的挑战奖励顺手领掉；
  评分是 0 才打。评分读不到时（被提示条盖住）以亮着的奖励位为准。进程里另记当天的已打名单，名单里的卡片不再点。
- 挑鬼王：「挑战」是黑灰字的卡片不点；卡片下方的规则行命中「排除规则」「排除关键词」的跳过；悬赏页签的卡片
  没有规则行，规则到详情页读，命中就点右上「✕」关掉详情页换下一只。金红的卡片点了却没进详情页（弹
  「声望达到N开启挑战」）的也跳过。「挑战」被页签栏压住一截的卡片，先把列表往下挪一点再判，不当成黑灰字。
  可见的卡片都试过后往上滑动列表接着找。
- 难度：「难度」选「普通」（默认）时按「挑战难度」的等级打（默认 1，60 为最高）。游戏记着上次选的难度，
  详情页停在「极」就先点「普」切回来，再把等级调到配置值：差得多先拖一下滑条，再用减号/加号细调。
  选「极」时按页面当前的星级和词条打，星级和词条不动，这只鬼王没解锁「极」就跳过；打完可能停在
  「分享」页（「极」必停，普通难度每周首杀等也会），点左上角的返回珠回胜利页领奖励。
- 悬赏页签（难度选「普通」时）：顶部「每日悬赏奖励」还没领时，进详情页先点「极」入口切到「极」难度再挑战——
  悬赏奖励只认极难度，星级和词条按页面现状不动，没解锁「极」的鬼王跳过；奖励已领（或关掉「悬赏打极难度」）
  后按普通难度打。
- 预设换队：开启后首场在右侧「队伍预设」面板按「队伍名」选队出战（同时替换御魂和队伍，
  可选先切「分组名」）；换队失败直接结束任务，不按当前阵容硬打；之后的鬼王直接锁定阵容点「挑战」。"""
    FLOW_CHART = [
        ("start", "启动：日常-战斗-地域鬼王"),
        ("step", "进探索 → 底栏「地域鬼王」入口（模板优先，OCR 兜底）"),
        ("step", "点开左侧「今日挑战」，数「未选择」的槽位", "面板点不开就当不知道，照常往下走"),
        ("dec", "还有「未选择」的槽位?", [
            ("没有", [("step", "今天的鬼王都打过了，直接收尾")]),
            ("有", [
                ("loop", "挑战循环（挑战次数 / 剩余槽位 / 挑战时限）", [
                    ("step", "筛选页已开 → 直点配置的页签", "没开 → 点「筛选」按钮（模板/OCR）再点页签"),
                    ("loop", "自上而下找鬼王，这一屏都试过后上滑列表", [
                        ("note", "「挑战」被页签栏压住一截的卡片，先把列表往下挪一点再判"),
                        ("dec", "卡片「挑战」是黑灰字（今天打不了），规则行命中「排除规则 / 排除关键词」，或今天打过（当天名单里有）?", [
                            ("是", [("step", "跳过这张卡片，不点")]),
                            ("否", [
                                ("step", "点卡片的「挑战」"),
                                ("dec", "进了详情页?", [
                                    ("没进（声望不够）", [("step", "跳过这张卡片")]),
                                    ("进了", [
                                        ("dec", "详情页上自己的评分大于 0（今天打过）?", [
                                            ("是", [("step", "领掉亮着的挑战奖励，关掉详情页换下一只", "这只今天打过，不再打")]),
                                            ("否", [
                                                ("dec", "评分读不到时，底部有亮着的挑战奖励?", [
                                                    ("有", [("step", "领掉奖励，关掉详情页换下一只", "这只今天打过，不再打")]),
                                                    ("没有", [
                                                        ("dec", "要打「极」难度（难度选了「极」，或悬赏奖励没领）?", [
                                                            ("是", [("step", "点「极」入口切到「极」难度", "没解锁「极」或没切过去：关掉详情页，跳过这只")]),
                                                            ("否", [
                                                                ("step", "详情页停在「极」就点「普」切回「普通」", "切不回去：跳过这只"),
                                                                ("step", "读鬼王名和规则"),
                                                            ]),
                                                        ]),
                                                        ("dec", "规则命中排除条件?", [
                                                            ("是", [("step", "点右上「✕」关掉详情页，接着找")]),
                                                            ("否", [("step", "记为选定鬼王")]),
                                                        ]),
                                                    ]),
                                                ]),
                                            ]),
                                        ]),
                                    ]),
                                ]),
                            ]),
                        ]),
                    ]),
                    ("step", "没有可打的鬼王 → 按已完成场次收尾"),
                    ("step", "把「难度选择」调到配置的等级", "差得多先拖滑条再点减号/加号；要打「极」时不调"),
                    ("dec", "首场且开启「预设换队」?", [
                        ("是", [
                            ("step", "右侧「队伍预设」面板换队出战",
                             "按「分组名」（可选）与「队伍名」选卡+「出战」并点确认弹窗；换队失败直接结束（未填队伍名=不换队直接打）"),
                            ("step", "面板收起后若仍见「挑战」则锁定并点击开战", "若「出战」已直接进战斗则直接衔接战斗检测"),
                        ]),
                        ("否", [("step", "锁定阵容并点「挑战」")]),
                    ]),
                    ("dec", "提示「每日最多挑战N个鬼王」?", [
                        ("是", [("step", "今天能挑战的鬼王已用完：记下，收尾")]),
                        ("否", [
                            ("dec", "开战了?", [
                                ("没开战", [("step", "关掉详情页，换下一只鬼王")]),
                                ("开战", [
                                    ("step", "首场检测自动战斗，后续点绿标"),
                                    ("step", "等待战斗结算", "失败或超时直接结束"),
                                    ("step", "打完停在「分享」页：点返回珠回胜利页", "「极」必停；普通难度（每周首杀等）也会停"),
                                    ("step", "领取详情页底部亮着的挑战奖励", "没亮的跳过"),
                                    ("step", "关掉详情页回列表，换下一只鬼王"),
                                ]),
                            ]),
                        ]),
                    ]),
                ]),
            ]),
        ]),
        ("step", "返回主页"),
        ("end", "结束"),
    ]

    # ---------- 换队：鬼王详情页右侧「队伍预设」面板 ----------
    # 已通关（4 按钮）与未通关（3 按钮）两种详情页右缘的按钮数不同，「队伍预设」整格 y 位置随之
    # 漂移（文字中心分别在 (0.944,0.561) 和 (0.944,0.443)）——固定点击点会点空，改点 OCR 命中框
    # 中心（基类 entry_point=None 支持），搜索框纵向加宽同时罩住两态。面板跟着入口一起平移：
    # 分组列、「出战」、滑块的偏移与入口文字一致，所以下面的框按 4 按钮的页面量取，
    # 运行时按入口文字的位置整体挪（_preset_panel_shift）
    _PRESET_ENTRY_BOX = (0.895, 0.375, 0.995, 0.635)   # 右缘「队伍预设」文字 OCR 框（罩 3/4 按钮两态）
    _PRESET_ENTRY_Y = 0.561                           # 量取下面各框时「队伍预设」文字中心的 y（4 按钮页）
    _PRESET_GROUP_BOX = (0.475, 0.325, 0.570, 0.850)   # 面板左栏分组列（默认分组/分组2… 整列覆盖）
    _PRESET_NAME_BOX = (0.580, 0.325, 0.872, 0.775)    # 预设卡片整列（右界到卡边 0.872，滑槽 0.885 之外；
                                                       # y 是 4 按钮页基线：384 帧实测运行时 dy=-0.12，挪后 y 0.205-0.655 正落在卡片 0.208-0.648 上）
    _PRESET_GO_BOX = (0.675, 0.778, 0.775, 0.842)      # 面板底部「出战」按钮
    _PRESET_SCROLLBAR = (0.885, 0.896, 0.378, 0.728)

    # ---------- 筛选列表 ----------
    # 右侧筛选栏里每张卡片有一行标题：鬼王名（热门是「击杀N次」、征服是「历史排名」），
    # 热门/最新/征服/收藏的标题行下面一行是这只鬼王的规则，悬赏页签的卡片没有规则行。
    # 列表能滚动，卡片停在哪里不固定：读到哪里就点哪里，不用固定的行坐标
    _LIST_TITLE_BOX = (0.66, 0.27, 0.80, 0.95)     # 标题列；规则行从标题下方起也压在这一列里
    _BOUNTY_TITLE_TOP = 0.30                       # 悬赏页签顶部多一条「每日悬赏奖励」，从横条下方读起
    _LIST_RULE_BOX = (0.70, 0.018, 0.87, 0.075)    # 规则行：x 范围，相对标题行中心的纵向偏移
    _TITLE_RULE_GAP = 0.046                        # 标题行中心到规则行中心
    # 卡片「挑战」两个字：x 范围，标题行上方 0.088 到 0.008。左界避开卡片左上角同样是大红色的「极」徽记
    _CARD_BUTTON = (0.85, 0.088, 0.90, 0.008)
    # 卡片「挑战」两个字：金红色（红焰红描边）的点得进去——没打过的能打，今天打过的也能再进；
    # 黑灰字的是今天打不了（次数用完或声望不够），点了只弹提示，所以不点。金红字在这一格里红墨占近一成，黑灰字为零
    _CARD_RED_SHARE = 0.04
    _LIST_EDGE = 0.05                               # 距扫描区上沿不足这么远的无规则「标题」是被裁掉的卡片碎片
    # 点卡片后弹在画面中部的提示：声望不够（「声望达到N开启挑战」）、当日鬼王只数用完（「每日最多挑战N个鬼王」）
    _TOAST_BOX = (0.26, 0.29, 0.86, 0.70)
    _LOCKED_TOAST_RE = re.compile('声望')
    _LIST_SWIPE = (0.76, 0.86, 0.76, 0.56)         # 列表上滑：从第三张卡片拖到第一张
    _NUDGE_MARGIN = 0.05                            # 给被页签栏压住的卡片让位时多往下挪的一点（滑动起终点各带随机偏差）
    _TITLE_RE = re.compile(r'^[\u4e00-\u9fff]{2,}')
    # 热门、征服页签的卡片标题是统计文字，不是鬼王名
    _STAT_TITLE_RE = re.compile(r'^(?:击杀|历史排名)')
    _TAB_RE = re.compile(r'^(?:悬赏|热门|最新|征服|收藏)$')
    _LIST_TEXT_CONF = 0.8
    # 详情页的鬼王名是毛笔字，识别置信度偏低（只用来记日志和去重），门槛放低
    _NAME_CONF = 0.5
    # 悬赏页签顶部横条：「每日悬赏奖励 n/1」
    _BOUNTY_HEADER_BOX = (0.70, 0.245, 0.90, 0.305)

    # ---------- 「今日挑战」面板 ----------
    # 点左侧「今日挑战」图标，旁边展开三个槽位：今天打过的是头像，还没打的是深色圆写着「未选择」，
    # 声望不够没解锁的写「N 声望开启」。面板开着时槽位之间是深色底，没开时露出的是地图
    _TODAY_ICON_BOX = (0.025, 0.495, 0.095, 0.585)     # 左侧「今日挑战」图标
    _TODAY_SLOT_X = (0.158, 0.243, 0.328)              # 三个槽位的中心 x
    _TODAY_SLOT_Y = 0.556                              # 槽位中心 y
    _TODAY_SLOT_HALF = (0.028, 0.052)                  # 槽位范围的半宽、半高
    _TODAY_GAP_BOX = (0.192, 0.535, 0.208, 0.575)      # 前两个槽位之间：面板开着时是深色底
    _TODAY_SLOT_COLORFUL = 0.12                        # 头像槽位里高饱和像素的占比下限

    # ---------- 鬼王详情页 ----------
    _DETAIL_JUDGE_BOX = (0.10, 0.155, 0.24, 0.225)     # 判据：左上「难度选择」
    _DETAIL_TITLE_BOX = (0.09, 0.05, 0.36, 0.145)      # 左上的鬼王名（右界避开名字后的提示图标和跑马灯）
    _DETAIL_RULE_BOX = (0.10, 0.505, 0.47, 0.615)      # 难度滑块下方、奖励预览上方的规则行
    _DETAIL_CLOSE_BOX = (0.915, 0.015, 0.975, 0.105)   # 右上角的「✕」：关掉详情页回列表
    _CHALLENGE_BOX = (0.85, 0.71, 0.95, 0.82)
    _LOCK_BOX = (0.86, 0.88, 1, 1)
    _LEVEL_BOX = (0.235, 0.238, 0.305, 0.338)          # 「难度选择」的等级数字
    _LEVEL_DOWN_BOX = (0.166, 0.244, 0.214, 0.327)     # 等级左边的减号
    _LEVEL_UP_BOX = (0.330, 0.244, 0.377, 0.327)       # 等级右边的加号
    _ULTRA_ENTRY_BOX = (0.206, 0.163, 0.249, 0.216)    # 「难度选择」右侧的「极 / 普」入口
    LEVEL_MAX = 60
    MODE_NORMAL, MODE_ULTRA = "普通", "极"
    # 「难度选择」下面的等级滑条：滑块中心在 1 级、60 级时的 x（按 40 级、60 级两帧的滑块右沿减去半径折算）
    # 和滑条中心的 y。等级差得多时先拖一下滑条，再用减号/加号细调
    _LEVEL_SLIDER_X = (0.143, 0.4156)
    _LEVEL_SLIDER_Y = 0.3935
    _LEVEL_DRAG_GAP = 3                            # 和配置值差这么多级以上，先拖滑条
    _LEVEL_DRAG_TRIES = 2                          # 滑条最多拖几次，拖不动就交给减号/加号
    # 打完、胜利页点掉之后游戏停到这一场的「分享」页：左上角是返回珠，点它回到胜利页
    # 领奖励。「极」难度右上写着「当前选择结果」；普通难度（每周首杀等）也停这页但右上
    # 没有这行字（只有走马灯，408 帧实测），认右下分享行的「保存本地/朋友圈」标签——
    # 两个难度同位（385/408 帧一致），详情页/列表页的右下都没有这行字
    _SHARE_TITLE_BOX = (0.60, 0.11, 0.80, 0.17)
    _SHARE_TITLE_RE = re.compile('^当前选择结果$')
    _SHARE_ROW_BOX = (0.50, 0.90, 1.0, 1.0)
    _SHARE_ROW_RE = re.compile('保存本地|朋友圈')
    # 返回珠与全游戏左上返回钮同族（121 帧实测：珠框 x0.008-0.070/y0.010-0.107，箭头
    # x0.028-0.048/y0.020-0.052；旧框 (0.015,0.057,0.061,0.103) 整个压在珠座下沿、箭头全在框外）
    _SHARE_BACK_RECT = (0.010, 0.010, 0.060, 0.080)
    # 详情页底部三档挑战奖励位（6000/12000/20000）的中心与半宽半高。档位看的是全服通关人数，自己打赢了也不一定有得领：
    # 亮着的达摩（有奖励没领）外圈有一圈青色光晕；没到档位的达摩和今天没打过时一样是白脸、没有光晕，点了没有反应；
    # 领过的是福盆，左肩挂一串蓝珠链、没有白脸
    _CHEST_SLOTS = ((0.467, 0.917), (0.586, 0.917), (0.744, 0.917))
    _CHEST_HALF = (0.032, 0.052)
    _CHEST_FACE_SHARE = 0.006      # 达摩白脸占这一格的比例下限（福盆为 0，达摩约 0.015）
    _CHEST_BEAD_SHARE = 0.012      # 福盆蓝珠链占这一格的比例上限（福盆约 0.02，达摩不到 0.006）
    _CHEST_HALO_SHARE = 0.006      # 青色光晕占这一格的比例下限（亮着约 0.02，不亮为 0，福盆不到 0.004）
    # 领奖弹出的「获得奖励」卷轴压着左上的难度加减号，关卷轴点右侧插画上的空白
    _REWARD_TAP_RECT = (0.76, 0.45, 0.86, 0.55)
    # 详情页中部「世界 … 小组 … 评分 N」那一条里自己的评分：今天打过才有分，没打过是 0，换一天清零。
    # 下面一行「关主 … 评分 N」是别人的，不在框里
    _SCORE_BOX = (0.755, 0.585, 0.90, 0.665)
    _SCORE_RE = re.compile(r'评分\s*([0-9][0-9,]*)')
    _CHEST_WAIT = 2                # 评分说今天打过：等这么久看有没有亮着的奖励位
    _CHEST_LIT_WAIT = 8            # 打赢回到详情页：达摩要过一会儿才亮起来，亮了立刻往下走
    # 点了「挑战」却没开战：换下一只，连续这么多次就收尾（正常不该发生，防的是页面变了还在一只只点）
    MAX_STALLS = 3
    # 见过「每日最多挑战N个鬼王」提示的游戏日（记在所属实例 App 的 _area_boss_capped_day 上，
    # 多开互不串扰；换日自动失效）：当天再跑直接收尾
    # 今天打过、拿到奖励的鬼王名 (游戏日, {名字})，记在所属实例 App 的 _area_boss_fought 上：列表上
    # 今天打过的和没打过的一个样，只能自己记，同一天再跑不重复打。名单记进按日状态文件，
    # 重启应用也还在；换一天自然作废
    FOUGHT_STATE_FILE = 'area_boss_fought.json'

    # 「排除规则」的选项值即界面文字；命中任一类别就跳过这只鬼王
    RULE_PATTERNS = {
        "阵容限制": re.compile(
            r'限定[^回]{0,8}(?:出战|出阵|上阵)'                                   # 限定晴明出战
            r'|(?:至少|最多|只能|仅限|仅能|不得超过|不能超过|不超过).{0,6}'
            r'(?:N|R|SR|SSR|SP|卡|式神|阴阳师)'                                   # 至少2个R卡上阵
            r'|禁(?:止|用)|不允许|不可(?:以)?(?:使用|上阵|携带)'),
        "回合限制": re.compile(r'限定\s*\d+\s*回合|\d+\s*回合(?:内|以内|之内)'
                               r'|(?:最多|不超过|至多)\s*\d+\s*回合'),
        "治疗下降": re.compile(r'治疗'),
        "成员数限制": re.compile(r'成员数|上阵(?:式神)?(?:数|数量|人数)'
                                 r'|(?:式神|成员).{0,3}(?:不少于|不低于|≥|>=|保持)'),
        "鬼火削减": re.compile(r'鬼火'),
        "属性削弱": re.compile(r'(?:敌方|对方|怪物).{0,8}(?:提升|增加|加强)'
                                 r'|(?:我方|自身).{0,8}(?:下降|减少|降低)'),
    }
    _KEYWORD_SPLIT = re.compile(r'[,，;；、\s]+')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-战斗-地域鬼王"
        self._boss = None            # 选定的鬼王（详情页上的名字）；None = 还没选定
        self._boss_tried = set()     # 这一轮里不再碰的卡片和鬼王：规则被排除的、打过或被拒的、点了没反应的
        self._bounty_unclaimed = None    # 悬赏页签顶部「每日悬赏奖励」：True 没领，False 已领，None 不知道
        self._ultra_skipped = False     # 这一轮里有没有因为切不到「极」而跳过的悬赏鬼王
        self._list_lost = False         # 挑鬼王时列表面板打不开了：没有鬼王可打不算，按失败收尾

        self.default_config.update({
            "Area Boss": "悬赏",
            "Difficulty Mode": self.MODE_NORMAL,
            # 悬赏奖励只认「极」难度：难度选「普通」时，没领就在悬赏页签切到极难度再打
            "Bounty Ultra": True,
            # 普通难度的挑战等级
            "Difficulty": 1,
            # 最多打几只鬼王，每只打一场
            "AttackNumber": 3,
            "Exclude Rules": [],
            "Exclude Keywords": "",
            "Preset Enable": False,
            "Team Name": "",
            "Group Name": "",
        })
        self.config_description.update({
            "Area Boss": "要挑战的鬼王筛选页签：悬赏/热门/最新/征服/收藏；页内从上往下挑规则没被排除、"
                         "今天还没打过的鬼王，每只打一场",
            "Difficulty Mode": "难度：「普通」按下面的等级打，详情页停在「极」会先切回普通；「极」按页面当前的星级和"
                               "词条打（星级、词条不动），这只鬼王没解锁「极」就跳过",
            "Bounty Ultra": "悬赏打极难度：难度选「普通」时，悬赏页签里今天的悬赏奖励还没领的话，进鬼王详情页先切到"
                            "「极」难度再挑战（悬赏奖励只认极难度，星级和词条按页面现状不动）；没解锁「极」的鬼王跳过。"
                            "奖励已领或关掉此项后按普通难度打",
            "Difficulty": "普通难度的挑战等级（1 到 60，60 最高）：进鬼王详情页后把「难度选择」调到此等级",
            "Exclude Rules": "排除规则：勾选的类别一旦出现在鬼王的规则里（如阵容限制对应「至少2个R卡上阵」"
                             "「限定晴明出战」），这只鬼王就跳过，换列表里的下一只；全都不勾则不排除",
            "Exclude Keywords": "排除关键词（可选）：多个用逗号或空格隔开，鬼王规则里含有任意一个就跳过，"
                                "用来补充「排除规则」没覆盖的写法；留空不生效",
            "Preset Enable": "预设换队：开启后首场选定鬼王时在右侧「队伍预设」面板按「队伍名」选队出战"
                             "（同时替换御魂和队伍）；换队失败直接结束任务，不按当前阵容硬打",
            "Team Name": "要应用的队伍预设名称（开启预设换队后按此名字在「队伍预设」面板选队并出战；"
                         "留空跳过换队，按当前阵容战斗）",
            "Group Name": "队伍预设分组名（可选）：先定位到该分组再找队伍，留空则不切换分组、直接在当前分组里查找",
        })
        self.config_type.update({
            "Area Boss": {
                "type": "drop_down",
                "options": ["悬赏", "热门", "最新", "征服", "收藏"],
            },
            "Difficulty Mode": {
                "type": "drop_down",
                "options": [self.MODE_NORMAL, self.MODE_ULTRA],
            },
            "Difficulty": {"min": 1, "max": self.LEVEL_MAX},
            "Exclude Rules": {
                "type": "multi_selection",
                "options": list(self.RULE_PATTERNS),
            },
        })
        configure_preset_settings(self.config_type)
        normal = lambda config: config.get("Difficulty Mode") != self.MODE_ULTRA   # noqa: E731
        # 「悬赏打极难度」只跟着悬赏页签出现，且难度选的是「普通」；等级只对普通难度有意义
        show_when(self.config_type, "Bounty Ultra", "Area Boss", "Difficulty Mode",
                  condition=lambda config: config.get("Area Boss") == "悬赏" and normal(config))
        show_when(self.config_type, "Difficulty", "Difficulty Mode", condition=normal)
        # 显示顺序：打哪类鬼王 → 难度 → 场数/时限 → 排除 → 战斗/拟人参数 → 换队预设
        order_settings(self.default_config,
                       "Area Boss",
                       "Difficulty Mode", "Bounty Ultra", "Difficulty", "AttackNumber", "Time Limit",
                       "Exclude Rules", "Exclude Keywords",
                       "BattleTime", "Green Enable",
                       "Humanize Enable", "Humanize Min", "Humanize Max", "Evidence Shots",
                       "Preset Enable", "Team Name", "Group Name", "翻页上限")

    def run(self):
        """打完、找不到鬼王、挑战循环失败都由基类在收尾时回主页（鬼王地图、详情页、换队面板留在
        哪一页都从那里退回去）。"""
        self._humanize_reset()
        t0 = time.time()
        owner = getattr(self.executor, 'current_task', None)
        try:
            self.in_home_and_back()
            if not self.AreaBoss_page():
                self.log_warning("找不到鬼王页面")
                return False
            if not self.Battle():
                self.log_warning("地域鬼王挑战失败")
                return False
            return True
        except TaskDisabledException:
            queue_return_home(self, owner, default_return_action, self.name)
            raise
        finally:
            self.log_summary(t0, "鬼王小结")

    def AreaBoss_page(self):
        """进探索大地图后点底栏「地域鬼王」，以筛选按钮可见确认到达鬼王页（被吞补点一次）。"""
        if not self.into_explore():
            self.log_warning("未进入探索地图")
            return False

        def click_area_boss():
            if self.wait_click_feature('Exploration_AreaBoss', threshold=0.7,
                                       box=self.B('bottom'),
                                       raise_if_not_found=False, time_out=6, after_sleep=1):
                self.log_info("探索 AreaBoss")
                return
            if self.ocr_and_click(['地域', '鬼王'], 1, box=self.box_of_screen(0.48, 0.94, 0.55, 0.98)):
                self.log_info("已点击「地域鬼王」入口")
            else:
                self.log_warning("未找到「地域鬼王」入口")

        # 筛选按钮仅鬼王页可见（Battle 打开列表依赖它），作为到达判据
        if self.click_entry_confirm(
                click_area_boss,
                lambda: self.find_one('Areaboss_Filter', threshold=0.7, box=self.B('Areaboss_Filter')),
                window=4):
            self.info_set("步骤", "进入探索页面")
            return True
        self.log_warning("未确认进入地域鬼王页面")
        return False

    # ---------- 筛选列表 ----------

    def _tab_box(self):
        tab = self.config["Area Boss"]
        # 「收藏」页签位于筛选栏底端（y≈0.90）；限定下半段可与详情页右缘
        # 上部 y≈0.32 处的「收藏/已收藏」按钮物理隔离，避免残留在详情页时误点
        if tab == "收藏":
            return self.box_of_screen(0.92, 0.78, 0.97, 0.96)
        return self.B('Areaboss_Filter_Page')

    def _list_open(self):
        """筛选栏的页签（悬赏/热门/…）读得到 = 列表面板开着。详情页右缘是另一排按钮，读不到。"""
        return bool(self.ocr(match=self._TAB_RE, box=self.B('Areaboss_Filter_Page'), threshold=self._LIST_TEXT_CONF))

    def _open_list(self):
        """打开配置页签的列表面板：页签可见就直点，没开先点「筛选」再点页签。
        悬赏页签打开后顺手读顶部横条，记下今天的悬赏奖励领没领。"""
        tab = self.config["Area Boss"]
        tab_pattern = f"^{re.escape(tab)}$"
        tab_box = self._tab_box()
        if self.ocr_and_click(tab_pattern, 0.5, time_out=2, box=tab_box):
            self.log_info(f"已点击「{tab}」页签")
        elif not self._open_filter_then_tab(tab_pattern, tab_box):
            return False
        self._bounty_unclaimed = self._read_bounty_header()
        if self._bounty_unclaimed is None:
            self.log_info("没读到悬赏奖励领没领，不为悬赏切极难度")
        else:
            self.log_info("今天的悬赏奖励还没领" if self._bounty_unclaimed else "今天的悬赏奖励已经领过")
        return True

    def _open_filter_then_tab(self, tab_pattern, tab_box):
        """面板没开：点「筛选」按钮再点页签。"""
        if self.wait_click_feature('Areaboss_Filter', threshold=0.7,
                                   box=self.B('Areaboss_Filter'),
                                   raise_if_not_found=False, time_out=5, after_sleep=1):
            self.log_info("打开地域鬼王筛选")
            self.info_set("步骤", "选择鬼王")
        elif self.ocr_and_click(['筛', '选'], time_out=5, box=self.B('Areaboss_Filter')):
            self.log_info("已点击「筛选」按钮")
        else:
            self.log_warning("未找到地域鬼王「筛选」按钮")
            return False
        if not self.wait_click_ocr(match=re.compile(tab_pattern), box=tab_box,
                                   time_out=3, raise_if_not_found=False):
            self.log_warning(f"未找到地域鬼王「{self.config['Area Boss']}」页签")
            return False
        self.log_info(f"已点击「{self.config['Area Boss']}」页签")
        return True

    def _read_bounty_header(self):
        """悬赏页签顶部「每日悬赏奖励 n/1」领没领：True 没领，False 已领；
        不是悬赏页签或横条读不到返回 None。"""
        if self.config["Area Boss"] != "悬赏":
            return None
        hits = self.ocr(box=self.box_of_screen(*self._BOUNTY_HEADER_BOX), threshold=self._LIST_TEXT_CONF) or []
        text = ''.join(hit.name for hit in hits).replace(' ', '')
        if '0/1' in text:
            return True
        if '1/1' in text:
            return False
        return None

    def _bounty_ultra_pending(self):
        """这一次要不要为悬赏奖励打「极」难度：在悬赏页签、难度选的是「普通」、开着「悬赏打极难度」、
        且今天的悬赏奖励还没领。"""
        return (self.config["Area Boss"] == "悬赏" and bool(self.config.get("Bounty Ultra"))
                and self.config.get("Difficulty Mode") != self.MODE_ULTRA and self._bounty_unclaimed is True)

    def _ultra_wanted(self):
        """这一次要不要打「极」难度：难度配置选了「极」，或者要为悬赏奖励打极（见 _bounty_ultra_pending）。
        游戏记着上一次选的难度，详情页可能停在「极」——不要打极时得先切回「普通」。"""
        return self.config.get("Difficulty Mode") == self.MODE_ULTRA or self._bounty_ultra_pending()

    # ---------- 「今日挑战」面板 ----------

    def _today_panel_open(self):
        """「今日挑战」面板展开着：槽位之间露出深色底（没开时露出的是地图的浅色）。"""
        frame = self.frame
        if not isinstance(frame, np.ndarray):
            return False
        height, width = frame.shape[:2]
        x0, y0, x1, y1 = self._TODAY_GAP_BOX
        gap = frame[int(y0 * height):int(y1 * height), int(x0 * width):int(x1 * width)]
        return gap.size > 0 and float((gap.max(axis=2) < 70).mean()) >= 0.5

    def _today_slot(self, cx):
        """展开面板里一个槽位的状态：'left' 未选择、'locked' 声望不够未解锁、'fought' 今天打过（头像）。
        读不清又不像头像的按还没打处理：宁可多试一次被拒，也不漏打。"""
        half_x, half_y = self._TODAY_SLOT_HALF
        cy = self._TODAY_SLOT_Y
        box = self.box_of_screen(cx - half_x, cy - half_y, cx + half_x, cy + half_y)
        text = ''.join(hit.name for hit in self.ocr(box=box, threshold=self._LIST_TEXT_CONF) or [])
        if '未选择' in text:
            return 'left'
        if '声望' in text:
            return 'locked'
        height, width = self.frame.shape[:2]
        patch = self.frame[int((cy - 0.034) * height):int((cy + 0.034) * height),
                           int((cx - 0.019) * width):int((cx + 0.019) * width)].astype(int)
        colourful = float(((patch.max(axis=2) - patch.min(axis=2)) > 60).mean()) if patch.size else 0.0
        return 'fought' if colourful >= self._TODAY_SLOT_COLORFUL else 'left'

    def _today_left(self):
        """点开左侧「今日挑战」，数还没打的槽位：今天还能挑战几只鬼王。
        面板是点一下展开、再点一下收起的：点之前先看开没开，已经开着就不点。刚进鬼王页就点，
        页面还在进场时这一下可能不生效，没展开就再点一次。还点不开的留证返回 None，
        调用方按不知道处理，照常去列表里试。"""
        def opened():
            for _ in range(3):
                if self._today_panel_open():
                    return True
                self.sleep(0.5)
            return False

        # 先看一眼开没开，没开就点、点完等它展开；第二下点完还没展开才按点不开处理
        for attempt in range(3):
            if opened():
                break
            if attempt == 2:
                self.log_info("「今日挑战」面板没有展开，今天还能打几只按不知道处理", screenshot=True)
                return None
            self.click_rect_random(self._TODAY_ICON_BOX, after_sleep=1)
        states = [self._today_slot(cx) for cx in self._TODAY_SLOT_X]
        left = states.count('left')
        self.log_info(f"今日挑战：打过 {states.count('fought')} 只，未解锁 {states.count('locked')} 个，"
                      f"还能挑战 {left} 只")
        return left

    def _list_top(self):
        """列表扫描区的上沿：它上面是页签栏，卡片的「挑战」滚到那里就被压住一截。"""
        return self._BOUNTY_TITLE_TOP if self.config["Area Boss"] == "悬赏" else self._LIST_TITLE_BOX[1]

    def _list_cards(self):
        """当前这一屏列表里的卡片，自上而下 [(标题, 规则或 None, 标题行中心 y)]。
        标题是鬼王名或页签自己的统计文字；悬赏页签的卡片没有规则行，规则恒为 None。"""
        bounty = self.config["Area Boss"] == "悬赏"
        top = self._list_top()
        x0, _, x1, y1 = self._LIST_TITLE_BOX
        height = self.frame.shape[0]
        rows = self.ocr(box=self.box_of_screen(x0, top, x1, y1), threshold=self._LIST_TEXT_CONF) or []
        centers = [(hit.y + hit.height / 2) / height for hit in rows]
        cards = []
        for hit, cy in zip(rows, centers, strict=False):
            title = hit.name.strip()
            if not self._TITLE_RE.match(title):
                continue
            # 标题列的左端也压着规则行的开头：上方一行处已有文字的，是规则行的左半截而不是标题
            if any(cy - self._TITLE_RULE_GAP - 0.006 <= other <= cy - self._TITLE_RULE_GAP + 0.006
                   for other in centers):
                continue
            rule = None
            if not bounty:
                rx0, dy0, rx1, dy1 = self._LIST_RULE_BOX
                strip = self.ocr(box=self.box_of_screen(rx0, cy + dy0, rx1, cy + dy1),
                                 threshold=self._LIST_TEXT_CONF) or []
                text = ''.join(part.name.strip() for part in strip if len(part.name.strip()) >= 2)
                rule = text.replace(' ', '') or None
                # 列表滚动后，上一张卡片只剩规则行露在上沿附近：它下面读不到规则，不是一张完整的卡片。
                # 悬赏页签的卡片没有规则行，露在上沿的标题就是卡片的，不能这么筛
                if rule is None and cy < top + self._LIST_EDGE:
                    continue
            cards.append((title, rule, cy))
        return cards

    def _card_patch(self, cy):
        """卡片「挑战」两个字所在的像素块（BGR），只取列表扫描区以内的部分；没有画面返回 None。"""
        frame = self.frame
        if not isinstance(frame, np.ndarray):
            return None
        height, width = frame.shape[:2]
        x0, up, x1, down = self._CARD_BUTTON
        patch = frame[int(max(cy - up, self._list_top()) * height):int((cy - down) * height),
                      int(x0 * width):int(x1 * width)].astype(int)
        return patch if patch.size else None

    def _card_clipped(self, cy):
        """卡片的「挑战」是不是被列表上沿压住了一截。金红只在字的上半截，压住四成红墨就不够判，
        这样的卡片要先让列表往下挪一点再判，不能当成黑灰字。"""
        return cy - self._CARD_BUTTON[1] < self._list_top()

    def _uncover_card(self, cy):
        """列表往下挪一点，让被页签栏压住「挑战」的卡片整个露出来。"""
        x, _, _, y = self._LIST_SWIPE
        self._swipe(x, y, x, y + self._CARD_BUTTON[1] + self._NUDGE_MARGIN - (cy - self._list_top()), 0.8)
        self.sleep(0.9)

    def _card_ready(self, cy):
        """卡片的「挑战」是不是金红色：是才点得进去。黑灰字今天打不了，调用方不点。
        画面是 BGR：红墨 = 红通道明显高过绿、蓝。"""
        patch = self._card_patch(cy)
        if patch is None:
            return False
        blue, green, red = (patch[..., i] for i in range(3))
        red_ink = (red > 130) & (red > green + 70) & (red > blue + 70)
        return float(red_ink.mean()) >= self._CARD_RED_SHARE

    def _rule_excluded(self, rule):
        """规则文字命中的排除条件：「排除规则」的类别名，或命中的关键词；不命中返回 None。"""
        text = rule.replace(' ', '')
        selected = self.config.get("Exclude Rules") or []
        for option, pattern in self.RULE_PATTERNS.items():
            if option in selected and pattern.search(text):
                return option
        for keyword in self._exclude_keywords():
            if keyword in text:
                return f"关键词「{keyword}」"
        return None

    def _exclude_keywords(self):
        raw = str(self.config.get("Exclude Keywords") or "")
        return [word for word in self._KEYWORD_SPLIT.split(raw) if word]

    def _judge_text(self):
        """详情页左上「难度选择」这一行的文字。普通难度跟着「极」入口（读作「难度选择极」）或不跟，
        「极」难度页跟着回普通的「普」入口（读作「难度选择普」）。"""
        hits = self.ocr(box=self.box_of_screen(*self._DETAIL_JUDGE_BOX), threshold=self._LIST_TEXT_CONF) or []
        return ''.join(hit.name for hit in hits)

    def _detail_open(self):
        """这一帧是否停在鬼王详情页。"""
        return '难度' in self._judge_text()

    def _ultra_mode(self):
        """详情页是否停在「极」难度：没有等级滑块，难度由星级和词条决定，任务不调。"""
        return '普' in self._judge_text()

    def _ensure_ultra(self, name):
        """把详情页切到「极」难度：已经在「极」、或点了入口后切过去返回 True；没解锁（没有入口）、
        或点了没切过去返回 False。星级和词条按页面现状不动。"""
        return self._ensure_mode(name, ultra=True)

    def _ensure_mode(self, name, ultra):
        """把详情页切到配置的难度。「难度选择」旁的入口写着能切过去的那一边：普通页是「极」、
        「极」页是「普」。已在目标难度、或点了入口后切过去返回 True；没有入口（这只鬼王没解锁
        「极」）、或点了没切过去返回 False。星级和词条按页面现状不动。"""
        if self._ultra_mode() == ultra:
            return True
        mode = self.MODE_ULTRA if ultra else self.MODE_NORMAL
        if ('极' if ultra else '普') not in self._judge_text():
            self.log_info(f"「{name}」没有解锁「极」难度，拿不到悬赏奖励")
            return False
        self.click_rect_random(self._ULTRA_ENTRY_BOX, after_sleep=1)
        for _ in range(2):
            if self._ultra_mode() == ultra:
                self.log_info(f"「{name}」已切到「{mode}」难度")
                return True
            self.sleep(0.5)
        self.log_warning(f"点了「{name}」的「{mode}」入口，页面没有切到「{mode}」难度", screenshot=True)
        return False

    def _detail_name(self):
        """详情页左上的鬼王名：只留汉字，去掉跟在名字后面的提示图标。"""
        hits = self.ocr(box=self.box_of_screen(*self._DETAIL_TITLE_BOX), threshold=self._NAME_CONF) or []
        return ''.join(re.findall(r'[\u4e00-\u9fff]+', ''.join(hit.name for hit in hits)))

    def _detail_rule(self):
        """详情页上这只鬼王的规则；读不到返回空串。"""
        hits = self.ocr(box=self.box_of_screen(*self._DETAIL_RULE_BOX), threshold=self._LIST_TEXT_CONF) or []
        return ''.join(hit.name for hit in hits).replace(' ', '')

    def _settled(self, read):
        """详情页刚打开时文字可能还没画全：读不到就稍等再读，最多三次。"""
        for _ in range(3):
            if text := read():
                return text
            self.sleep(0.3)
        return ''

    def _toast_text(self):
        """画面中部提示条上的文字（没有提示时读到的是页面自己的文字，调用方按关键词判）。"""
        hits = self.ocr(box=self.box_of_screen(*self._TOAST_BOX), threshold=self._LIST_TEXT_CONF) or []
        return ''.join(hit.name for hit in hits)

    LOCKED = 'locked'

    def _open_card(self, title, cy):
        """点卡片的「挑战」，返回详情页上的鬼王名（读不到名字就用卡片标题）。
        声望不够的鬼王不进详情页、弹「声望达到N开启挑战」：返回 LOCKED；
        既没进详情页也没有提示（点了没反应）返回 None。"""
        x0, up, x1, down = self._CARD_BUTTON
        self.click_rect_random((x0, max(cy - up, self._list_top()), x1, cy - down), after_sleep=1)

        def landing():
            if self._detail_open():
                return 'detail'
            return self.LOCKED if self._LOCKED_TOAST_RE.search(self._toast_text()) else None

        state = self.wait_until(landing, time_out=5, settle_time=0, raise_if_not_found=False)
        if state == 'detail':
            return self._settled(self._detail_name) or title
        if state == self.LOCKED:
            self.log_info(f"跳过「{title}」：声望不够，不能挑战")
            return self.LOCKED
        self.log_warning(f"点卡片「{title}」后没进详情页")
        return None

    def _close_detail(self):
        """点详情页右上的「✕」回到列表，等到「难度选择」读不到为止。"""
        if not self._detail_open():
            return True
        self.click_rect_random(self._DETAIL_CLOSE_BOX, after_sleep=1)
        if self.wait_until(lambda: not self._detail_open(), time_out=5, settle_time=0, raise_if_not_found=False):
            return True
        self.log_warning("鬼王详情页没有关掉", screenshot=True)
        self.snapshot("鬼王详情页-未关")
        return False

    def _pick_boss(self):
        """在打开的列表里自上而下找下一只可打的鬼王，停在它的详情页，返回鬼王名；没有可打的返回 None。
        「挑战」是黑灰字的卡片不点（今天打不了），规则命中排除条件的跳过；详情页上评分大于 0 的是今天打过
        （名单里记着的同样不再碰）：亮着的挑战奖励领掉就换下一只。悬赏页签的卡片没有规则行，进了详情页再读规则，
        命中就关掉换下一只。这一屏的卡片都试过后上滑列表接着找，滑到底为止。"""
        stale = rounds = 0
        nudged = False
        while True:
            cards = self._list_cards()
            rescan = False
            clipped = None
            for title, rule, cy in cards:
                if title in self._boss_tried:
                    continue
                if rule and (why := self._rule_excluded(rule)):
                    self.log_info(f"跳过「{title}」：规则「{rule}」命中{why}")
                    self._boss_tried.add(title)
                    continue
                if self._card_clipped(cy) and not nudged:
                    # 「挑战」被页签栏压住、看不出颜色：这一屏其它卡片都看过之后，再让列表往下挪一点
                    clipped = cy
                    continue
                if not self._card_ready(cy):
                    self.log_info(f"跳过「{title}」：「挑战」是黑灰字，今天打不了")
                    self._boss_tried.add(title)
                    continue
                name = self._open_card(title, cy)
                if name is None or name == self.LOCKED:
                    # 声望不够、或点了没进详情页：这张卡片不再点；列表要是被点没了就重新打开
                    self._boss_tried.add(title)
                    rescan = True
                    break
                score = self._detail_score()
                if score is None:
                    # 评分读不到（提示条压着那一行等）：亮着的挑战奖励只属于今天打过的鬼王，领到了就算打过
                    claimed = self._claim_chests(name)
                    fought = claimed
                else:
                    fought = score > 0
                    claimed = fought and self._claim_chests(name, wait=self._CHEST_WAIT)
                if fought:
                    # 这只鬼王今天打过：上次没领的挑战奖励领掉，换下一只
                    self.log_info(f"「{name}」今天打过、奖励没领，领掉不再打" if score is None else
                                  f"「{name}」今天打过（评分 {score}）"
                                  + ("，没领的挑战奖励已领掉" if claimed else "") + "，不再打")
                    self._boss_tried.update((name, title))
                    self._remember_fought(name)
                    self._close_detail()
                    rescan = True      # 关掉详情页后列表停在哪不确定，重新扫这一屏
                    break
                if self._ultra_wanted():
                    if not self._ensure_ultra(name):
                        # 要打极难度（配置选了「极」，或悬赏奖励只认极），这只打不了极：换下一只
                        self._boss_tried.update((name, title))
                        self._ultra_skipped = True
                        self._close_detail()
                        rescan = True
                        break
                elif self._ultra_mode() and not self._ensure_mode(name, ultra=False):
                    # 难度选的是「普通」，详情页却记着上次的「极」：先切回普通再读规则——「极」页上的
                    # 规则行写的是进阶说明，不是这只鬼王自己的规则；切不回去就不打这只
                    self.log_warning(f"「{name}」的详情页切不回「普通」难度，换下一只", screenshot=True)
                    self._boss_tried.update((name, title))
                    self._close_detail()
                    rescan = True
                    break
                rule = self._settled(self._detail_rule)
                why = self._rule_excluded(rule) if rule else None
                if name in self._boss_tried or why:
                    if why:
                        self.log_info(f"跳过「{name}」：规则「{rule or '未读到'}」命中{why}")
                    elif name in self._fought_today():
                        self.log_info(f"「{name}」今天打过了，跳过")
                    else:
                        self.log_info(f"「{name}」这一轮打过了，跳过")
                    self._boss_tried.update((name, title))
                    self._close_detail()
                    rescan = True      # 关掉详情页后列表停在哪不确定，重新扫这一屏
                    break
                self.log_info(f"选定鬼王「{name}」" + (f"，规则「{rule}」" if rule else "，没读到规则"))
                return name
            if rescan:
                if not self._list_open() and not self._open_list():
                    self.log_warning("关掉详情页后列表面板打不开了", screenshot=True)
                    self._list_lost = True
                    return None
                continue
            if not cards and not self._list_open() and not self._open_list():
                self.log_warning("列表面板打不开", screenshot=True)
                self._list_lost = True
                return None
            if clipped is not None and not nudged:
                self._uncover_card(clipped)
                nudged = True
                continue
            if stale >= 2 or rounds >= self._scan_rounds():
                self.log_warning("列表里没有能挑战的鬼王（「挑战」都是黑灰字，或规则被排除）")
                return None
            titles = tuple(card[0] for card in cards)
            self._swipe(*self._LIST_SWIPE, 0.8)
            self.sleep(0.9)
            rounds += 1
            nudged = False
            stale = stale + 1 if tuple(card[0] for card in self._list_cards()) == titles else 0

    # ---------- 难度 ----------

    def _difficulty(self):
        try:
            return max(1, min(self.LEVEL_MAX, int(self.config.get("Difficulty"))))
        except (TypeError, ValueError):
            return 1

    def _read_level(self):
        """详情页「难度选择」当前显示的等级数字；读不到返回 None。"""
        hits = self.ocr(match=re.compile(r'^\d{1,2}$'), box=self.box_of_screen(*self._LEVEL_BOX),
                        threshold=0.9) or []
        return int(hits[0].name) if hits else None

    def _level_slider_x(self, level):
        """等级滑条的滑块停在某个等级时的中心 x：1 级和 60 级之间线性分布。"""
        x0, x1 = self._LEVEL_SLIDER_X
        return x0 + (level - 1) * (x1 - x0) / (self.LEVEL_MAX - 1)

    def _drag_level(self, level, target):
        """按滑块现在的位置捏住它，拖到目标等级的位置。两端各多拖出去一点，滑条自己会停在尽头。
        直接发像素坐标：相对坐标的滑动带随机偏差，比滑块本身还大。"""
        height, width = self.frame.shape[:2]
        step = (self._LEVEL_SLIDER_X[1] - self._LEVEL_SLIDER_X[0]) / (self.LEVEL_MAX - 1)
        stop = self._level_slider_x(target)
        stop = stop - step if target == 1 else stop + step if target == self.LEVEL_MAX else stop
        y = int(self._LEVEL_SLIDER_Y * height)
        self.swipe(int(self._level_slider_x(level) * width), y, int(stop * width), y, duration=0.6)

    def _set_difficulty(self):
        """把详情页调到配置的难度，返回这只鬼王能不能就此开打。要打「极」：星级和词条不动，不调等级。
        要打「普通」而页面还停在「极」（挑鬼王时切过一次，这里只是兜底）：返回 False，调用方换下一只。
        然后把等级调到配置值：读等级数字，和配置值差得多就先拖一下滑条，再用减号/加号细调到配置值为止。
        等级连续读不到、或连点几次数字都不动，也停手：告警之后仍按页面上的等级打，返回 True。"""
        if self._ultra_wanted():
            self.log_info("打「极」难度：星级和词条按页面现状，不调等级")
            return True
        if self._ultra_mode():
            self.log_warning(f"「{self._boss}」的详情页停在「极」难度，切不回「普通」", screenshot=True)
            return False
        target = self._difficulty()
        unreadable = stuck = drags = 0
        previous = None
        for _ in range(self.LEVEL_MAX * 2):
            level = self._read_level()
            if level is None:
                unreadable += 1
                if unreadable >= 3:
                    break
                self.sleep(0.3)
                continue
            unreadable = 0
            if level == target:
                return True
            if abs(level - target) >= self._LEVEL_DRAG_GAP and drags < self._LEVEL_DRAG_TRIES:
                # 差得多：先拖滑条，一下跨过大半，再交给减号/加号细调（拖不动就还按加减号一格一格来）
                drags += 1
                self.log_info(f"难度 {level} → {target}，先把滑条拖过去")
                self._drag_level(level, target)
                self.sleep(0.8)
                continue
            stuck = stuck + 1 if level == previous else 0
            if stuck >= 6:
                break
            previous = level
            self.log_info(f"难度 {level} → {target}，点「{'减号' if level > target else '加号'}」")
            box = self._LEVEL_DOWN_BOX if level > target else self._LEVEL_UP_BOX
            self.click_box(self.box_of_screen(*box), after_sleep=0.3)
        self.log_warning(f"难度没调到 {target}，按页面上的难度挑战")
        return True

    # ---------- 挑战 ----------

    def _boss_daily_cap_toast(self, time_out=2.5):
        """挑战后探测「每日最多挑战N个鬼王」提示（两条叠现），
        命中=今天能挑战的鬼王已经用完。"""
        return bool(self.wait_ocr(match=re.compile('每日最多挑战'),
                                  box=self.box_of_screen(*self._TOAST_BOX),
                                  threshold=self._LIST_TEXT_CONF,
                                  raise_if_not_found=False, time_out=time_out))

    def _skip_boss(self):
        """这只鬼王不打了：记下来，关掉详情页回列表。"""
        self._boss_tried.add(self._boss)
        self._boss = None
        self._close_detail()

    def _fought_today(self):
        """今天打过、拿到奖励的鬼王名；换一天清空。名单从按日状态文件里读（文件缺失、是别的日子的、
        损坏、读不了都当空集），读过一次留在本实例 App 里。"""
        day = self._game_day()
        owner = getattr(self, '_app', None)
        if owner is None:
            owner = self
        fought = getattr(owner, '_area_boss_fought', None)
        if fought is None or fought[0] != day:
            try:
                data = DailyStateMixin.load_day_state(
                    self.day_state_path(self.FOUGHT_STATE_FILE), day)
            except Exception as e:
                self.log_warning(f"读取地域鬼王已打名单失败: {e}")
                data = None
            fought = (day, {str(name) for name in (data or {}).get('names') or []})
            owner._area_boss_fought = fought
        return fought[1]

    def _remember_fought(self, name):
        """打完一只记进今天的名单并落盘（名字为空就不记）。写不进去也留在进程里，这次运行照样不重复打。
        热门、征服页签读不出详情页上的名字时拿卡片上的统计文字顶替，那不是鬼王名，不记：
        这只打没打过靠详情页上的评分认，不靠名单。"""
        if not name or self._STAT_TITLE_RE.match(name):
            return
        names = self._fought_today()
        names.add(name)
        try:
            DailyStateMixin.save_day_state(self.day_state_path(self.FOUGHT_STATE_FILE),
                                           {'names': sorted(names)}, self._game_day())
        except Exception as e:
            self.log_warning(f"写入地域鬼王已打名单失败: {e}")

    def _chest_glowing(self, slot):
        """这一格奖励位是不是亮着的达摩（这只鬼王有挑战奖励没领）：白脸，外圈一圈青色光晕。
        没到档位的达摩是同样的白脸、没有光晕；领过的是福盆，左肩挂一串蓝珠链、没有白脸。画面是 BGR。"""
        frame = self.frame
        if not isinstance(frame, np.ndarray):
            return False
        height, width = frame.shape[:2]
        cx, cy = slot
        hw, hh = self._CHEST_HALF
        patch = frame[int((cy - hh) * height):int((cy + hh) * height),
                      int((cx - hw) * width):int((cx + hw) * width)].astype(int)
        if not patch.size:
            return False
        blue, green, red = (patch[..., i] for i in range(3))
        face = (red > 225) & (green > 225) & (blue > 215)
        beads = (blue > 170) & (green < 170) & (red < 120)
        halo = (blue > 160) & (green > 160) & (np.abs(blue - green) <= 30) & (blue - red >= 35)
        return (float(face.mean()) >= self._CHEST_FACE_SHARE and float(beads.mean()) <= self._CHEST_BEAD_SHARE
                and float(halo.mean()) >= self._CHEST_HALO_SHARE)

    def _glowing_chests(self):
        return [slot for slot in self._CHEST_SLOTS if self._chest_glowing(slot)]

    def _detail_score(self):
        """详情页上自己今天的评分：今天打过才有分，没打过是 0；读不到（被提示条盖住等）返回 None。
        页面刚打开那一行可能还没画全：读不到就稍等再读，最多三次。"""
        for _ in range(3):
            hits = self.ocr(box=self.box_of_screen(*self._SCORE_BOX), threshold=self._LIST_TEXT_CONF) or []
            found = self._SCORE_RE.search(''.join(hit.name for hit in hits))
            if found:
                return int(found.group(1).replace(',', ''))
            self.sleep(0.3)
        return None

    def _reopen_boss_for_claim(self, name):
        """详情页被红叉模板误点「✕」关掉了：回列表把这只鬼王重新点开，接着领奖励。
        列表打不开、卡片被刷走或点不开就放弃——下次任务进它的详情页会按「今天打过」
        把奖励领掉。"""
        if not self._list_open() and not self._open_list():
            self.log_warning("回列表重开鬼王失败：列表面板打不开", screenshot=True)
            return False
        for title, _rule, cy in self._list_cards():
            if title != name and name not in title and title not in name:
                continue
            if self._open_card(title, cy) in (None, self.LOCKED):
                return False
            self.log_info(f"详情页被误关了，重新打开「{name}」接着领挑战奖励")
            return True
        self.log_info(f"列表上没找到「{name}」，这只的挑战奖励下次再领")
        return False

    def _claim_chests(self, name, wait=0):
        """详情页底部亮着的达摩是这只鬼王没领的挑战奖励：点最左边一格领取，再点掉「获得奖励」卷轴
        （基类 dismiss_reward_scroll）。点了没弹卷轴就不再点。wait>0 先等详情页和亮着的奖励位出来。
        返回是否领到了奖励。"""
        if wait > 0:
            self.wait_until(lambda: self._detail_open() and self._glowing_chests(),
                            time_out=wait, settle_time=0, raise_if_not_found=False)
        claimed = False
        for _ in self._CHEST_SLOTS:
            if not self._detail_open():
                break
            slots = self._glowing_chests()
            if not slots:
                break
            if not claimed:
                self.log_info(f"「{name}」的详情页有 {len(slots)} 档挑战奖励没领，领取")
            self.click_relative(*slots[0], after_sleep=0.5)
            scroll = self.dismiss_reward_scroll(time_out=3, tap_rect=self._REWARD_TAP_RECT, what="鬼王挑战奖励卷轴")
            if scroll is None:
                if not claimed:
                    self.log_warning(f"点了「{name}」亮着的奖励位，没弹出「获得奖励」", screenshot=True)
                break
            if not scroll:
                break               # 卷轴点了没关掉（基类已告警留证），还压在页面上，不再往下点
            claimed = True
        if claimed:
            self.log_info(f"「{name}」的挑战奖励已领取")
        return claimed

    def _preset_panel_shift(self):
        """「队伍预设」文字比量取面板各框时高多少，面板就整体上移多少（未通关的详情页右缘少一个
        「分享战绩」，入口和面板都往上挪一截）；读不到入口按不动。"""
        hits = self.ocr(match=re.compile('队伍预设'), box=self.box_of_screen(*self._PRESET_ENTRY_BOX))
        if not hits:
            return 0.0
        return (hits[0].y + hits[0].height / 2) / self.frame.shape[0] - self._PRESET_ENTRY_Y

    def _share_page_open(self):
        """停在打完这一场的「分享」页：「极」难度右上写着「当前选择结果」；普通难度的
        同款报告页没有这行字（右上只有走马灯），认右下的分享行。"""
        if self.ocr(match=self._SHARE_TITLE_RE, box=self.box_of_screen(*self._SHARE_TITLE_BOX),
                    threshold=self._LIST_TEXT_CONF):
            return True
        return bool(self.ocr(match=self._SHARE_ROW_RE, box=self.box_of_screen(*self._SHARE_ROW_BOX),
                             threshold=self._LIST_TEXT_CONF))

    def _leave_share_page(self):
        """结算点穿之后，等页面落到鬼王详情页或「分享」页（最多三秒）。落在「分享」页
        （「极」必停，普通难度每周首杀等也会）就点左上角的返回珠回胜利页，胜利页照常
        点穿领奖励；回到详情页就交给后面的流程。返回是否见过分享页。"""
        def landing():
            if self._share_page_open():
                return 'share'
            return 'detail' if self._detail_open() else None

        if self.wait_until(landing, time_out=3, settle_time=0, raise_if_not_found=False) != 'share':
            return False
        self.log_info("打完停在「分享」页，点左上角的返回珠回胜利页领奖励", screenshot=True)
        self.click_rect_random(self._SHARE_BACK_RECT, after_sleep=1.5)

        def back():
            if page := self._settlement_page(read_tip=True, read_time=True, after_settlement=True):
                return page
            return 'detail' if self._detail_open() else None

        state = self.wait_until(back, time_out=6, settle_time=0, raise_if_not_found=False)
        if state is None:
            self.log_warning("分享页点了返回，既没回到胜利页也不在鬼王详情页", screenshot=True)
        elif state != 'detail':
            self.log_info("已回到胜利页，接着领奖励")
            self._close_battle_settlement(state)
        return True

    def Battle(self):
        """每只鬼王打一场：列表里挑下一只可打的 → 详情页调难度 → 锁定阵容点「挑战」→ 结算 → 回列表。
        先看「今日挑战」还剩几个槽位，一场都不剩直接收尾；游戏提示今天能挑战的鬼王已用完、
        或列表里没有可打的鬼王时也收尾。"""
        self.log_info("进入battle")
        self.count = 1
        self.trigger_count = 1  # 任务实例跨次启动复用，不重置会在第二次运行首战越界
        self._boss = None
        self._boss_tried = set(self._fought_today())     # 今天之前几次启动打过的不再打
        self._bounty_unclaimed = None
        self._ultra_skipped = False
        self._list_lost = False
        owner = getattr(self, '_app', None)
        if owner is None:
            owner = self
        if getattr(owner, '_area_boss_capped_day', None) == self._game_day():
            self.log_info("今天能挑战的鬼王已经用完，地域鬼王完成")
            return True
        left = self._today_left()
        if left == 0:
            self.log_info("今天能挑战的鬼王都已经打过，地域鬼王完成")
            return True
        # 最多打几只：挑战次数，「今日挑战」读得到时再受剩余槽位限制
        budget = self.AttackNumber
        if left is not None:
            budget = left if budget <= 0 else min(budget, left)
        capped = stalled = 0
        while (budget <= 0 or self.count <= budget) and not self._time_up():
            if self._stamina_recent():
                return self._stamina_quit("地域鬼王")
            # 上一次留下的详情页还开着就先关掉，回列表找下一只
            self._close_detail()
            if not self._open_list():
                self.log_warning("打不开地域鬼王筛选列表")
                return False
            self.sleep(1)
            self._boss = self._pick_boss()
            if self._boss is None:
                if self._list_lost:
                    return False
                if self.count == 1 and left:
                    self.log_info(f"「今日挑战」还有 {left} 个槽位，列表里却没有能挑战的鬼王")
                break
            if not self._set_difficulty():
                # 要打「普通」却回不到普通（已告警留证）：不按「极」硬打，换下一只
                self._skip_boss()
                stalled += 1
                if stalled >= self.MAX_STALLS:
                    break
                continue
            first = self.count == 1
            clicked = True
            if first and (team_name := self._preset_swap_team()):
                # 首场在鬼王详情页右侧「队伍预设」面板换队出战（同时替换御魂和队伍）；
                # 应用失败按失败收尾，绝不按当前阵容硬打（未开开关/未填名=不换队直接打）
                group_name = str(self.config.get("Group Name") or "").strip()
                if not self.switch_team_by_page_preset(team_name, group_name=group_name,
                                                       scrollbar=self._PRESET_SCROLLBAR):
                    self.log_warning(f"地域鬼王「队伍预设」面板换队失败（找不到「{team_name}」或面板未响应），结束任务")
                    return False
                # 面板「出战」收起后若仍停留在详情页（可见「挑战」鼓），补锁并点击开战；
                # 若「出战」已直接进入战斗，短超时未见「挑战」则直接衔接战斗检测
                if challenge := self.wait_ocr(match=re.compile('挑战'),
                                              box=self.box_of_screen(*self._CHALLENGE_BOX),
                                              raise_if_not_found=False, time_out=2):
                    # 换队当场可能重置锁态：补锁等翻转确认（confirm=2 防双击回翻）
                    self.Lock_team(self._LOCK_BOX, confirm=2)
                    self.click_box(challenge[0], after_sleep=0.5)
                    self.log_info("换队后检测到「挑战」按钮，已锁定并点击开战")
                else:
                    self.log_info("换队出战后未见「挑战」按钮，按已直接进入战斗继续")
                    clicked = False
            else:
                # 打完偶尔压在详情页上的「获得奖励」卷轴先关掉，否则「挑战」点不到；
                # 自动确认成功后沿用已锁阵容，不再逐只重检
                self.dismiss_reward_scroll(tap_rect=self._REWARD_TAP_RECT)
                self.lock_lineup_while_auto_pending(self._LOCK_BOX)
                clicked = self.ocr_and_click(['挑战'], 0.5, box=self.box_of_screen(*self._CHALLENGE_BOX))
                if clicked:
                    self.log_info("已点击「挑战」")
                else:
                    self.log_warning(f"「{self._boss}」的详情页上没找到「挑战」")
            if clicked and self._boss_daily_cap_toast():
                capped += 1
                owner = getattr(self, '_app', None)
                (owner if owner is not None else self)._area_boss_capped_day = self._game_day()
                self.log_info(f"今天能挑战的鬼王已经用完（「{self._boss}」被拒），今日地域鬼王完成")
                self._boss = None
                self._close_detail()
                break
            state = self.prepare_battle(first_battle=first)
            if state is None:
                # 点了「挑战」没开战：还停在详情页 = 这只鬼王现在打不了，换下一只；停在别的页面 = 出了岔子
                if self._detail_open():
                    self.log_warning(f"点「{self._boss}」的「挑战」后没有开战，换下一只")
                    self._skip_boss()
                    stalled += 1
                    if stalled >= self.MAX_STALLS:
                        break
                    continue
                self.log_warning("点了「挑战」后既没开战也不在鬼王详情页")
                self.snapshot("鬼王挑战-未开战")
                return False

            res = self.Find_finish(self.BattleTime)
            if res == 2:
                self.log_warning("战斗失败！！")
                return False
            elif res == 3:
                self.log_warning("战斗超时！！")
                return False

            # 胜利后收尾：胜利 → 奖励掉落 → 回详情页；「开启礼包」日常弹窗（部分账号有）
            # 顺手关掉。红叉模板和详情页自己的「✕」太像（三张无弹窗详情帧都命中它），
            # 没弹窗时会把它误当弹窗点掉，面板一关奖励就没得领——点完确认详情页还开着，
            # 被误关就回列表重开这只鬼王
            self._leave_share_page()
            self.wait_click_feature('Daily_New_Cancel', threshold=0.7,
                                    box=self.B('Daily_New_Cancel'),
                                    raise_if_not_found=False, time_out=2, after_sleep=1)
            if not self._detail_open():
                self._reopen_boss_for_claim(self._boss)
            if self._detail_open():
                # 胜利回到详情页：底部亮着的达摩是这只鬼王的挑战奖励，打赢后游戏过一会儿
                # 才把它亮出来（实机：打完等 4 秒没亮，稍后重进详情页就是亮的），等它亮了
                # 领掉再换下一只
                self._claim_chests(self._boss, wait=self._CHEST_LIT_WAIT)
            self.log_info(f"第 {self.count} 次战斗结束 总共{self._attack_total_text} 第 {self.trigger_count} 次战斗")
            self.count += 1
            self.trigger_count += 1
            self._boss_tried.add(self._boss)
            self._remember_fought(self._boss)
            self._boss = None
        # 一场没打成、全是点了不开战：按失败收尾；要打「极」难度却一只都没打成（没解锁，或切不过去），同样算失败；
        # 其余情况（打过，或被上限提示拒了，或没有可打的）都算完成
        if self.count == 1 and self._ultra_skipped and self._ultra_wanted():
            self.log_warning("悬赏奖励还没领，但没有能打「极」难度的悬赏鬼王" if self._bounty_ultra_pending()
                             else "难度选了「极」，但没有能打「极」难度的鬼王")
            return False
        return self.count > 1 or bool(capped) or not stalled
