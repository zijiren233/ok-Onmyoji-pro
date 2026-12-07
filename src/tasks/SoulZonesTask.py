import re

from src.task_settings import order_settings, show_when
from src.tasks.BaseTeamDungeonTask import BaseTeamDungeonTask
from src.tasks.mixins.team_hub import TeamHubNavigator


class SoulZonesTask(TeamHubNavigator, BaseTeamDungeonTask):
    """八岐大蛇的选层、组队和宝藏结算。"""
    SUMMARY_TITLE = "御魂小结"
    MATCH_ROOM_ENTER_TIMEOUT = 30
    MATCH_ROOM_AUTO_START_TIMEOUT = 336  # 房间约五分钟自动开战，另留加载时间
    MATCH_WAIT_SECONDS = 120
    TEAM_ROLES = ("队长", "自动匹配", "队员", "单人")
    ZONE_TEAMS = {"悲鸣": "Moans Team", "神罚": "Judgement Team", "虚无": "Nothingness Team"}

    README = """## 八岐大蛇
可选拾层（第 10 层）、悲鸣（第 11 层）、神罚（第 12 层）和虚无（第 13 层）。
## 组队
- 队长在大厅建队，邀请已填写的好友。每位好友最多等 60 秒，缺席时照常开战。
- 自动匹配使用大厅的「智能匹配」。房主长时间未开战或房间解散时，重新匹配同一层。
- 队员在探索等待好友邀请。单人直接从探索进入御魂选层页。
## 预设
- 单人模式在选层页同时更换队伍和御魂。悲鸣、神罚、虚无可填写专用队伍名，留空时使用通用队伍名。
- 组队模式在式神录应用通用队伍名对应的御魂，使用当前出战阵容。关闭预设或队伍名留空时沿用当前配置。"""
    FLOW_CHART = [
        ("start", "从庭院开启已选加成"),
        ("dec", "以哪种身份挑战？", [
            ("队长", [("step", "在组队大厅选层、建队，邀请好友")]),
            ("自动匹配", [("step", "在组队大厅选层，智能匹配并等房主开战")]),
            ("队员", [("step", "进入探索并接受队长邀请")]),
            ("单人", [("step", "进入御魂选层页，按设置选队并挑战")]),
        ]),
        ("loop", "按挑战次数和时限连战", [
            ("step", "开启自动战斗，完成结算，关闭出现的宝藏弹窗"),
        ]),
        ("end", "返回庭院，关闭加成"),
    ]

    # 八岐大蛇与基类（觉醒流程）默认参数的差异项
    PRESET_PAGE_NAME = "御魂（八岐大蛇）"
    INVITE_CONFIRM_BOXES = (
        (0.39, 0.07, 0.62, 0.28),
        (0.72, 0.1, 0.94, 0.29),
    )
    TEAM_SLOT_BOXES = (
        (0.39, 0.07, 0.62, 0.28),
        (0.72, 0.07, 0.94, 0.29),
    )
    TEAM_WAIT_TIMEOUT = 60
    EXIT_CONFIRM_BOX = (0.32, 0.52, 0.68, 0.67)
    LEADER_EXIT_HOME_AND_BACK = False
    MEMBER_FAIL_BACK_HOME = True
    MEMBER_CONFIRM_TIMEOUT = 30

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "战斗-八岐大蛇"
        self._hub_room_ready = False
        self._hub_matched = False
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
                          "（以队员身份等房主开打，好友配置被忽略）；队员=等待好友邀请进队；"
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
                       "UserStatus", "Friend 1", "Friend 2", "FindMode",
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

    def _leader_first_settle_extra(self):
        """队长模式首场结算后先处理「发现宝藏」弹窗。"""
        if self.wait_ocr(match=re.compile('发现宝藏'), time_out=1, box=self.box_of_screen(0.36, 0.18, 0.65, 0.33)):
            self.click_relative(0.1, 0.1, after_sleep=1)
        self.sleep(1)

    def _member_first_settle_extra(self):
        """队员模式首场结算后先处理「发现宝藏」弹窗。"""
        if self.wait_ocr(match=re.compile('发现宝藏'), time_out=1, box=self.box_of_screen(0.36, 0.18, 0.65, 0.33)):
            self.click_relative(0.1, 0.1, after_sleep=0.5)

    def _alone_round(self):
        """从选层页挑战，领取宝藏或关闭本场结算。"""
        if not self.ocr_and_click(['挑战'], box=self.box_of_screen(0.87, 0.79, 0.98, 0.90)):
            self.log_warning('选层页未找到「挑战」')
            return False

        def entered():
            if self._stamina_recent():
                return 'stamina'
            return self._solo_result() or ('battle' if self.battle_controls_visible() else None)

        result = self.prepare_battle(first_battle=self.count == 1, observe=entered)
        if not result or result == 'battle':
            result = self.wait_until(lambda: 'stamina' if self._stamina_recent() else self._solo_result(),
                                     time_out=self.BattleTime + 15, settle_time=0,
                                     raise_if_not_found=False, post_action=lambda: self.sleep(0.3))
        if result == 'stamina':
            return False
        if result == 'treasure':
            self.click_relative(0.1, 0.1, after_sleep=0.5)
            self.log_info("战斗结算：发现宝藏")
            return True
        if result == 'settled':
            return self._wait_battle_result()
        if result:
            self.click_box(result, after_sleep=1)
            return True
        self.log_warning('等待御魂战斗结算超时')
        self.snapshot('御魂单人-战斗结束未确认')
        return False

    def _alone_exit(self):
        """单人模式结束：Home_Button → 回主页。"""
        self.wait_click_feature("Home_Button", box=self.B("Home_Button"), threshold=0.8,
                                raise_if_not_found=False, time_out=6, after_sleep=2)
        self.in_home_and_back()
        return True

    # ---------- 副本导航与结算识别 ----------

    def SoulZones_page(self):
        # buff 主页化：进探索前此刻仍在主页（庭院），加成在此开启，探索路径不碰加成
        self._open_buff_logged()
        if not self.into_explore():
            self.log_warning("未进入探索地图")
            return False

        def click_soul():
            if self.wait_click_feature('Exploration_Soul', threshold=0.7,
                                       box=self.B('bottom'),
                                       raise_if_not_found=False, time_out=6, after_sleep=1):
                self.log_info("探索 Soul")
            elif self.ocr_and_click(['御魂', '御', '魂'], 1, box=self.box_of_screen(0.02, 0.86, 0.14, 0.99)):
                # 兜底框覆盖底栏「御魂」文字（48 号截图实测 x≈0.055-0.105；旧框 0.18-0.26
                # 罩在「觉醒材料」上，永远兜不住「御魂」）
                self.log_info("已点击「御魂」入口")
            else:
                # 补点会重走闭包，此处只记日志不重复留证；失败留证统一在下方出口
                self.log_warning('找不到探索底栏「御魂」入口')

        # 29 号截图：御魂标题在左上 (0.11-0.17, 0-0.1)；以标题确认到达（点击被吞补点一次），
        # 未确认页面前不盲点八岐大蛇坐标
        if self.click_entry_confirm(
                click_soul,
                lambda: self.ocr(match=re.compile("御魂"), box=self.box_of_screen(0.11, 0, 0.17, 0.1)),
                window=6):
            self.info_set("步骤", "进入御魂页")
        else:
            self.log_warning("未确认御魂页标题，进入御魂失败", screenshot=True)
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

    def _solo_result(self):
        """首场先找结算按钮，续场先找宝藏。通用胜负画面交给结算流程。"""
        def finished():
            return self.find_one('Battle_Finish', threshold=0.7, box=self.B('Battle_Finish'))

        if self.count == 1 and (button := finished()):
            return button
        if self.ocr(match=re.compile('发现宝藏'), box=self.box_of_screen(0.36, 0.18, 0.65, 0.33)):
            return 'treasure'
        if self.count != 1 and (button := finished()):
            return button
        return 'settled' if self.battle_result_visible() else None

    # ---------- 队长大厅建队 / 自动匹配身份分流 ----------

    def dungeon_page(self):
        """队长在大厅建队，自动匹配加入其他队伍，单人进入御魂选层页。"""
        status = self.config["UserStatus"]
        if status in ("队长", "自动匹配"):
            self._open_buff_logged()
            zone = self.config["Soul Zones"]
            if status == "队长":
                if not self.open_hub():
                    return False
                if not self.select_target("御魂", zone):
                    return False
                if not self.create_team("御魂", zone):
                    return False
                self._hub_room_ready = True
                return True
            # 自动匹配：auto_match 内部完成 进大厅→选御魂+层→点匹配→等进房
            if not self.auto_match("御魂", zone, wait=self.MATCH_WAIT_SECONDS):
                return False
            self._hub_matched = True
            return True
        return self.SoulZones_page()

    def leader_page(self):
        """大厅建队或匹配已经进房，直接进入下一步。"""
        if getattr(self, "_hub_matched", False):
            self.log_info("匹配路为队员身份，跳过场景建队链")
            return True
        if getattr(self, "_hub_room_ready", False):
            self._hub_room_ready = False
            self.log_info("大厅路已在房间，跳过场景建队")
            return True
        return super().leader_page()

    def invitation(self):
        """仅自己建的队伍邀请好友。"""
        if getattr(self, "_hub_matched", False):
            self.log_info("匹配路不邀请好友（队员身份）")
            return True
        return super().invitation()

    def leader_battle(self):
        """自动匹配跟随房主开战，自己建队时交给队长流程。"""
        if getattr(self, "_hub_matched", False):
            self._hub_matched = False
            return self._matched_member_loop()
        return super().leader_battle()

    def _wait_matched_room_start(self):
        """确认匹配后的落点。房主开打后处理亮鼓，散房则返回重新匹配。"""
        def disbanded(_clicked=False):
            if self._stamina_recent() or self._time_up():
                return 'limit'
            return 'rejoin' if self._recover_disbanded_room() else None

        def room_or_battle():
            if self._still_in_room():
                return 'room'
            return self._match_fight_page() or disbanded()

        state = self.wait_until(room_or_battle, time_out=self.MATCH_ROOM_ENTER_TIMEOUT, settle_time=0,
                                raise_if_not_found=False, post_action=lambda: self.sleep(0.5))
        if not state:
            self.snapshot('智能匹配后未进入房间')
            return False
        if state == 'room':
            self._lock_team()

            def departed():
                if self._stamina_recent() or self._time_up():
                    return 'limit'
                return not self._still_in_room()

            departure = self.wait_until(departed, time_out=self.MATCH_ROOM_AUTO_START_TIMEOUT, settle_time=0.6,
                                        raise_if_not_found=False, post_action=lambda: self.sleep(0.5))
            if departure == 'limit':
                return 'limit'
            if not departure:
                self.snapshot('匹配房间等房主开打超时')
                return False
        elif state != 'prep':
            return state
        state, _ = self.wait_battle_start(self._match_battle_state, timeout=self.BattleTime, on_unknown=disbanded)
        return state

    def _matched_member_loop(self):
        """跟随匹配队伍连战。开战前散房或房主超时时重新匹配，成功结算后累计场次。"""
        self.count = 1
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if self._stamina_recent():
                self._stamina_quit("御魂匹配跟随")
                break
            state = self._wait_matched_room_start()
            if state == 'limit':
                break
            if state == 'rejoin':
                if not self._rejoin_matched_room():
                    return False
                continue
            if not state:
                if self._still_in_room():
                    # 房主未开打（标题仍在=未开战，含约 5 分钟自动开始超时）：
                    # 退房重新匹配，不按失败收场
                    self.log_warning("房主未开打（房间仍在），退房重新匹配")
                    self._exit_with_back_confirm(self.box_of_screen(*self.EXIT_CONFIRM_BOX))
                    self.Back_Home()
                    continue
                return False
            if state != 'settled':
                self.apply_battle_controls(first_battle=self.count == 1)
            if not self._wait_battle_result():
                if self._stamina_recent():
                    self._stamina_quit("御魂匹配跟随")
                    break
                return False
            self.log_info(f"第 {self.count} 次战斗结束 总共{self._attack_total_text} 第 {self.trigger_count} 次战斗")
            self.count += 1
            self.trigger_count += 1
        self.Back_Home()
        return True

    def _rejoin_matched_room(self):
        """结算落在其他页面时先回庭院，再匹配所选御魂层。"""
        self.invalidate_lineup_lock()
        if self.count > 1 and not self._find_home_features():
            self.log_info("战斗结束后已不在房间，回主页重新匹配")
            self.Back_Home()
        return bool(self.auto_match("御魂", self.config["Soul Zones"], wait=self.MATCH_WAIT_SECONDS))
