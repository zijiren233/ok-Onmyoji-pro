import re

from src.tasks.BuffBattleTask import BuffBattleTask
from src.tasks.mixins.invite import FriendInviterMixin
from src.tasks.mixins.team_hub import TeamHubNavigator
from src.tasks.mixins.youkai_card import YoukaiCardMixin


class BaseYoukaiTask(YoukaiCardMixin, TeamHubNavigator, FriendInviterMixin, BuffBattleTask):
    """经验妖怪和金币妖怪共用组队、邀请、预设和战斗流程。"""

    DUNGEON_LABEL: str = ""
    HUB_ITEM: str = ""
    SUMMARY_TITLE = "妖气小结"
    SUCCESS_BOX = (0.2, 0, 0.5, 0.43)
    LEADER_SETTLE_RECT: tuple[float, float, float, float] | None = None
    ALONE_SETTLE_RECT: tuple[float, float, float, float] | None = None

    # 妖气建队弹窗有两列。蓝色勾选标记位于权限文字左侧，需要单独检查。
    HUB_DLG_TITLE_BOX = (0.38, 0.21, 0.62, 0.31)
    HUB_PRIVATE_BOX = (0.28, 0.55, 0.56, 0.65)
    HUB_PRIVATE_CHECK_PATCH = (0.322, 0.570, 0.350, 0.612)
    HUB_CREATE_BTN_BOX = (0.40, 0.66, 0.62, 0.78)
    # auto_match 等匹配进房上限（190：点匹配回主页等匹配成功自动进房；
    # 与组件默认 AUTO_MATCH_TIMEOUT、石距/年兽「匹配等待上限」默认 120 同口径）
    MATCH_WAIT_SECONDS = 120
    # 匹配房间约 5 分钟自动开始（04分52秒后自动开始），留 1 分钟余量
    MATCH_ROOM_AUTO_START_TIMEOUT = 336

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.default_config.update({
            "UserStatus": "队长",
            "Friend 1": "",
            "Friend 2": "",
            "FindMode": "最近",
            "Preset Enable": False,
            "Team Name": "",
            "Group Name": "",
        })
        self.config_description.update({
            "UserStatus": "身份：队长=大厅建队邀请好友；自动匹配=大厅匹配路人队伍（以队员身份"
                          "等房主开打，好友配置被忽略）；队员=进探索等待队长邀请；单人=大厅建队"
                          "后独自开战",
            "Friend 1": "邀请几位就填几位，不邀请请不要填写",
            "Friend 2": "第二位邀请的好友昵称（只邀请一位请留空）",
            "FindMode": "邀请好友时优先搜索的页签，未找到则依次搜索其余页签（最近/好友/跨区/寮友）；"
                        "邀请面板无「最近」页签，选「最近」时直接按列表顺序搜",
            "Preset Enable": "预设换队：开启后两段式应用「队伍名」预设——进战斗前先在式神录套御魂，"
                             "每场战斗准备页左下「预设」面板再按同名队伍换出战式神"
                             "（点出战无提示直接关闭）；任一步失败直接结束任务，不拿错误配置硬打",
            "Team Name": "要应用的式神录预设名称（预设列表里的队伍名字，御魂与出战式神都按它应用）；"
                         "留空跳过换队，按当前配置战斗",
            "Group Name": "队伍预设分组名（可选）：式神录套御魂与战斗准备页预设面板都先定位到该分组"
                          "再找队伍，留空在当前分组里直接找",
        })
        self.config_type.update({
            "UserStatus": {
                "type": "drop_down",
                "options": ["队长", "自动匹配", "队员", "单人"],
            },
            "FindMode": {
                "type": "drop_down",
                "options": ["最近", "好友", "跨区", "寮友"],
            },
        })

    def _prep_page_preset_swap(self) -> bool:
        """按已配置的队伍名在准备页换出战式神，御魂已在式神录应用。"""
        team_name = self._preset_swap_team()
        if not team_name:
            return True
        group_name = str(self.config.get("Group Name") or "").strip()
        if not self.prep_panel_swap(team_name, group_name):
            self.log_warning(f"{self.DUNGEON_LABEL}战斗准备页「预设」面板换队失败"
                             f"（找不到队伍「{team_name}」或面板未响应），结束任务")
            return False
        return True

    def _ready_with_preset(self):
        if not self._prep_page_preset_swap():
            return False
        # 队友或游戏自动准备可能已开战，没看到鼓时交给战斗与结算判定。
        self.wait_click_ready_drum(4)
        return True

    def _wait_and_click_settle(
        self,
        settle_rect: tuple[float, float, float, float] | None = None,
    ) -> bool:
        """关闭胜利画面及随后出现的奖励页，结算标志消失后才记一场。"""
        success_box = self.box_of_screen(*self.SUCCESS_BOX)
        settle_rect = settle_rect or self.LEADER_SETTLE_RECT
        for first_screen in (True, False):
            mark = self.wait_feature('Youkai_Success', threshold=0.7, box=success_box,
                                     raise_if_not_found=False, time_out=self.BattleTime if first_screen else 2,
                                     post_action=lambda: self.sleep(0.3))
            if not mark:
                return not first_screen
            if settle_rect:
                if first_screen:
                    self.sleep(2)
                self.click_rect_random(settle_rect)
            else:
                self.click_box(mark, after_sleep=0.5)
                if first_screen:
                    self.sleep(2)
        return bool(self.wait_until(lambda: not self.find_one('Youkai_Success', threshold=0.7, box=success_box),
                                    time_out=3, settle_time=0.3, raise_if_not_found=False))

    def _run_impl(self):
        self.in_home_and_back()
        status = self.config["UserStatus"]
        self.count = 1
        # 妖气组队没有页面「队伍预设」面板，协战准备界面的预设也不会替换御魂：进战斗前先在式神录套御魂；
        # 套用失败按失败收尾，不拿错误御魂带队友开打（未填队伍名=不套直接打）
        if self.config.get("Preset Enable") and not self._apply_preset_souls():
            self.log_warning("预设御魂应用失败，结束妖气组队")
            return False

        buffs = self.config["Buff Enable"]
        if buffs:
            self._open_buff_logged()

        if status == "队员":
            if buffs:
                self.Back_Home()
            if self.click_explore_entrance(time_out=6):
                self.info_set("步骤", "进入探索页面")
            else:
                self.log_warning("未找到探索入口，在当前位置等待邀请")
                self.snapshot('妖气队员-找不到探索入口')
            return self.Member_battle()

        if status == "自动匹配":
            return bool(self._matched_battle_loop())
        if status == "队长":
            return bool(self._leader_battle_invite_loop())
        return bool(self.Alone_battle())

    def youkai_page(self):
        """妖气探索页导航（诊断验证项 VerifyPageYoukai 使用）：进探索 → 底栏「妖气探索」。
        主流程不再经过本页（建队一律走组队大厅，队员在探索页等邀请）。"""
        self.into_explore()
        if self.wait_click_feature(
            'Exploration_Youkai',
            threshold=0.7,
            box=self.B('bottom'),
            raise_if_not_found=False,
            time_out=6,
            after_sleep=1,
        ):
            self.log_info("进入妖气探索")
            return True
        return False

    def Invitation(self):
        """依次邀请已配置的好友进入协战队伍。"""
        targets = self._invite_targets()
        find_mode = self.config.get("FindMode")
        for i, friend in enumerate(targets):
            if i == 0:
                ok = self._invite_one(friend, (0.33, 0.4), (0.22, 0.14, 0.42, 0.28), findmode=find_mode)
            else:
                ok = self._invite_one(friend, (0.52, 0.43), (0.42, 0.17, 0.61, 0.32), findmode=find_mode)
            if not ok:
                return False
        return True

    def _hub_room(self) -> bool:
        """从大厅创建队伍。目标显示冷却倒计时则结束本次挑战。"""
        if self.count > 1:
            self.Back_Home()
        if not self.open_hub():
            return False
        if not self.select_target(self.HUB_ITEM):
            return False
        if self._hub_badge_veto(self.HUB_ITEM):
            return False
        if not self._open_create_dialog():
            self.snapshot(f'{self.HUB_ITEM}-找不到创建队伍按钮')
            return False
        return self._hub_create_dialog()

    def _leader_battle_invite_loop(self):
        """每场建队并邀请好友。等候超时后按已到场的阵容开战。"""
        self.count = 1
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if self._stamina_recent():
                return self._stamina_quit("妖怪队长连战")
            if not self._hub_room():
                if getattr(self, '_attempts_exhausted', False):
                    self._attempts_exhausted = False
                    # 大厅角标=今日已打完：按完成收工（0:00/12:00 各恢复 1 次）；
                    # 统一落点回主页（与匹配路收尾口径一致）
                    self.log_warning(f"{self.DUNGEON_LABEL}今日次数已用完，收工", notify=True)
                    self.Back_Home()
                    return True
                return False
            if not self.Invitation():
                # 邀请失败记缺席照常开战：
                # 建队链已成功，房间空位开局游戏侧容忍，下轮循环重新建队再邀请
                self.log_warning("邀请好友失败，记缺席照常开战")

            # OCR 命中并点击队友栏位以确认到位，全部命中后才点击开战
            targets = self._invite_targets()
            all_ready = True
            for i, friend in enumerate(targets):
                slot_box = (
                    self.box_of_screen(0.22, 0.14, 0.42, 0.28)
                    if i == 0
                    else self.box_of_screen(0.42, 0.17, 0.61, 0.32)
                )
                if not self.ocr_and_click(friend, time_out=30, box=slot_box,
                                          post_action=lambda: self.sleep(0.4)):
                    all_ready = False
                    break

            if not all_ready:
                # 缺席队友记缺席，照常开战：下一场循环会重新建队邀请
                self.log_warning("部分队友未到位，照常开战（记缺席）")

            self.click_rect_random((0.93, 0.85, 0.98, 0.94))
            self.log_info("点击开战，进入战斗")
            if self.wait_ocr(
                match=re.compile("预设|加成"),
                box=self.box_of_screen(0.02, 0.87, 0.14, 1.0),
                raise_if_not_found=False,
                time_out=60,
                post_action=lambda: self.sleep(0.3),
            ):
                self.sleep(2)
                if not self._ready_with_preset():
                    return False
            elif self._preset_swap_team():
                self.log_warning("未找到准备页，无法应用指定队伍")
                return False
            self.log_info("检测是否为自动")
            self.change_auto()

            # 妖气副本结算画面独立，超时后返回 False 结束任务
            if self._wait_and_click_settle(self.LEADER_SETTLE_RECT):
                self.log_info(f"第 {self.count} 次战斗结束，总计 {self._attack_total_text} 次战斗")
                self.count += 1
            else:
                self.log_warning(f"{self.DUNGEON_LABEL}结算等待超时")
                return False
        return True

    def Alone_battle(self):
        """单人循环：大厅建队（不邀请）后直接开战，直至达到次数或时限。"""
        self.count = 1
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if self._stamina_recent():
                return self._stamina_quit("妖怪单人连战")
            if not self._hub_room():
                if getattr(self, '_attempts_exhausted', False):
                    self._attempts_exhausted = False
                    # 大厅角标=今日已打完：按完成收工（0:00/12:00 各恢复 1 次）；
                    # 统一落点回主页（与匹配路收尾口径一致）
                    self.log_warning(f"{self.DUNGEON_LABEL}今日次数已用完，收工", notify=True)
                    self.Back_Home()
                    return True
                return False
            self.sleep(1)
            self.click_rect_random((0.93, 0.85, 0.98, 0.94))
            if self.wait_ocr(
                match=re.compile("预设|加成"),
                box=self.box_of_screen(0.02, 0.87, 0.14, 1.0),
                raise_if_not_found=False,
                time_out=60,
                post_action=lambda: self.sleep(0.3),
            ):
                self.sleep(2)
                self.log_info("检测到预设")
                if not self._ready_with_preset():
                    return False
                self.log_info("检测是否为自动")
                self.change_auto()
            elif self._preset_swap_team():
                self.log_warning("未找到准备页，无法应用指定队伍")
                return False

            # 妖气副本结算画面独立，超时后返回 False 结束任务
            if self._wait_and_click_settle(self.ALONE_SETTLE_RECT):
                self.log_info(f"第 {self.count} 次战斗结束，总计 {self._attack_total_text} 次战斗")
                self.count += 1
            else:
                self.log_warning(f"{self.DUNGEON_LABEL}结算等待超时")
                return False
        return True

    def Member_battle(self):
        """队员模式循环：首场等待邀请入队，随后持续跟随开战与结算。"""
        self.count = 1
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if self._stamina_recent():
                # 体力收工按完成计（首轮生效，体力恢复后可再跑）
                return self._stamina_quit("妖怪队员跟随")
            if self.count > 1 and not self._still_in_room():
                # 队伍已散（房主解散/打完散房）：队员收工按完成计，
                # 不再空等下一场超时翻车
                self.log_info("队伍已散，队员收工")
                break
            # 仅第一场战斗前需要接受队长邀请
            if self.count == 1:
                self.log_info("等待邀请")
                if not self.wait_click_feature(
                    'Invitation_Confirm',
                    threshold=0.7,
                    box=self.B('Invitation_Confirm'),
                    raise_if_not_found=False,
                    time_out=300,
                    after_sleep=1,
                    post_action=lambda: self.sleep(0.5),
                ):
                    self.log_warning("等待邀请超时")
                    return False
                self.log_info("进入队伍")

            if self.wait_ocr(
                match=re.compile("预设|加成"),
                box=self.box_of_screen(0.02, 0.87, 0.14, 1.0),
                raise_if_not_found=False,
                time_out=120,
                post_action=lambda: self.sleep(0.3),
            ):
                self.log_info("开始战斗")
                if not self._ready_with_preset():
                    return False
            else:
                self.log_warning("未检测到战斗准备页面")
                return False

            self.log_info("检测是否为自动")
            self.change_auto()

            if self._wait_and_click_settle(self.LEADER_SETTLE_RECT):
                self.log_info(f"第 {self.count} 次战斗结束，总计 {self._attack_total_text} 次战斗")
                self.count += 1
            else:
                self.log_warning("队员结算等待超时")
                return False
        return True

    # ---------- 大厅建队/匹配路 ----------

    def _hub_match_room(self) -> bool:
        """选择大厅目标，确认仍有挑战次数后匹配队伍。"""
        return bool(self.auto_match(self.HUB_ITEM, None, wait=self.MATCH_WAIT_SECONDS,
                                    on_selected=lambda: self._hub_badge_veto(self.HUB_ITEM)))
    # 房间存活判据 _still_in_room 单源于 TeamHubNavigator（混入方均有）

    def _hub_create_dialog(self) -> bool:
        """确认两列弹窗选中了「不公开」，提交创建并等待协战房间。"""
        if not self.wait_ocr(match=re.compile('创建队伍'),
                             box=self.box_of_screen(*self.HUB_DLG_TITLE_BOX),
                             raise_if_not_found=False, time_out=4):
            self.snapshot(f'{self.HUB_ITEM}-创建队伍弹窗未打开')
            return False
        if not self._private_confirmed(box=self.HUB_PRIVATE_BOX, patch=self.HUB_PRIVATE_CHECK_PATCH):
            self.log_info('权限未勾「不公开」，补点一次')
            self.ocr_and_click(['不公开', '仅邀请'], box=self.box_of_screen(*self.HUB_PRIVATE_BOX),
                               time_out=2, after_sleep=0.6)
            if not self._private_confirmed(box=self.HUB_PRIVATE_BOX, patch=self.HUB_PRIVATE_CHECK_PATCH):
                self.snapshot(f'{self.HUB_ITEM}-权限设不上不公开')
                return False
        if not self.ocr_and_click(['创建'], box=self.box_of_screen(*self.HUB_CREATE_BTN_BOX),
                                  time_out=4, after_sleep=1.5):
            self.snapshot(f'{self.HUB_ITEM}-找不到创建按钮')
            return False
        if not self.wait_ocr(match=re.compile(self.ROOM_TITLE_PATTERN),
                             box=self.box_of_screen(*self.ROOM_TITLE_BOX),
                             raise_if_not_found=False, time_out=8):
            self.snapshot(f'{self.HUB_ITEM}-创建后未进房间')
            return False
        self.log_info('已进入协战房间')
        return True

    def _matched_battle_loop(self) -> bool:
        """加入匹配队伍，等待准备页并结算。房主超时未开战时退房重配。"""
        self.count = 1
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if self._stamina_recent():
                # 体力收工唯一出口是 Back_Home（可能仍在陌生人房间），按完成计
                self._stamina_quit("妖怪匹配跟随")
                break
            if not self._still_in_room():
                if self.count > 1:
                    self.log_info("战斗结束后已不在房间，回主页重新匹配")
                    self.Back_Home()
                if not self._hub_match_room():
                    if getattr(self, '_attempts_exhausted', False):
                        # 匹配被角标否决=今日已打完：按完成收工
                        self._attempts_exhausted = False
                        self.log_warning(f"{self.DUNGEON_LABEL}今日次数已用完，收工", notify=True)
                        break
                    return False
            if not self.wait_ocr(
                match=re.compile("预设|加成"),
                box=self.box_of_screen(0.02, 0.87, 0.14, 1.0),
                raise_if_not_found=False,
                time_out=self.MATCH_ROOM_AUTO_START_TIMEOUT,
                post_action=lambda: self.sleep(0.3),   # 5 分钟级等待必须节流（同 Member_battle 口径）
            ):
                # 房主不开打（匹配房间约 5 分钟自动开始，超时=房主挂机未点/已解散）：
                # 退房重新匹配，不按失败收场
                self.log_warning("等待房主开打超时，退房重新匹配")
                self.snapshot(f'{self.HUB_ITEM}-匹配房间未开打')
                self.Back_Home()
                continue
            self.sleep(1)
            if not self._ready_with_preset():
                return False
            self.log_info("检测是否为自动")
            self.change_auto()
            # 妖气副本结算画面独立，超时后返回 False 结束任务
            if self._wait_and_click_settle(self.LEADER_SETTLE_RECT):
                self.log_info(f"第 {self.count} 次战斗结束，总计 {self._attack_total_text} 次战斗")
                self.count += 1
            else:
                self.log_warning(f"{self.DUNGEON_LABEL}结算等待超时")
                return False
        self.Back_Home()
        return True
