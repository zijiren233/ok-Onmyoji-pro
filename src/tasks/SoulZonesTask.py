import re

from src.task_settings import order_settings, show_when
from src.tasks.BaseTeamDungeonTask import BaseTeamDungeonTask
from src.tasks.mixins.matched_room import MatchedRoomBattleMixin
from src.tasks.mixins.soul_page_solo import SoulPageSoloMixin
from src.tasks.mixins.team_hub import TeamHubNavigator


class SoulZonesTask(TeamHubNavigator, SoulPageSoloMixin, MatchedRoomBattleMixin, BaseTeamDungeonTask):
    """八岐大蛇的选层与组队；进御魂页、单人挑战与宝藏结算走 SoulPageSoloMixin，
    自动匹配的进房、开战与重配走 MatchedRoomBattleMixin（石距/年兽同款）。"""
    SUMMARY_TITLE = "御魂小结"
    MATCH_WAIT_SECONDS = 120
    TEAM_ROLES = ("队长", "自动匹配", "队员", "单人")
    # 自动匹配进房可能是队员也可能是房主：首场后的默认接受与默认邀请都会遇到，只来其一
    DEFAULT_INVITE_ROLES = ("队长", "自动匹配", "队员")
    ZONE_TEAMS = {"悲鸣": "Moans Team", "神罚": "Judgement Team", "虚无": "Nothingness Team"}

    README = """## 八岐大蛇
可选拾层（第 10 层）、悲鸣（第 11 层）、神罚（第 12 层）和虚无（第 13 层）。
## 组队
- 队长在大厅建队，邀请已填写的好友。等好友时长内好友全部进队才开战，期间会重发邀请；到时仍有人未进队就退房结束任务，不带空位开战。需要填写好友，没填会提示并结束。
- 自动匹配在大厅智能匹配。本方可能是队员也可能是房主：房主不开战或房间解散时重新匹配同一层，自己是房主时等有人入队就开战；
  续场每场回到房间后，等上一场一起打的队友都回来才开下一场，有人一直不回则等 30 秒后按到场的人开战。
  自己是房主而房里一直没人进队，等 60 秒退房重新匹配；自己是队员而房主一直不开战，等 120 秒退房重新匹配。
  一场打完房间散了，先等房主重新邀请（20 秒内），接到就回同一个队接着打，等不到再重新匹配。
- 队员原地等待并接受好友邀请，不进入探索页面。每场打完房间散了就等房主重新邀请，接到回房续打，等满 20 秒没有按散队收工。
## 默认邀请
- 每进一个新房间，首场结束后游戏会询问是否默认邀请或默认接受这位队友。选「勾选默认」则后续自动邀请或接受，选「每次询问」则不勾选。
  队员侧的询问是邀请条上的「默认接受」，确认后游戏会自动接受这位房主的邀请。
## 预设
- 单人模式在选层页同时更换队伍和御魂。悲鸣、神罚、虚无可填写专用队伍名，留空时使用通用队伍名。
- 组队模式（队长、自动匹配、队员）先在式神录应用通用队伍名对应的御魂，每轮任务的首场再在战斗准备页左下「预设」面板换成同一队伍的出战式神，之后锁定阵容续场。
  关闭预设或队伍名留空时沿用当前配置，换队失败即结束任务。"""
    FLOW_CHART = [
        ("start", "从庭院开启已选加成"),
        ("dec", "以哪种身份挑战？", [
            ("队长", [
                ("step", "在组队大厅选层、建队，邀请好友"),
                ("step", "等好友全部进队，未到的定期重发邀请", "到时仍有人未进队 → 退出房间，结束任务"),
            ]),
            ("自动匹配", [
                ("step", "在组队大厅选层，智能匹配进房"),
                ("step", "房主开战则跟随；自己是房主时等人到齐后开战，续场等上一场的队友回到房间"),
                ("step", "房主不开战或房间解散时重新匹配同一层", "解散后先等房主重新邀请，接到就回房续打"),
            ]),
            ("队员", [
                ("step", "原地等待并接受好友邀请"),
                ("step", "每场打完房间散了就等房主重新邀请，接到回房续打，等不到收工"),
            ]),
            ("单人", [("step", "进入御魂选层页，按设置选队并挑战")]),
        ]),
        ("loop", "按挑战次数和时限连战", [
            ("step", "开启自动战斗，完成结算，关闭出现的宠物寻宝奖励弹窗"),
            ("note", "首场进战斗准备页后，在左下「预设」面板换成指定队伍的出战式神，之后锁定阵容续场"),
            ("note", "每个新房间的首场结束后游戏询问是否默认邀请或默认接受这位队友：按「默认邀请」设置勾选或不勾，然后关闭弹窗"),
        ]),
        ("end", "返回庭院，关闭加成"),
    ]

    # 八岐大蛇与基类（觉醒流程）默认参数的差异项
    PRESET_PAGE_NAME = "御魂（八岐大蛇）"
    PREP_PRESET_SWAP = True       # 组队身份的战斗准备页左下有「预设」面板：首场在那里换出战式神
    EXIT_CONFIRM_BOX = (0.32, 0.52, 0.68, 0.67)
    LEADER_EXIT_HOME_AND_BACK = False
    MEMBER_CONFIRM_TIMEOUT = 30   # 新房间首场后「默认接受」可能晚一点才出现，多等一会儿

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "战斗-八岐大蛇"
        self._hub_room_ready = False
        self.description = ("御魂八岐大蛇（俗称魂土）挂机：可选挑战层 拾层(第10层)/悲鸣(第11层)/"
                            "神罚(第12层)/虚无(第13层)，支持队长组队、自动匹配路人、队员跟随、单人四种模式")
        self.default_config.update({
            "Soul Zones": "悲鸣",
            "Moans Team": "",
            "Judgement Team": "",
            "Nothingness Team": "",
        })
        self.config_description.update({
            "Soul Zones": "选择挑战的八岐大蛇层数：拾层=第10层、悲鸣=第11层、神罚=第12层、"
                          "虚无=第13层；悲鸣/神罚/虚无可配专用队伍名，拾层用通用队伍名",
            "UserStatus": "队伍角色：队长=大厅选御魂+层建队邀请好友；自动匹配=大厅匹配路人队"
                          "（进房后可能是队员也可能是房主，好友配置被忽略）；队员=原地等待好友邀请进队；"
                          "单人=选层页独自挑战",
            "Team Name": "通用队伍预设名称：所选层（悲鸣/神罚/虚无）未配置专用队伍名时使用；"
                         "各层全部留空则跳过换队，按当前阵容战斗",
            "Moans Team": "悲鸣专用队伍预设名称（游戏内「队伍预设」里的名字），留空则使用上方通用队伍名",
            "Judgement Team": "神罚专用队伍预设名称，留空则使用上方通用队伍名",
            "Nothingness Team": "虚无专用队伍预设名称，留空则使用上方通用队伍名",
        })
        self.config_type.update({
            "Soul Zones": {
                "type": "drop_down",
                "options": ["拾层", "悲鸣", "神罚", "虚无"],
                # 只显示当前所选副本的专用队伍行（配置值保留，切换副本不丢）
                "sub_configs": {zone: [key] for zone, key in self.ZONE_TEAMS.items()},
            },
        })
        # 副本层数是「打什么」的核心选择：独立成行，不再缩进在身份选项下；
        # 队员跟随房主进所选层，不选层（仅队长/自动匹配/单人可见）；单人专用队伍行
        # 仍同时受「单人」与所选层双门控
        show_when(self.config_type, "Soul Zones", "UserStatus",
                  condition=lambda cfg: cfg.get("UserStatus") != "队员")
        roles = self.config_type["UserStatus"]["sub_configs"]
        roles["单人"].extend(self.ZONE_TEAMS.values())
        self.config_type["Preset Enable"]["sub_configs"][True].extend(self.ZONE_TEAMS.values())

        def uses_zone_team(config):
            return config.get("UserStatus") == "单人" and bool(self._zone_team_name(config))

        zone_settings = ("UserStatus", "Soul Zones", *self.ZONE_TEAMS.values())
        show_when(self.config_type, "Team Name", *zone_settings, condition=lambda config: not uses_zone_team(config))
        for key in ("Group Name", "翻页上限"):
            show_when(self.config_type, key, "Team Name", *zone_settings,
                      condition=lambda config: uses_zone_team(config) or bool(str(config.get("Team Name") or "").strip()))
        # 显示顺序：场数/时限 → 战斗/加成参数 → 层数（专用队伍行缩进其下）→ 身份邀请
        # （拟人缩进在「单人」下）→ 换队预设（含非单人模式的各层专用队伍行）
        order_settings(self.default_config,
                       "AttackNumber", "Time Limit", "BattleTime", "Green Enable",
                       "Evidence Shots", "Buff Enable",
                       "Soul Zones", "Moans Team", "Judgement Team", "Nothingness Team",
                       "UserStatus", "Friend 1", "Friend 1 Tab", "Friend 2", "Friend 2 Tab",
                       "FindMode", "Team Wait", "Default Invite",
                       "Humanize Enable", "Humanize Min", "Humanize Max",
                       "Preset Enable", "Team Name", "Group Name", "翻页上限")

    # ---------- 差异钩子 ----------

    @classmethod
    def _zone_team_name(cls, config):
        key = cls.ZONE_TEAMS.get(config.get("Soul Zones"))
        return str(config.get(key) or "").strip() if key else ""

    def _dungeon_team_name(self):
        """单人挑战优先使用所选层的专用队伍名。"""
        name = self._zone_team_name(self.config)
        if name:
            self.log_info(f"{self.config['Soul Zones']} 使用专用队伍「{name}」")
            return name
        return None

    def _enter_team_room(self):
        """八岐大蛇组队页多一步「创建队伍」确认。"""
        self.wait_click_ocr(match=re.compile("创建|队伍"), box=self.box_of_screen(0.75, 0.8, 0.93, 0.94),
                            time_out=6, raise_if_not_found=False)

    # 宠物寻宝的奖励弹窗（标题「发现宝藏」）：带着宠物打御魂时结算后弹出，点空白处关掉。
    # 这是弹窗标题的正文区域
    TREASURE_BOX = (0.36, 0.18, 0.65, 0.33)

    def _extra_settle_prompts(self):
        """新房间首场结算后先收「发现宝藏」（宠物寻宝的奖励弹窗，点空白处关掉），再轮到
        默认邀请/默认接受。"""
        return [('发现宝藏', lambda frame: self._text_on(frame, '发现宝藏', self.TREASURE_BOX),
                 lambda _hit, _frame: self.click_relative(0.1, 0.1, after_sleep=1))]

    # ---------- 副本导航 ----------

    def SoulZones_page(self):
        if not self._enter_soul_page():
            return False
        self.click_relative(0.2,0.5,after_sleep=1)  # 29：八岐大蛇塔卡 x≈0.03-0.29，(0.2,0.5) 在卡内
        self.log_info('点击八岐大蛇')
        self._swipe(0.11,0.69,0.11,0.22,0.5)
        self._swipe(0.11,0.69,0.11,0.22,0.5)
        self.sleep(0.5)
        # 29c：列表到底后 拾层 y≈0.445-0.505、悲鸣 y≈0.605-0.655、神罚 y≈0.745-0.805、
        # 虚无 y≈0.895-0.955（旧框下缘 0.94 裁掉「虚无」下半）；列文字 x≈0.095-0.16。
        # 八岐大蛇列表共 13 项、可视 6 项，到虚无需滚 7 行，惯性不足时补滑重试。
        zone = self.config["Soul Zones"]
        for attempt in range(3):
            if attempt:
                self._swipe(0.11, 0.69, 0.11, 0.22, 0.5)
                self.sleep(0.5)
            if self.ocr_and_click(zone, 1, box=self.box_of_screen(0.06, 0.10, 0.17, 0.97), time_out=2):
                self.log_info(f"寻找{zone}")
                return True
        self.log_warning(f"找不到{zone}", screenshot=True)
        return False

    # ---------- 队长大厅建队 / 自动匹配 ----------

    def dungeon_page(self):
        """队长在大厅建队，单人进入御魂选层页；自动匹配由基类直接交给匹配骨架。"""
        if self.config["UserStatus"] == "队长":
            self._open_buff_logged()
            zone = self.config["Soul Zones"]
            if not self.open_hub():
                return False
            if not self.select_target("御魂", zone):
                return False
            if not self.create_team("御魂", zone):
                return False
            self._hub_room_ready = True
            return True
        return self.SoulZones_page()

    def leader_page(self):
        """大厅建队已在房间，直接进入邀请阶段。"""
        if getattr(self, "_hub_room_ready", False):
            self._hub_room_ready = False
            self.log_info("大厅路已在房间，跳过场景建队")
            return True
        return super().leader_page()

    def _rematch_room(self):
        """大厅智能匹配所选御魂层，确认已进房或开战后返回。"""
        return bool(self.auto_match("御魂", self.config["Soul Zones"], wait=self.MATCH_WAIT_SECONDS))

    def _reinvite_target(self):
        """接邀请之前核对邀请条上的副本名：自动匹配只接所选层的；队员跟随房主，层随房主，只认是御魂。"""
        if self.config.get("UserStatus") == "队员":
            return "御魂"
        return self.config["Soul Zones"]
