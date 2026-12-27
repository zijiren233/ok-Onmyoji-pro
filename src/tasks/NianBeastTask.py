"""从组队大厅匹配年兽队伍并完成挑战。"""
from src.task_settings import order_settings
from src.tasks.BaseTeamDungeonTask import BaseTeamDungeonTask
from src.tasks.mixins.matched_room import MatchedRoomBattleMixin
from src.tasks.mixins.team_hub import TeamHubNavigator
from src.tasks.mixins.youkai_card import YoukaiCardMixin
from src.tasks.youkai_guide import attempts_description


class NianBeastTask(YoukaiCardMixin, TeamHubNavigator, MatchedRoomBattleMixin, BaseTeamDungeonTask):
    SUMMARY_TITLE = "年兽小结"
    TEAM_SESSION = True

    README = """## 年兽
任务在组队大厅选择「年兽」，使用「自动匹配」加入队伍。默认挑战 2 场。
## 匹配和阵容
- 「匹配等待上限」默认 120 秒。等待超时会取消匹配（取消的时候刚好匹配成功的照常进房），房主未开战或房间解散时会重新匹配；
  排队中手动停止任务会先取消匹配再回庭院。
  一场打完房间散了，先等房主重新邀请（20 秒内），接到就回同一个队接着打，等不到再重新匹配——
  回主页、进大厅、排队的路上房主才邀请的也同样接回房，不必非得匹配进别的队。
  接到时房主已经开战的，人会直接落在战斗准备页，任务在那里点「准备」跟上。
- 进房时是队员、等人途中房主走了，本方接任房主：房里还有队友就点「挑战」替全场开战；房里只剩自己、
  空房的「挑战」点不了、房间又是不公开的（没人进得来），连等 8 秒就退房重新匹配。
  房主不开打、房间解散、接任后没人来，退房重配连续三间房都没能开战就结束任务。
- 开启预设并填写队伍名后，任务先在式神录应用御魂。队伍名留空时使用当前配置。"""
    FLOW_CHART = [
        ("start", "在庭院开启加成，按设置应用御魂"),
        ("step", "组队大厅选择「年兽」，检查次数后点击「自动匹配」"),
        ("step", "进入协战房间，等待开战", "本方是队员就等房主开战；等人途中房主走了本方接任，房里有队友就点「挑战」开战"),
        ("step", "没能开战的房间退房重新匹配", "接任后房里没人、房间不公开，连等 8 秒就退房；连续三间房没能开战 → 结束任务"),
        ("loop", "按次数和时限连战", [
            ("step", "开启自动战斗，结算后记录已完成场次"),
            ("step", "房间解散后重新匹配", "解散后先等房主重新邀请，接到就回房续打；等不到再匹配，路上见到房主的邀请就直接接回房；接到时房主已开战，在准备页点「准备」跟上"),
        ]),
        ("end", "达到目标、次数用完或体力不足时返回庭院"),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-年兽"
        self.description = "在组队大厅自动匹配年兽队伍并连续挑战。"
        self._drop_config_keys("UserStatus", "Friend 1", "Friend 1 Tab", "Friend 2", "Friend 2 Tab",
                               "FindMode", "Team Wait", "Default Invite",
                               "Humanize Min", "Humanize Max", "Humanize Enable")
        self.default_config.update({
            "Match Wait": 120,
            # 年兽每日可挑战 2 次（0 点/12 点各恢复 1 次）——默认打满
            "AttackNumber": 2,
        })
        self.config_description.update({
            "Match Wait": "匹配等待上限（秒）：点「自动匹配」后等待进房的时间，"
                          "超时自动点匹配横幅 X 取消并结束任务",
            "AttackNumber": attempts_description(),
            # 无单人模式：基类预设描述里「单人进副本选层页换队」分支不适用，覆写为本任务口径
            "Preset Enable": "预设御魂：任务开始时按「队伍名」于式神录应用御魂"
                             "（组队房间内没有换队入口，只套御魂不换出战式神），应用失败即结束任务",
            "Team Name": "要应用的式神录预设名称（预设列表里的队伍名字）；留空跳过御魂应用，按当前配置战斗",
            # A 类口径：分组定位消费在式神录（BaseBattleTask._apply_preset_souls），
            # 覆写基类 B 类「队伍预设分组名」措辞
            "Group Name": "队伍预设分组名（可选）：式神录应用御魂先定位到该分组再找队伍，"
                          "留空在当前分组里直接找",
        })
        self.config_type.update({
            "Match Wait": {"min": 30, "max": 600},
        })
        # 显示顺序：匹配等待/场数/时限 → 战斗/加成参数 → 留证 → 预设御魂
        order_settings(self.default_config,
                       "Match Wait", "AttackNumber", "Time Limit",
                       "BattleTime", "Green Enable", "Evidence Shots", "Buff Enable",
                       "Preset Enable", "Team Name", "Group Name", "翻页上限")

    # ---------- 任务入口 ----------

    def _run_impl(self):
        self.in_home_and_back()
        self._open_buff_logged()
        if self.config.get("Preset Enable") and not self._apply_preset_souls():
            return False
        return bool(self._matched_room_battle(
            match=lambda: self.auto_match("年兽", wait=self.config.get("Match Wait"),
                                          on_selected=lambda: self._hub_badge_veto("年兽"))))

    def _reinvite_target(self):
        """只接年兽的重新邀请。"""
        return "年兽"

