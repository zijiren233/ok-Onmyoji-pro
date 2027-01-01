import re
import time

from src.task_settings import configure_preset_settings
from src.tasks.BuffBattleTask import BuffBattleTask
from src.tasks.mixins.invite import FriendInviterMixin
from src.tasks.mixins.team_hub import TeamHubNavigator
from src.tasks.mixins.youkai_card import YoukaiCardMixin


class BaseYoukaiTask(YoukaiCardMixin, TeamHubNavigator, FriendInviterMixin, BuffBattleTask):
    """经验妖怪和金币妖怪共用组队、邀请、预设和战斗流程。

    妖气房与御魂/觉醒/石距房相反：空房的「挑战」是金键，点了就单人开战，顶部横幅也是
    「自动开始」而非「自动离开」。所以单人身份建队后直接点；队长（填了好友）和公开房
    等人进队再点；等人等到一半房间没了，先分辨是游戏到点自动开战还是真的散房。
    接任房主：匹配进的房有队友就替全场开战，空房不点、等匹配进人或到点自动开始。
    队员身份只跟随，队长走了、本方被提成房主时退队。
    邀请好友、等人进队见 FriendInviterMixin，房间判据与点「挑战」见 TeamRoomMixin，
    大厅建队/匹配见 TeamHubNavigator。
    """

    DUNGEON_LABEL: str = ""
    HUB_ITEM: str = ""
    SUMMARY_TITLE = "妖气小结"
    SUCCESS_BOX = (0.2, 0, 0.5, 0.43)
    LEADER_SETTLE_RECT: tuple[float, float, float, float] | None = None
    ALONE_SETTLE_RECT: tuple[float, float, float, float] | None = None

    # 妖气建队弹窗有两列。蓝色勾选标记位于权限文字左侧，需要单独检查。
    # 163 帧（经验妖怪建队弹窗）像素复测：标题「创建队伍」y0.245-0.312（旧底 0.31 切字底）；
    # 「不公开（仅邀请）」行文字到 x0.575（旧右界 0.56 切掉右括号）；「创建」牌匾
    # x0.425-0.655/y0.683-0.775（旧框 0.66/0.78 右缘牌匾外、顶比牌匾高 0.023）
    HUB_DLG_TITLE_BOX = (0.38, 0.21, 0.62, 0.325)
    HUB_PRIVATE_BOX = (0.28, 0.55, 0.59, 0.65)
    HUB_PRIVATE_CHECK_PATCH = (0.322, 0.570, 0.350, 0.612)
    HUB_CREATE_BTN_BOX = (0.40, 0.675, 0.665, 0.785)
    # auto_match 等匹配进房上限（190：点匹配回主页等匹配成功自动进房；
    # 与组件默认 AUTO_MATCH_TIMEOUT、石距/年兽「匹配等待上限」默认 120 同口径）
    MATCH_WAIT_SECONDS = 120
    # 匹配房约 5 分钟自动开始（顶部横幅「04分5x秒后自动开始」，空房也一样），留 1 分钟余量
    MATCH_ROOM_AUTO_START_TIMEOUT = 336
    # 房主点「挑战」后等准备页/战斗界面
    HOST_ENTRY_WAIT = 60
    # 房间没了之后分辨「自动开战」与「散房」的观察窗（房间→准备页的加载转场）
    ROOM_DEPART_WAIT = 8
    # 五人房的队友位昵称牌（等级徽记+昵称，公会名在下方一并入框）：空房位内零文字；
    # 满员时四位的等级与昵称都落在框内。上缘 0.13 避开顶部倒计时横幅（y≤0.06）与「加成」灯笼
    TEAM_SLOT_BOXES = (
        (0.21, 0.13, 0.40, 0.30),
        (0.40, 0.13, 0.60, 0.30),
        (0.60, 0.13, 0.78, 0.30),
        (0.79, 0.13, 0.95, 0.30),
    )
    # 空位「+」中心（x≈0.329/0.519，y≈0.41），只邀前两位
    INVITE_SLOT_POINTS = ((0.33, 0.40), (0.52, 0.43))
    INVITE_CONFIRM_BOXES = TEAM_SLOT_BOXES[:2]
    # 准备页预设换队只在每轮任务首场执行：面板出战后阵容在同一玩法内持续生效，
    # 续场准备页已是同一队伍，不再重复开关面板（每轮 run 由 _humanize_reset 复位）
    _prep_preset_done = False

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.default_config.update({
            "UserStatus": "队长",
            "Friend 1": "",
            "Friend 1 Tab": self.FRIEND_TAB_AUTO,
            "Friend 2": "",
            "Friend 2 Tab": self.FRIEND_TAB_AUTO,
            "FindMode": "最近",
            "Team Wait": self.TEAM_WAIT_TOTAL,
            "Preset Enable": False,
            "Team Name": "",
            "Group Name": "",
        })
        self.config_description.update({
            "UserStatus": "身份：队长=大厅建队邀请好友，好友全部进队才开战（未填好友则直接开战）；"
                          "自动匹配=大厅匹配路人队伍，等房主开打，好友配置被忽略；"
                          "队员=原地等待队长邀请；单人=大厅建队后独自开战；"
                          "公开组队=大厅建公开房（所有人可进），有队友入队即开战，"
                          "一直无人入队时游戏约 5 分钟自动开战，好友配置被忽略",
            "Friend 1": "邀请几位就填几位，不邀请请不要填写",
            "Friend 2": "第二位邀请的好友昵称（只邀请一位请留空）",
            "Friend 1 Tab": self.FRIEND_TAB_DESCRIPTION,
            "Friend 2 Tab": self.FRIEND_TAB_DESCRIPTION,
            "FindMode": self.FINDMODE_DESCRIPTION,
            "Team Wait": "队长模式等好友进队的总时长（秒）：填了的好友全部进队才开战，期间定期重发邀请；"
                         "到时仍有人未进队就结束任务，不带空位开战",
            "Preset Enable": "预设换队：开启后两段式应用「队伍名」预设——进战斗前先在式神录套御魂，"
                             "每场战斗准备页左下「预设」面板再按同名队伍换出战式神"
                             "（点出战无提示直接关闭）；任一步失败直接结束任务，不拿错误配置硬打",
            "Team Name": "要应用的式神录预设名称（预设列表里的队伍名字，御魂与出战式神都按它应用）；"
                         "留空跳过换队，按当前配置战斗",
            "Group Name": "队伍预设分组名（可选）：式神录套御魂与战斗准备页预设面板都先定位到该分组"
                          "再找队伍，留空在当前分组里直接找",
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

    def _room_departed(self):
        """妖气房间没了不一定是散房：空着到点会被游戏自动开战（横幅「自动开始」）。
        等一小会儿，进了准备/战斗/结算就按已开战接着打；回到大厅/庭院或仍认不出
        才按散房。"""
        return self._wait_youkai_entry(self.ROOM_DEPART_WAIT, matched=True) or 'disbanded'

    def _wait_youkai_entry(self, timeout, *, matched=False, following=False, member=False):
        """在房间里等开战。matched=匹配进的房（原房主退出后本方可能接任房主）；member=队员身份
        （只跟随，被提成房主就报 'promoted' 让调用方退队）。返回准备/战斗/结算之一、'limit'、
        'disbanded'、'promoted' 或 None（等到头）。"""
        host_took_over = False
        began = time.monotonic()

        def entered():
            nonlocal host_took_over
            if self._stamina_recent() or self._time_up():
                return 'limit'
            if self._still_in_room():
                if member and self.promoted_to_host():
                    return 'promoted'
                # 匹配房原房主退出后本方可能接任房主：右下出现可点的「挑战」且上一场的队友
                # 都回了房间就替全场开战。空房不点——妖气空房的「挑战」点了就单人开战，宁可
                # 等匹配进人，到点游戏也会自动开始。点击带消失确认与补点，只发起一次
                if matched and not host_took_over and self.room_challenge_ready(
                        waited=time.monotonic() - began):
                    self.log_info("已接任房主，替全场开战")
                    host_took_over = True
                    self._click_room_challenge()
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
            # 队员原地等邀请：邀请条在庭院同样弹出，不必进探索（此刻仍在主页，加成在此开启）
            self.info_set("步骤", "等待队长邀请")
            return self.Member_battle()

        if status == "自动匹配":
            return bool(self._matched_battle_loop())
        if status == "队长":
            return bool(self._host_battle_loop("friends"))
        if status == "公开组队":
            return bool(self._host_battle_loop("public"))
        return bool(self.Alone_battle())

    def youkai_page(self):
        """妖气探索页导航（诊断验证项 VerifyPageYoukai 使用）：进探索 → 底栏「妖气探索」。
        主流程不再经过本页（建队一律走组队大厅，队员在庭院等邀请）。"""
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

    # ---------- 房主流程：单人 / 队长 / 公开组队 ----------

    def Alone_battle(self):
        """单人循环：大厅建队（不邀请）后直接开战，直至达到次数或时限。"""
        return self._host_battle_loop("solo")

    def _gather_host(self, fill):
        """开战前等人：'solo' 直接开战；'friends' 没填好友就没有邀请对象，同样直接开战
        （妖气房空着也能点）；其余交给共享的 _gather_team。"""
        if fill == "solo" or (fill == "friends" and not self._invite_targets()):
            return "ready"
        return self._gather_team()

    def _host_battle_loop(self, fill):
        """房主循环：大厅建队 → 等人 → 点「挑战」→ 战斗 → 结算，直至达到次数或时限。
        fill：'solo' 不等人直接开战；'friends' 等填了的好友全部进队；'public' 建公开房
        等任意路人。没人进队（房间被收走或等到头）就回大厅重建，连续 EMPTY_ROOM_ROUNDS
        轮按收工；唯独好友到时没到齐不带空位开战，直接结束任务。"""
        label = {"solo": "单人", "friends": "队长", "public": "公开组队"}[fill]
        settle_rect = self.ALONE_SETTLE_RECT if fill == "solo" else self.LEADER_SETTLE_RECT
        self.count = 1
        empty_rounds = 0
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if self._stamina_recent():
                return self._stamina_quit(f"妖怪{label}连战")
            if not self._hub_room(public=fill == "public"):
                if getattr(self, '_attempts_exhausted', False):
                    # 大厅角标=今日已打完：按完成收工（0:00/12:00 各恢复 1 次）；
                    # 统一落点回主页（与匹配路收尾口径一致）
                    self._attempts_exhausted = False
                    self.log_warning(f"{self.DUNGEON_LABEL}今日次数已用完，收工", notify=True)
                    self.Back_Home()
                    return True
                return False
            if fill == "friends" and not self.invitation():
                return False
            state = self._gather_host(fill)
            if state is False:
                return False
            if state == "limit":
                break
            if state in ("disbanded", None):
                self.Back_Home()
                if state is None and fill == "friends":
                    self.snapshot(f'{self.DUNGEON_LABEL}队长-等好友超时')
                    self.log_warning(f"等好友时长 {self._team_wait():g} 秒内好友未全部进队，"
                                     "不带空位开战，结束任务", notify=True)
                    return False
                empty_rounds += 1
                if empty_rounds >= self.EMPTY_ROOM_ROUNDS:
                    self.log_warning(f"连续 {empty_rounds} 轮没人进队，收工", notify=True)
                    break
                self.log_info(f"{'房间已不在' if state == 'disbanded' else '没人进队'}"
                              f"（第 {empty_rounds} 轮），回大厅重建")
                continue
            empty_rounds = 0

            if state == "ready":
                self._click_room_challenge()
                state = self._wait_youkai_entry(self.HOST_ENTRY_WAIT)
            # 等人期间被游戏自动开战的，state 已是准备/战斗/结算之一，直接接手
            if state == "limit":
                break
            if not self._start_youkai_battle(state):
                return False

            # 妖气副本结算画面独立，超时后返回 False 结束任务
            if not self._wait_and_click_settle(settle_rect):
                return False
            self.log_info(f"第 {self.count} 次战斗结束，总计 {self._attack_total_text} 次战斗")
            self.count += 1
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

            state = self._wait_youkai_entry(120, following=self.count > 1, member=True)
            if state == 'limit':
                break
            if state == 'disbanded':
                self.log_info("队伍已散，队员收工")
                break
            if state == 'promoted':
                # 队长走了、本方被提成房主：队员只跟随不代为开战，退队。打过按已完成场次收工
                self.log_info("队长离开了房间，本方接任房主；队员只跟随不代为开战，退队"
                              + ("，按已完成的场次收工" if self.count > 1 else ""))
                self.Back_Home()
                return self.count > 1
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

    def _hub_create_dialog(self, public=False) -> bool:
        """确认两列弹窗的权限勾选（默认勾「不公开」；public=True 反而要取消勾选），
        提交创建并等待协战房间。勾选收敛与创建进房走共享链（BuffBattleTask）。"""
        if not self.wait_ocr(match=re.compile('创建队伍'),
                             box=self.box_of_screen(*self.HUB_DLG_TITLE_BOX),
                             raise_if_not_found=False, time_out=4):
            self.snapshot(f'{self.HUB_ITEM}-创建队伍弹窗未打开')
            return False
        if not self._set_private_checked(self.HUB_PRIVATE_BOX, self.HUB_PRIVATE_CHECK_PATCH,
                                         checked=not public, snapshot_prefix=self.HUB_ITEM):
            return False
        return self._click_create_and_enter_room(self.HUB_CREATE_BTN_BOX, snapshot_prefix=self.HUB_ITEM)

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
                matched = self._hub_match_room()
                if not matched:
                    if getattr(self, '_attempts_exhausted', False):
                        # 匹配被角标否决=今日已打完：按完成收工
                        self._attempts_exhausted = False
                        self.log_warning(f"{self.DUNGEON_LABEL}今日次数已用完，收工", notify=True)
                        break
                    return False
                self._mark_room_entered()     # 新的一间房：上一间的队友数不算，别当成续场有人没回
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
