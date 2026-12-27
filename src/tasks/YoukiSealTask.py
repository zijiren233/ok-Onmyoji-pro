"""妖气封印：组队大厅里只能自动匹配（「创建队伍」是灰的），匹配进队后跟着房主开战，接任房主就自己开。"""
from src.task_settings import order_settings
from src.tasks.BaseTeamDungeonTask import BaseTeamDungeonTask
from src.tasks.mixins.matched_room import MatchedRoomBattleMixin
from src.tasks.mixins.team_hub import TeamHubNavigator


class YoukiSealTask(TeamHubNavigator, MatchedRoomBattleMixin, BaseTeamDungeonTask):
    SUMMARY_TITLE = "妖气封印小结"
    TEAM_SESSION = True
    HUB_ITEM = "妖气封印"
    # 大厅「妖气封印」的二级列（「全部」之后）：一屏放不下，选后几只要往下翻
    BOSSES = ("跳跳哥哥", "椒图", "骨女", "饿鬼", "二口女", "海坊主", "鬼使黑", "小松丸", "日和坊")
    PRESET_PAGE_NAME = "妖气封印"
    PREP_PRESET_SWAP = True         # 战斗准备页左下有「预设」面板：每轮任务的首场在那里换出战式神
    # 协战房间没人开战时到点自动开始（顶部横幅「01分47秒后自动开始」）：在房里最多等一个房间寿命，
    # 房主挂着不动的房间等到头也一定会开战
    MATCH_MEMBER_ROOM_WAIT = 336
    MATCH_ROOM_READY_WAIT = 336
    ROOM_DEPART_WAIT = 8            # 房间消失后分辨「已经开战」与「散房」的观察窗（房间→准备页的加载转场）
    ALONE_START_DELAY = 8           # 接任房主后房里只剩自己：挑战键能点也不立刻开，先给回房的队友留这么久
    MATCH_ATTEMPTS = 3              # 排队超时就取消再排，连着这么多次没排到才结束任务
    SUB_COL_SWIPE = (0.39, 0.74, 0.39, 0.29)     # 二级列往上翻一页：约四项，和上一屏留有重叠
    SUB_MAX_SWIPES = 4
    _match_cancelled = False        # 这一次匹配是不是排队超时、而且横幅确认取消了（重试据此决定再排一次）

    README = """## 妖气封印
在组队大厅的「妖气封印」里选一个妖灵，用「自动匹配」加入队伍（这个玩法不能创建队伍）。匹配进队后是队员，
跟着房主开战；房主中途退出时本方接任房主，能开战就开战。每场消耗 3 点体力。
## 匹配和连战
- 「匹配等待上限」默认 120 秒。排队超时会取消匹配再排（取消的时候刚好匹配成功的照常进房），连续 3 次没排到才结束任务；
  挑战时限到了不再排。排队中手动停止任务会先取消匹配再回庭院。
- 进房后等房主开战。房主一直不开时，游戏会在房间倒计时结束后自动开战，所以房里最多等一个房间的时间；
  实在没开战就退房重新匹配，连续三间房都没能开战就结束任务。
- 接任房主后：挑战键能点就开战。房里还有上一场的队友时先等他们都回房（最多 30 秒）；只剩自己也不干等，
  过几秒就独自开战。
- 跟着房主打了一场、打完房间散了，先等房主的重新邀请（20 秒内），邀请条上写的是所选妖灵才接，接到就回同一个队
  接着打，等不到再重新匹配——回主页、进大厅、排队的路上房主才邀请的也同样接回房，不必非得匹配进别的队。
  房主手快、接到时战已经开了的，人会直接落在战斗准备页（还没点准备），任务在那里点「准备」跟上。
## 阵容
- 开启预设并填写队伍名后，任务先在式神录应用御魂，每轮任务的首场再在战斗准备页左下「预设」面板换成同一
  队伍的出战式神，之后一直沿用。队伍名留空时沿用当前阵容；换队失败直接结束任务。"""
    FLOW_CHART = [
        ("start", "在庭院开启加成，按设置应用御魂"),
        ("step", "组队大厅选「妖气封印」和妖灵，点击「自动匹配」", "这个玩法不能创建队伍"),
        ("step", "等待匹配进房", "排队超时：取消后再排（取消时刚好匹配上就照常进房），连续三次没排到或时限到了结束任务"),
        ("loop", "按次数和时限连战", [
            ("dec", "右下有「挑战」键（本方是房主）?", [
                ("有", [("step", "挑战键能点就开战", "上一场的队友没回房先等一等；只剩自己过几秒就独自开战")]),
                ("没有", [("step", "等房主开战或房间到点自动开始")]),
            ]),
            ("note", "首场进战斗准备页后，在左下「预设」面板换成指定队伍的出战式神，之后一直沿用"),
            ("step", "点「准备」，开启自动战斗，结算后记录已完成场次"),
            ("dec", "打完还在原来的队里?", [
                ("在", [("step", "留在房间接着打下一场")]),
                ("不在", [("step", "等房主的重新邀请（20 秒内），接到就回房续打",
                           "等不到 → 重新匹配，路上见到房主的邀请就直接接回房；接到时房主已开战 → 在准备页点「准备」跟上")]),
            ]),
        ]),
        ("end", "达到目标、时限或体力不足时退队回庭院"),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "战斗-妖气封印"
        self.description = "在组队大厅选一个妖灵，自动匹配妖气封印队伍并连续挑战。"
        self._drop_config_keys("UserStatus", "Friend 1", "Friend 1 Tab", "Friend 2", "Friend 2 Tab",
                               "FindMode", "Team Wait", "Default Invite",
                               "Humanize Min", "Humanize Max", "Humanize Enable")
        self.default_config.update({
            "Seal Boss": "日和坊",
            "Match Wait": 120,
            # 每场 3 点体力：默认先打 10 场，按自己的体力和需要改
            "AttackNumber": 10,
        })
        self.config_description.update({
            "Seal Boss": "要挑战的封印妖灵：大厅里选「全部」时没有「自动匹配」，只能选具体的一只；"
                         "打完后也只接这一只的重新邀请",
            "Match Wait": f"匹配等待上限（秒）：点「自动匹配」后等待进房的时间，超时取消匹配再排，"
                          f"连续 {self.MATCH_ATTEMPTS} 次没排到结束任务",
            "AttackNumber": "挑战次数：打满即结束，每场消耗 3 点体力；填 0 或留空表示不限场数，按体力和时限收尾",
            # 两段式预设：式神录套御魂 + 准备页换出战式神（与经验/金币妖怪同一个面板）
            "Preset Enable": "预设换队：开启后两段式应用「队伍名」预设——任务开始先在式神录套御魂，"
                             "每轮任务的首场再在战斗准备页左下「预设」面板换成同一队伍的出战式神"
                             "（点出战无提示直接关闭）；任一步失败直接结束任务，不拿当前阵容硬打",
            "Team Name": "要应用的式神录预设名称（预设列表里的队伍名字，御魂与出战式神都按它应用）；"
                         "留空跳过换队，按当前配置战斗",
            "Group Name": "队伍预设分组名（可选）：式神录套御魂与战斗准备页预设面板都先定位到该分组"
                          "再找队伍，留空在当前分组里直接找",
        })
        self.config_type.update({
            "Seal Boss": {"type": "drop_down", "options": list(self.BOSSES)},
            "Match Wait": {"min": 30, "max": 600},
        })
        # 显示顺序：妖灵/匹配等待/场数/时限 → 战斗/加成参数 → 留证 → 预设御魂
        order_settings(self.default_config,
                       "Seal Boss", "Match Wait", "AttackNumber", "Time Limit",
                       "BattleTime", "Green Enable", "Evidence Shots", "Buff Enable",
                       "Preset Enable", "Team Name", "Group Name", "翻页上限")

    # ---------- 任务入口 ----------

    def _run_dungeon(self):
        self._open_buff_logged()
        if self.config.get("Preset Enable") and not self._apply_preset_souls():
            return False
        return bool(self._matched_room_battle(match=self._match_seal_room))

    def _match_seal_room(self):
        """大厅选「妖气封印」和妖灵后自动匹配，确认进房或已开战返回 True。排队超时且横幅确认取消了
        的那一次再排，连着 MATCH_ATTEMPTS 次没排到才返回 False；别的失败（大厅进不去、选不中、
        横幅没出现、取消后横幅还在）、挑战时限到了都直接 False。"""
        for attempt in range(self.MATCH_ATTEMPTS):
            self._match_cancelled = False
            if self.auto_match(self.HUB_ITEM, self.config["Seal Boss"], wait=self.config.get("Match Wait")):
                return True
            if not self._match_cancelled or self._time_up():
                return False
            if attempt < self.MATCH_ATTEMPTS - 1:
                self.log_info(f"排队超时，第 {attempt + 2} 次自动匹配")
        return False

    def _cancel_match(self):
        """排队超时、或挑战时限到了而横幅还挂着时走到这里。横幅确认消失了才算取消成功，记在
        _match_cancelled 上，重试据此决定再排一次；点了 X 横幅还在的不重排（匹配可能还在后台
        进行，再点「自动匹配」会打架），按失败收尾。取消的路上匹配成功的照基类返回 True。"""
        matched = super()._cancel_match()
        self._match_cancelled = self._match_cancel_confirmed
        return matched

    # ---------- 大厅二级列选妖灵 ----------

    def select_target(self, item, sub_item=None):
        """选中大厅主项后，在妖气封印的二级列里翻着找妖灵（列比一屏长）。大厅记着上一次的选择：
        主项已经选中基类就不再点它（二级列开着时一点就收起），妖灵已经是目标则一下都不点。"""
        if not super().select_target(item):
            return False
        return self._select_seal_boss(sub_item) if sub_item else True

    def _select_seal_boss(self, boss):
        """二级列自上而下找妖灵，点中后以标题（「妖气封印 妖灵名」）复核。大厅记着上一次选的
        妖灵：标题已经是这一只就不用动，二级列开着关着都不管。否则二级列没开就点主项展开，
        先翻回顶，找不到再一页页往下翻，翻到底还没有就失败留证。"""
        if self._target_confirmed(self.HUB_ITEM, boss):
            return True
        if not self._submenu_open():
            hit = self._find_column_item(self.HUB_ITEM, self.LEFT_COL_BOX)
            if not hit:
                return False
            self.click_box(hit, after_sleep=0.8)       # 收起态点主项会展开二级列
            if not self._submenu_open():
                self.snapshot('组队大厅-妖气封印二级列没有展开')
                return False
        self._sub_column_to_top()
        for _ in range(self.SUB_MAX_SWIPES):
            if self._click_sub_item(boss):
                for _ in range(3):
                    if self._target_confirmed(self.HUB_ITEM, boss):
                        return True
                    self.sleep(0.4)
            if not self._scroll_sub_column(up=False):
                break
        self.snapshot(f'组队大厅-选不中妖灵{boss}')
        return False

    def _sub_column_to_top(self):
        """二级列翻回顶：首项「全部」在列里就不动；不在就一页页往回拉，拉到「全部」出现或列不再变化为止。"""
        for _ in range(self.SUB_MAX_SWIPES):
            if self._find_column_item('全部', self.SUB_COL_BOX):
                return
            if not self._scroll_sub_column(up=True):
                return

    def _scroll_sub_column(self, *, up):
        """二级列翻一页，返回列内容有没有变化（没变=到顶或到底）。"""
        before = self._column_signature(self.SUB_COL_BOX)
        x0, y0, x1, y1 = self.SUB_COL_SWIPE
        self._swipe(x0, y1 if up else y0, x1, y0 if up else y1, 0.5)
        self.sleep(0.6)
        return self._column_signature(self.SUB_COL_BOX) != before

    # ---------- 协战房间 ----------

    def _room_departed(self):
        """妖气封印的房间没人开战时到点自动开始：房间没了先看是不是已经进了准备页、战斗或结算，
        是就按已开战接着打；都不是才按散房。"""
        return self.wait_until(self._match_fight_page, time_out=self.ROOM_DEPART_WAIT, settle_time=0,
                               raise_if_not_found=False, post_action=lambda: self.sleep(0.3)) or 'disbanded'

    def room_challenge_ready(self, waited=0.0):
        """妖气封印房：挑战键是金键就能开。房里有队友时照基类等上一场一起打的都回房；接任房主后
        房里只剩自己也不干等自动开始，过一小会儿就独自开战。"""
        hit = self.room_challenge_button()
        if not hit:
            return None
        if self.room_teammate_count():
            return super().room_challenge_ready(waited)
        return hit if waited >= self.ALONE_START_DELAY else None

    def _reinvite_target(self):
        """只接所选妖灵的重新邀请：邀请条上写的是妖灵名（如「日和坊」），不是「妖气封印」。"""
        return self.config["Seal Boss"]
