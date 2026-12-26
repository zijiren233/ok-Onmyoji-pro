"""式神碎片：到探索地图翻到目标章节，进「式神碎片」页签挑战指定式神，每场消耗挑战券。"""
import re

from src.task_settings import configure_preset_settings, order_settings
from src.tasks.BuffBattleTask import BuffBattleTask
from src.tasks.mixins.shard_page import CHAPTER_RE, ShardPageMixin, chapter_number

_MAP_TAB_RE = re.compile(r'^主线$')


class ShardChallengeTask(ShardPageMixin, BuffBattleTask):
    README = """## 式神碎片
用挑战券打的式神挑战。探索地图右侧的章节列表默认停在最后一章，任务往上翻到目标章节（式神挑战只在
第 1~18 章的章节里），进章节后点左栏「式神碎片」页签，右侧列表按「第几个」选中要打的式神，每场
「挑战」消耗挑战券。
## 选择目标
- 「式神名」：从表里选式神，章节和位置由任务查表（目前只有镰鼬：第十八章第 3 个）。
- 「自定义章节」：自己填章节和这一章里排第几个。两种方式只是填法不同，打起来一样。
  式神挑战只在第 1~18 章开放，填了没有「式神碎片」页签的章节，进章节后按失败结束。
## 挑战与收尾
- 选中的式神还没发现（列表里写着「未发现」）打不了，按未完成结束：完成本章普通/困难关卡有几率发现。
- 挑战券在探索地图和挑战页顶上都看得到，不够一场就直接退出，按已完成场次收尾。
- 开启预设换队时，开打前在挑战页底部「队伍预设」面板按队伍名换队（队伍和御魂一起换），换队失败
  结束任务；队伍名留空按当前阵容打。
- 场数、时限、战败与超时的口径与其他战斗任务相同。"""
    FLOW_CHART = [
        ("start", "启动：战斗-式神碎片"),
        ("step", "回主页，按设置开加成，进探索地图"),
        ("dec", "挑战券够打一场吗?", [
            ("够", [
                ("step", "右侧章节列表默认停在最后一章，往上翻到目标章节，点进去",
                 "目标被列表边沿截住一半时继续翻，翻过了就往回翻"),
                ("step", "点左栏「式神碎片」页签", "进章节默认停在探索页签；这一章没有这个页签就结束任务"),
                ("step", "点右侧列表里排第几个的那一个", "左侧竖条的序号（式神名模式还看名字）要对得上"),
                ("dec", "这个式神发现了吗?", [
                    ("没有", [("end", "列表里写着「未发现」：写明原因，按未完成结束")]),
                    ("发现了", [
                        ("dec", "开启预设换队?", [
                            ("是", [("step", "底部「队伍预设」面板按队伍名选队 →「出战」", "换队失败结束任务")]),
                            ("否", [("note", "按当前阵容打")]),
                        ]),
                        ("loop", "逐场挑战（挑战次数 / 挑战时限）", [
                            ("dec", "挑战券够一场吗?", [
                                ("不够", [("end", "写明剩余挑战券，按已完成场次收尾")]),
                                ("够", [
                                    ("step", "锁阵容，点「挑战」", "每场消耗挑战券"),
                                    ("step", "等结算：战败、超时结束任务"),
                                    ("step", "战后回到挑战页",
                                     "落在章节页就再点「式神碎片」，落在地图就再进章节"),
                                ]),
                            ]),
                        ]),
                    ]),
                ]),
            ]),
            ("不够", [("end", "写明剩余挑战券，收工")]),
        ]),
        ("step", "返回主页"),
        ("end", "结束"),
    ]

    # 式神名 → (章节, 这一章「式神碎片」列表里排第几个)
    SHIKIGAMI = {"镰鼬": (18, 3)}
    MODE_NAME, MODE_CUSTOM = "式神名", "自定义章节"
    MAX_CHAPTER = 28      # 探索地图目前排在最后的章节
    MAX_INDEX = 3         # 一章的式神挑战最多三个

    MAP_TAB_BOX = (0.82, 0.22, 0.99, 0.29)       # 探索地图右侧列表顶上的「主线 / 玩法」页签
    MAP_TICKET_BOX = (0.44, 0.01, 0.50, 0.075)   # 探索地图页首的挑战券余量（与章节页不在同一格）
    LIST_BOX = (0.82, 0.285, 0.99, 0.775)        # 章节列表的可视区：页签以下到列表底
    LIST_X = 0.905                                # 在列表里拖动、点章节名的横向位置
    LIST_CARD_PITCH = 0.147                       # 相邻两章卡片的间距
    LIST_DRAG = (0.34, 0.70)                      # 一次拖动手指的起止：从 0.34 往下拖看更早的章节，反过来拖看更晚的
    LIST_MAX_TRAVEL = 0.36
    LIST_ROUNDS = 20      # 一次最多拖 0.36、一张卡 0.147：从第二十八章翻到第一章至少要十二次，留出余量
    LANDING_WAIT = 10                             # 战后等画面停到某一页的时间

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "战斗-式神碎片"
        self.description = "用挑战券打式神挑战：翻到目标章节，在「式神碎片」里选式神逐场挑战"
        self.default_config.update({
            "Target Mode": self.MODE_NAME,
            "Shikigami": next(iter(self.SHIKIGAMI)),
            "Chapter": 18,
            "Index": 3,
            "Preset Enable": False,
            "Team Name": "",
            "Group Name": "",
        })
        self.config_description.update({
            "Target Mode": "选择目标的方式：「式神名」从表里选式神，章节和位置由任务查表；「自定义章节」自己填章节"
                           "和这一章里排第几个。两种方式只是填法不同，打起来一样",
            "Shikigami": "要挑战的式神：表里记着它在哪一章排第几个（镰鼬：第十八章第 3 个）",
            "Chapter": "目标章节（1~28）：式神挑战只在第 1~18 章的章节里，别的章节没有「式神碎片」页签",
            "Index": "目标在这一章「式神碎片」列表里排第几个（右侧列表从上往下数，1~3）",
            "Preset Enable": "预设换队：开启后开打前在挑战页底部「队伍预设」面板按「队伍名」选队并出战"
                             "（队伍和御魂一起换），换队失败结束任务；未开启或队伍名留空按当前阵容打",
            "Team Name": "要应用的队伍预设名称（游戏内「队伍预设」里的名字）；留空跳过换队，按当前阵容打",
            "Group Name": "队伍预设分组名（可选）：先定位到该分组再找队伍，留空在当前分组里直接找",
        })
        self.config_type.update({
            "Target Mode": {
                "type": "drop_down",
                "options": [self.MODE_NAME, self.MODE_CUSTOM],
                "sub_configs": {self.MODE_NAME: ["Shikigami"], self.MODE_CUSTOM: ["Chapter", "Index"]},
            },
            "Shikigami": {"type": "drop_down", "options": list(self.SHIKIGAMI)},
            "Chapter": {"min": 1, "max": self.MAX_CHAPTER},
            "Index": {"min": 1, "max": self.MAX_INDEX},
        })
        configure_preset_settings(self.config_type)
        order_settings(self.default_config,
                       "Target Mode", "Shikigami", "Chapter", "Index",
                       "AttackNumber", "Time Limit", "BattleTime", "Green Enable", "翻页上限",
                       "Evidence Shots", "Buff Enable",
                       "Preset Enable", "Team Name", "Group Name",
                       "Humanize Enable", "Humanize Min", "Humanize Max")

    SUMMARY_TITLE = "式神碎片小结"

    def _run_impl(self):
        self.in_home_and_back()
        self.count = 1
        # 加成只在主页开；实例跨轮复用时上一轮收尾已关加成，这里复位提前开启标记
        self._buff_early_done = False
        self._open_buff_early()
        try:
            target = self._target()
            if target is None:
                return False
            chapter, index, name = target
            if not self.into_explore():
                self.log_warning("未进入探索地图", screenshot=True)
                return False
            tickets = self._map_tickets()
            if tickets is not None and tickets < 1:
                self.log_info(f"探索地图上挑战券只剩 {tickets} 张，不够打一场，收工")
                return True
            reached = self._reach_shard_page(chapter, index, name)
            if reached is False:
                return False
            if reached == 'undiscovered':
                self.log_warning(f"{self._describe(chapter, index, name)}还没发现，打不了（完成本章普通/困难关卡"
                                 "有几率发现），按未完成结束", screenshot=True)
                return False
            return self._battle(chapter, index, name)
        finally:
            self._back_home_after_task()

    @staticmethod
    def _describe(chapter, index, name):
        return f"第{chapter}章第{index}个" + (f"「{name}」" if name else "")

    def _target(self):
        """按选择方式定下 (章节, 第几个, 式神名或 None)；设置填错时写明原因返回 None。"""
        if self.config.get("Target Mode") == self.MODE_NAME:
            name = str(self.config.get("Shikigami") or "")
            if name not in self.SHIKIGAMI:
                self.log_warning(f"式神名表里没有「{name}」")
                return None
            chapter, index = self.SHIKIGAMI[name]
            self.log_info(f"目标：「{name}」，第{chapter}章第{index}个")
            return chapter, index, name
        chapter = int(self._num_config("Chapter", 0))
        index = int(self._num_config("Index", 0))
        if not 1 <= chapter <= self.MAX_CHAPTER or not 1 <= index <= self.MAX_INDEX:
            self.log_warning(f"章节要填 1~{self.MAX_CHAPTER}、第几个要填 1~{self.MAX_INDEX}"
                             f"（现在填的是第{chapter}章第{index}个）")
            return None
        self.log_info(f"目标：第{chapter}章第{index}个")
        return chapter, index, None

    # ---------- 探索地图：章节列表 ----------
    def _map_tickets(self, frame=None):
        """探索地图页首的挑战券余量；读不到返回 None。"""
        hits = self.ocr(box=self.box_of_screen(*self.MAP_TICKET_BOX), frame=frame) or []
        return self._first_int(' '.join(hit.name for hit in hits))

    def _on_map(self):
        return bool(self.ocr(match=_MAP_TAB_RE, box=self.box_of_screen(*self.MAP_TAB_BOX)))

    def _visible_chapters(self):
        """右侧章节列表里完整露出的章节：[(序号, 标题框)] 按上下次序。被可视区上沿或下沿
        截断的不算——半截标题点不可靠。"""
        height = self.frame.shape[0]
        top, bottom = self.LIST_BOX[1] * height, self.LIST_BOX[3] * height
        hits = self.ocr(match=CHAPTER_RE, box=self.box_of_screen(*self.LIST_BOX)) or []
        found = [(chapter_number(hit.name), hit) for hit in hits]
        return sorted((item for item in found if item[0] and top <= item[1].y
                       and item[1].y + item[1].height <= bottom), key=lambda item: item[1].y)

    def _scroll_to_chapter(self, chapter):
        """在探索地图右侧的章节列表里翻到目标章节，返回它的标题框；翻不到返回 None。
        列表默认停在最后一章，要看更早的章节就把手指往下拖。每拖一次重读一遍列表，按目标
        离看得见的章节有多远决定下一次拖多远；拖完列表没动就再试一次，还不动按找不到处理。"""
        seen = None
        stuck = 0
        fixed = False
        for _ in range(self.LIST_ROUNDS):
            visible = self._visible_chapters()
            hit = next((box for number, box in visible if number == chapter), None)
            if hit is not None:
                return hit
            if not visible:
                # 一个章节名都读不到：列表收起了，或者停在「玩法」页签——各试一次
                if fixed or not self._show_chapter_list():
                    return None
                fixed = True
                continue
            marks = tuple((number, round(box.y / self.frame.shape[0], 3)) for number, box in visible)
            stuck = stuck + 1 if marks == seen else 0
            if stuck >= 2:
                self.log_warning("章节列表拖不动了", screenshot=True)
                return None
            seen = marks
            numbers = [number for number, _ in visible]
            self.log_info(f"章节列表看得见第 {numbers[0]}~{numbers[-1]} 章，继续翻")
            self._drag_list(earlier=chapter < min(numbers), gap=min(abs(n - chapter) for n in numbers))
        self.log_warning(f"章节列表翻了 {self.LIST_ROUNDS} 次也没见到第{chapter}章", screenshot=True)
        return None

    def _drag_list(self, *, earlier, gap):
        """在章节列表里拖一次：earlier 为真看更早的章节（手指往下拖），否则看更晚的。
        离目标越近拖得越短，免得一下子翻过头。"""
        travel = min(self.LIST_MAX_TRAVEL, max(0.12, 0.6 * self.LIST_CARD_PITCH * gap))
        start, end = (self.LIST_DRAG[0], self.LIST_DRAG[0] + travel) if earlier \
            else (self.LIST_DRAG[1], self.LIST_DRAG[1] - travel)
        self._swipe(self.LIST_X, start, self.LIST_X, end, 0.6)
        self.sleep(0.9)

    def _show_chapter_list(self):
        """章节列表一个章节名都读不到时试一下：列表收起了就点「展开」；在地图上就点「主线」
        页签（停在「玩法」时列表里不是章节名）。要点的没找到返回 False。"""
        if not self._on_map():
            return self.wait_click_ocr(match=re.compile('^展开$'), box=self.box_of_screen(0.80, 0.14, 1.0, 1.0),
                                       raise_if_not_found=False, time_out=1, after_sleep=1)
        return self.wait_click_ocr(match=_MAP_TAB_RE, box=self.box_of_screen(*self.MAP_TAB_BOX),
                                   raise_if_not_found=False, time_out=1, after_sleep=1)

    def _enter_chapter(self, chapter):
        """从探索地图进目标章节：翻到它、点章节名，以页首的章节名确认进了。"""
        if self._scroll_to_chapter(chapter) is None:
            self.log_warning(f"探索地图右侧的章节列表里找不到第{chapter}章", screenshot=True)
            return False

        def click_title():
            hit = next((box for number, box in self._visible_chapters() if number == chapter), None)
            if hit is not None:
                self.click_box(hit, after_sleep=1)

        if not self.click_entry_confirm(click_title, lambda: self.shard_chapter() == chapter,
                                        window=4, attempts=3):
            self.log_warning(f"点了第{chapter}章却没进到章节页", screenshot=True)
            return False
        self.log_info(f"进入第{chapter}章")
        return True

    # ---------- 挑战页 ----------
    def _select(self, index, name):
        """选中目标式神。返回 True 已选中、False 核对不上、'undiscovered' 还没发现。"""
        return self.select_shard_row(index, name)

    def _reach_shard_page(self, chapter, index, name):
        """从探索地图进章节、切到「式神碎片」页签、选中目标式神。返回 True 已就位，
        False 进不去或核对不上，'undiscovered' 目标还没发现。"""
        if not self._enter_chapter(chapter):
            return False
        if not self.open_shard_tab():
            self.log_warning("这一章没有「式神碎片」页签，或点了没反应（式神挑战只在部分章节开放）",
                             screenshot=True)
            return False
        return self._select(index, name)

    def _wait_landing(self):
        """战后等画面停到挑战页、章节页或探索地图，返回 'shard' / 'chapter' / 'map'；
        都不是返回 None。"""
        def where():
            if self.shard_challenge_button():
                return 'shard'
            if self.shard_chapter() is not None:
                return 'chapter'
            if self._on_map():
                return 'map'
            return None

        return self.wait_until(where, time_out=self.LANDING_WAIT, settle_time=0,
                               raise_if_not_found=False, post_action=lambda: self.sleep(0.5)) or None

    def _return_to_shard_page(self, chapter, index, name, landing):
        """战后落在了章节页或探索地图：从落点回到挑战页并选中目标；落点不明就回主页重走一遍。"""
        if landing == 'chapter':
            reached = self.open_shard_tab() and self._select(index, name)
            if not reached:
                self.log_warning("战后回到的章节页上切不回「式神碎片」页签，或选不中目标式神", screenshot=True)
        elif landing == 'map':
            reached = self._reach_shard_page(chapter, index, name)
        else:
            self.log_warning("战后没回到挑战页、章节页或探索地图，回主页重进", screenshot=True)
            if not self.Back_Home() or not self.into_explore():
                return False
            reached = self._reach_shard_page(chapter, index, name)
        return reached is True

    def _battle(self, chapter, index, name):
        """已在挑战页选中目标：按次数/时限逐场挑战。挑战券不够、体力不足按已完成场次收尾。
        打完最后一场就直接收尾，不再回挑战页。"""
        if self.shard_preset_swap() is False:
            self.log_warning("挑战页换队失败，结束任务")
            return False
        self._time_up()            # 记下挑战时限的起点和次数预算（首拍恒为没到点）
        while True:
            if self._stamina_recent():
                return self._stamina_quit("式神碎片")
            tickets = self.shard_tickets()
            cost = self.shard_cost()
            if tickets is not None and tickets < cost:
                self.log_info(f"挑战券只剩 {tickets} 张，不够再打一场（每场 {cost} 张），收工")
                return True
            if self._select(index, name) is not True:
                return False
            if self.start_shard_battle() is None:
                return False
            self.log_info(f"第 {self.count} 场开打")
            res = self.Find_finish(self.BattleTime)
            if res == 2:
                self.log_warning("战斗失败！！")
                return False
            elif res == 3:
                self.log_warning("战斗超时！！")
                return False
            self.count += 1
            self.trigger_count += 1
            self._grind_rest("式神碎片")
            if not self._another_round():
                break
            landing = self._wait_landing()
            if landing != 'shard' and not self._return_to_shard_page(chapter, index, name, landing):
                return False
        return True

    def _another_round(self):
        """打完一场后还要不要再来一场：次数没打满、挑战时限没到。"""
        return (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up()
