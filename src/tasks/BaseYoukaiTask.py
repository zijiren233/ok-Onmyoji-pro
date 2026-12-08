import re

from src.task_settings import configure_preset_settings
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
    # 公开房等待入队上限：游戏侧空房 ~4:48 自动离开（实帧 04分48秒后自动离开）会先
    # 触发 dissolved 收尾，这里只兜底
    PUBLIC_JOIN_WAIT = 330
    # 准备页预设换队只在每轮任务首场执行：面板出战后阵容在同一玩法内持续生效，
    # 续场准备页已是同一队伍，不再重复开关面板（每轮 run 由 _humanize_reset 复位）
    _prep_preset_done = False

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
                          "后独自开战；公开组队=大厅建公开房（所有人可进），等任意队友入队"
                          "（右下「挑战」可点）即开战，好友配置被忽略",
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
            "FindMode": {
                "type": "drop_down",
                "options": ["最近", "好友", "跨区", "寮友"],
            },
        })
        self._configure_team_roles(["队长", "自动匹配", "队员", "单人", "公开组队"])
        configure_preset_settings(self.config_type)

    def _prep_page_preset_swap(self) -> bool:
        """按已配置的队伍名在准备页换出战式神，御魂已在式神录应用。
        首场换过之后阵容在同一玩法内持续生效，续场准备页已是同一队伍，
        不再重复开关面板（标记每轮 run 由 _humanize_reset 复位）。"""
        team_name = self._preset_swap_team()
        if not team_name or self._prep_preset_done:
            return True
        group_name = str(self.config.get("Group Name") or "").strip()
        if not self.prep_panel_swap(team_name, group_name):
            self.log_warning(f"{self.DUNGEON_LABEL}战斗准备页「预设」面板换队失败"
                             f"（找不到队伍「{team_name}」或面板未响应），结束任务")
            return False
        self._prep_preset_done = True
        return True

    def _humanize_reset(self):
        super()._humanize_reset()
        self._prep_preset_done = False

    def _youkai_result(self):
        if mark := self.find_one('Youkai_Success', threshold=0.7, box=self.box_of_screen(*self.SUCCESS_BOX)):
            return True, mark
        if mark := self.find_one('Battle_Failure', threshold=0.9, box=self.B('Battle_Failure')):
            return False, mark
        return None

    def _match_battle_state(self):
        if self._youkai_result():
            return 'settled'
        if self.battle_controls_visible():
            return 'battle'
        return None

    def _youkai_entry_state(self):
        if state := self._match_battle_state():
            return state
        if self.ocr(match=re.compile('预设|加成'), box=self.box_of_screen(0.02, 0.87, 0.14, 1.0)):
            return 'prep'
        return None

    def _promoted_host_start(self):
        """接任房主检测与开战：右下「挑战」出现（队员视角没有该按钮）且非灰键时点击。
        先查模板再判灰，队员等待期不每轮多做灰键 OCR。"""
        if not self.find_one('Challenge_Featrue', threshold=0.7,
                             box=self.box_of_screen(*self.ROOM_CHALLENGE_BOX)):
            return False
        if self.room_start_grey():
            return False
        self.click_room_challenge()
        return True

    def _wait_youkai_entry(self, timeout, *, matched=False, following=False):
        host_took_over = False

        def entered():
            nonlocal host_took_over
            if self._stamina_recent() or self._time_up():
                return 'limit'
            if self._still_in_room():
                # 匹配房原房主退出后本方可能接任房主：右下出现可点「挑战」即代为开战
                # （灰键=还没队友，继续等；点击只发一次，被吞则走超时退房重配的既有恢复）
                if matched and not host_took_over and self._promoted_host_start():
                    host_took_over = True
                    self.log_info("已接任房主，点击挑战开战")
                return None
            if state := self._youkai_entry_state():
                return state
            if (matched or following) and (self._hub_page_visible() or self._find_home_features()):
                return 'disbanded'
            if following and self.base_scene():
                return 'disbanded'
            return None

        return self.wait_until(entered, time_out=timeout, settle_time=0, raise_if_not_found=False,
                               post_action=lambda: self.sleep(0.3))

    def _start_youkai_battle(self, state):
        if not state:
            self.log_warning('未等到妖气准备页、战斗或结算')
            return False
        if state == 'prep':
            # 首场换队后面板刚出战收起：页面早已落定，单帧亮鼓即点；
            # 续场不再开关面板、准备页重新加载，保持两次亮鼓确认
            just_swapped = bool(self._preset_swap_team()) and not self._prep_preset_done
            if not self._prep_page_preset_swap():
                return False
            state, _ = self.wait_battle_start(self._match_battle_state, timeout=self.BattleTime,
                                              quick_drum=just_swapped)
            if state not in ('battle', 'settled'):
                self.log_warning('妖气准备后未检测到战斗或结算')
                return False
        elif self._preset_swap_team() and not self._prep_preset_done:
            # 本轮已换过队时阵容持续生效，跳过准备页不再算失败
            self.log_warning('已跳过准备页，无法应用指定队伍')
            return False
        if state == 'battle':
            self.apply_battle_controls(first_battle=self.count == 1)
        return True

    def _wait_and_click_settle(
        self,
        settle_rect: tuple[float, float, float, float] | None = None,
    ) -> bool:
        """关闭妖气胜利和奖励页，遇到失败立即收尾，只有胜利才记一场。"""
        settle_rect = settle_rect or self.LEADER_SETTLE_RECT
        for first_screen in (True, False):
            result = self.wait_until(self._youkai_result, time_out=self.BattleTime if first_screen else 2,
                                     settle_time=0, raise_if_not_found=False, post_action=lambda: self.sleep(0.3))
            if not result:
                if first_screen:
                    self.log_warning(f"{self.DUNGEON_LABEL}结算等待超时")
                return not first_screen
            won, mark = result
            if not won:
                self.click_box(mark, after_sleep=0.5)
                self.log_warning(f"{self.DUNGEON_LABEL}战斗失败，结束任务")
                return False
            if settle_rect:
                if first_screen:
                    self.sleep(2)
                self.click_rect_random(settle_rect)
            else:
                self.click_box(mark, after_sleep=0.5)
                if first_screen:
                    self.sleep(2)
        if self.wait_until(lambda: not self._youkai_result(), time_out=3, settle_time=0.3, raise_if_not_found=False):
            return True
        self.log_warning(f"{self.DUNGEON_LABEL}结算画面未关闭")
        return False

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
        if status == "公开组队":
            return bool(self._public_room_battle_loop())
        return bool(self.Alone_battle())

    def youkai_page(self):
        """妖气探索页导航（诊断验证项 VerifyPageYoukai 使用）：进探索 → 底栏「妖气探索」。
        主流程不再经过本页（建队一律走组队大厅，队员在探索页等邀请）。"""
        if not self.into_explore():
            self.log_warning("未进入探索地图")
            return False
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

    def _hub_room(self, public=False) -> bool:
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
        return self._hub_create_dialog(public=public)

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
                if not self.ocr_and_click(re.compile(re.escape(friend)), time_out=30, box=slot_box,
                                          post_action=lambda: self.sleep(0.4)):
                    all_ready = False
                    break

            if not all_ready:
                # 缺席队友记缺席，照常开战：下一场循环会重新建队邀请
                self.log_warning("部分队友未到位，照常开战（记缺席）")

            self.click_rect_random((0.93, 0.85, 0.98, 0.94))
            self.log_info("点击开战，进入战斗")
            state = self._wait_youkai_entry(60)
            if state == 'limit':
                break
            if not self._start_youkai_battle(state):
                return False

            # 妖气副本结算画面独立，超时后返回 False 结束任务
            if self._wait_and_click_settle(self.LEADER_SETTLE_RECT):
                self.log_info(f"第 {self.count} 次战斗结束，总计 {self._attack_total_text} 次战斗")
                self.count += 1
            else:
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
            state = self._wait_youkai_entry(60)
            if state == 'limit':
                break
            if not self._start_youkai_battle(state):
                return False

            # 妖气副本结算画面独立，超时后返回 False 结束任务
            if self._wait_and_click_settle(self.ALONE_SETTLE_RECT):
                self.log_info(f"第 {self.count} 次战斗结束，总计 {self._attack_total_text} 次战斗")
                self.count += 1
            else:
                return False
        return True

    def _public_room_battle_loop(self):
        """公开房循环：建公开房（所有人可进）等任意队友入队，挑战可点即开战。
        无人入队到房间自动解散就回主页重建；连续两轮无人入队按收工处理，
        防止房间反复空散的无限循环。"""
        self.count = 1
        empty_rounds = 0
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if self._stamina_recent():
                return self._stamina_quit("妖怪公开组队")
            if not self._hub_room(public=True):
                if getattr(self, '_attempts_exhausted', False):
                    self._attempts_exhausted = False
                    self.log_warning(f"{self.DUNGEON_LABEL}今日次数已用完，收工", notify=True)
                    self.Back_Home()
                    return True
                return False
            # 等任意队友入队（挑战从灰键变可点）；游戏侧 ~4:48 自动离开会先触发 dissolved
            state = self.wait_room_start_clickable(self.PUBLIC_JOIN_WAIT)
            if state in ('dissolved', None):
                empty_rounds += 1
                self.log_info(f"公开房无人入队（连续 {empty_rounds} 轮），回主页重建")
                self.Back_Home()
                if empty_rounds >= 2:
                    self.log_warning("连续两轮公开房无人入队，收工", notify=True)
                    return True
                continue
            if state == 'limit':
                break
            self.click_rect_random((0.93, 0.85, 0.98, 0.94))
            self.log_info("队友已入队，点击挑战开战")
            state = self._wait_youkai_entry(60)
            if state == 'limit':
                break
            if not self._start_youkai_battle(state):
                return False

            # 妖气副本结算画面独立，超时后返回 False 结束任务
            if self._wait_and_click_settle(self.LEADER_SETTLE_RECT):
                self.log_info(f"第 {self.count} 次战斗结束，总计 {self._attack_total_text} 次战斗")
                self.count += 1
                empty_rounds = 0
            else:
                return False
        self.Back_Home()
        return True

    def Member_battle(self):
        """队员模式循环：首场等待邀请入队，随后持续跟随开战与结算。"""
        self.count = 1
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if self._stamina_recent():
                # 体力收工按完成计（首轮生效，体力恢复后可再跑）
                return self._stamina_quit("妖怪队员跟随")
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

            state = self._wait_youkai_entry(120, following=self.count > 1)
            if state == 'limit':
                break
            if state == 'disbanded':
                self.log_info("队伍已散，队员收工")
                break
            if not self._start_youkai_battle(state):
                return False

            if self._wait_and_click_settle(self.LEADER_SETTLE_RECT):
                self.log_info(f"第 {self.count} 次战斗结束，总计 {self._attack_total_text} 次战斗")
                self.count += 1
            else:
                return False
        return True

    # ---------- 大厅建队/匹配路 ----------

    def _hub_match_room(self) -> bool:
        """选择大厅目标，确认仍有挑战次数后匹配队伍。"""
        return bool(self.auto_match(self.HUB_ITEM, None, wait=self.MATCH_WAIT_SECONDS,
                                    on_selected=lambda: self._hub_badge_veto(self.HUB_ITEM)))
    # 房间存活判据 _still_in_room 单源于 TeamHubNavigator（混入方均有）

    def _hub_create_dialog(self, public=False) -> bool:
        """确认两列弹窗的权限勾选（默认勾「不公开」；public=True 反而要取消勾选），
        提交创建并等待协战房间。"""
        if not self.wait_ocr(match=re.compile('创建队伍'),
                             box=self.box_of_screen(*self.HUB_DLG_TITLE_BOX),
                             raise_if_not_found=False, time_out=4):
            self.snapshot(f'{self.HUB_ITEM}-创建队伍弹窗未打开')
            return False
        if public:
            # 公开房：默认勾着「不公开」时补点取消；未勾选态未实测（NEEDS LIVE），
            # 取消失败留证收尾，不带错误权限建房
            if self._private_confirmed(box=self.HUB_PRIVATE_BOX, patch=self.HUB_PRIVATE_CHECK_PATCH):
                self.log_info('权限已勾「不公开」，补点取消公开房')
                self.ocr_and_click(['不公开', '仅邀请'], box=self.box_of_screen(*self.HUB_PRIVATE_BOX),
                                   time_out=2, after_sleep=0.6)
                if self._private_confirmed(box=self.HUB_PRIVATE_BOX, patch=self.HUB_PRIVATE_CHECK_PATCH):
                    self.snapshot(f'{self.HUB_ITEM}-公开房权限取消失败')
                    return False
        elif not self._private_confirmed(box=self.HUB_PRIVATE_BOX, patch=self.HUB_PRIVATE_CHECK_PATCH):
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
            if self.count > 1:
                page = self._wait_matched_landing()
                if not page:
                    return False
            else:
                page = 'room' if self._still_in_room() else 'rejoin'
            if page == 'rejoin':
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
            state = (self._wait_youkai_entry(self.MATCH_ROOM_AUTO_START_TIMEOUT, matched=True)
                     if page in ('room', 'rejoin') else page)
            if state == 'limit':
                break
            if state == 'disbanded':
                self.log_info('房间已解散，回庭院重新匹配')
                self.Back_Home()
                continue
            if not state:
                # 房主不开打（匹配房间约 5 分钟自动开始，超时=房主挂机未点/已解散）：
                # 退房重新匹配，不按失败收场
                self.log_warning("等待房主开打超时，退房重新匹配")
                self.snapshot(f'{self.HUB_ITEM}-匹配房间未开打')
                self.Back_Home()
                continue
            if not self._start_youkai_battle(state):
                return False
            # 妖气副本结算画面独立，超时后返回 False 结束任务
            if self._wait_and_click_settle(self.LEADER_SETTLE_RECT):
                self.log_info(f"第 {self.count} 次战斗结束，总计 {self._attack_total_text} 次战斗")
                self.count += 1
            else:
                return False
        self.Back_Home()
        return True
