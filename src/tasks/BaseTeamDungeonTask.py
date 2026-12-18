import re

from ok import TaskDisabledException

from src.task_settings import configure_preset_settings
from src.tasks.BuffBattleTask import BuffBattleTask
from src.tasks.mixins.invite import FriendInviterMixin


class BaseTeamDungeonTask(FriendInviterMixin, BuffBattleTask):
    """组队副本基类（觉醒之塔与御魂八岐大蛇共用）：队长/单人/队员三分支与战斗循环骨架。

    open_buff 庭院「加成」灯笼入口（buff 主页化：加成只在主页开/关，探索大地图加成入口已下岗）
    经 BuffBattleTask 混入的 HomeBuffMixin 提供；基类内既有开加成调用点保持原位不动。

    差异通过类属性与钩子方法参数化：
    - LOCK_BOX / SOLO_LOCK_BOX：组队房间和单人选层页的阵容锁区域
    - INVITE_CONFIRM_BOXES：邀请好友确认框区域（第 1/2 位队友各一个）
    - TEAM_SLOT_BOXES / TEAM_WAIT_TIMEOUT：队长模式队友就位检测区域与单个等待上限
    - EXIT_CONFIRM_BOX / LEADER_EXIT_HOME_AND_BACK：队长模式结束确认框与回主页方式
    - MEMBER_CONFIRM_TIMEOUT：队员模式差异
    - dungeon_page：进入副本导航；_dungeon_team_name：按副本选择预设队伍名
    - _enter_team_room / _prepare_and_start_battle / _leader_first_settle_extra /
      _member_first_settle_extra / _alone_round / _alone_exit：流程差异钩子

    页面「队伍预设」面板换队：单人模式进副本选层页后自动按预设选队出战
    （_apply_alone_page_preset，面板几何见 PANEL_* 类属性）；队长/队员模式在
    组队房间内没有换队入口（房间换队已确认为伪需求），预设=任务开始时在式神录
    应用御魂（_apply_preset_souls，与斗技/妖气/秘闻同口径），失败即结束任务。
    """

    # 子类按副本覆盖的差异参数
    LOCK_BOX: tuple[float, float, float, float] | None = (0.01, 0.88, 0.05, 0.95)
    SOLO_LOCK_BOX: tuple[float, float, float, float] | None = None
    # 协战房间「+」空位逐位点击点（第 1 位 c≈(0.504,0.354)、第 2 位 c≈(0.831,0.350)，
    # 共用一点会把第 2 次邀请点在队友 1 头像上）
    INVITE_SLOT_POINTS: tuple[tuple[float, float], ...] = ((0.50, 0.35), (0.83, 0.35))
    INVITE_CONFIRM_BOXES: tuple[tuple[float, float, float, float], ...] = (
        (0.43, 0.15, 0.53, 0.19),
        (0.77, 0.14, 0.88, 0.19),
    )
    TEAM_SLOT_BOXES: tuple[tuple[float, float, float, float], ...] = (
        (0.39, 0.07, 0.62, 0.28),
        (0.72, 0.1, 0.94, 0.29),
    )
    TEAM_WAIT_TIMEOUT: int = 30
    MEMBER_READY_WAIT = 300
    LEADER_READY_WAIT = 8
    AUTO_READY_FEATURE = None
    # 「自动准备」开关蓝勾色块 (x1,y1,x2,y2)：子类提供时，已勾选不再补点——
    # 开关模板两态同位命中（真蛇实帧 333/334），盲点会把已开启的开关切回关闭
    AUTO_READY_CHECK_PATCH: tuple[float, float, float, float] | None = None
    # 队长模式结束确认弹窗的「确定」按钮区（复核放宽：按钮行 y 0.55-0.66、x 0.53-0.66）
    EXIT_CONFIRM_BOX: tuple[float, float, float, float] = (0.53, 0.55, 0.66, 0.66)
    LEADER_EXIT_HOME_AND_BACK: bool = True
    MEMBER_CONFIRM_TIMEOUT: int = 10
    # 页面级「队伍预设」面板尚未接入时告警用的页面名（子类按副本覆盖）
    PRESET_PAGE_NAME = "组队副本"
    TEAM_ROLES = ("队长", "队员", "单人")
    # 单人预设形态：False=进副本选层页后页面「队伍预设」换队；True=庭院先套御魂再一次进本
    SOLO_PRESET_AT_HOME: bool = False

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
            "UserStatus": "身份：队长创建的队伍，队员加入队伍，单人独自挑战"
                          "（支持大厅匹配的玩法另有「自动匹配」=匹配路人队伍，以队员身份参战）。",
            "Friend 1": "邀请几位就填几位，不邀请请不要填写",
            "Friend 2": "第二位邀请的好友昵称（只邀请一位请留空）",
            "FindMode": "邀请好友时优先搜索的页签，未找到则依次搜索其余页签（最近/好友/跨区/寮友）；"
                        "邀请面板无「最近」页签，选「最近」时直接按列表顺序搜",
            "Preset Enable": "预设换队：单人模式进副本选层页后按队伍名在「队伍预设」选队出战"
                             "（同时替换御魂和队伍），换队失败即结束任务；"
                             "队长/队员模式在任务开始时按队伍名于式神录应用御魂"
                             "（组队房间内没有换队入口，只套御魂不换出战式神），应用失败即结束任务",
            "Team Name": "要应用的队伍预设名称（游戏内「队伍预设」里的名字）；留空跳过换队/御魂应用，"
                         "按当前阵容与配置战斗",
            "Group Name": "队伍预设分组名（可选）：先定位到该分组再找队伍，留空在当前分组里直接找",
        })
        self.config_type.update({
            "FindMode": {
                "type": "drop_down",
                "options": ["最近", "好友", "跨区", "寮友"],
            },
        })
        self._configure_team_roles(list(self.TEAM_ROLES))
        configure_preset_settings(self.config_type)

    # ── 匹配/协战房间战斗链几何（同族实测同框，
    #    原 BaseTeamDungeonTask/TrueOrochiTask/matched_room 三处重声明，单源化） ──
    ROOM_CHALLENGE_BOX = (0.89, 0.78, 1.0, 1.0)     # 房间右下「挑战」（Challenge_Featrue conf 0.965）
    READY_BOX = (0.84, 0.71, 0.99, 0.97)            # 准备页「准备」按钮（右下，上游同框）
    AUTO_READY_BOX = (0.83, 0.57, 0.99, 0.72)       # 准备页「自动准备」按钮（「准备」上方，上游同框）

    # ---------- 任务入口 ----------

    # 运行小结标题：子类可覆盖以显示玩法名（魂土/觉醒/业原火等）；run() 统一由 BuffBattleTask 提供
    SUMMARY_TITLE = "组队小结"

    def _run_impl(self):
        self.in_home_and_back()
        try:
            result = self._run_dungeon()
        except TaskDisabledException:
            raise  # 手动停止：回庭院交给停止后的排队任务
        except Exception:
            self._back_home_if_away()
            raise
        else:
            self._back_home_if_away()
            return result

    def _back_home_if_away(self):
        """收尾回主页：打完的各流程已自行回庭院；进页失败、战斗中途失败这类提前退出时
        人还停在副本页，补回一次。已在主页不动作。"""
        if not self._home_visible():
            self._back_home_after_task()

    def _run_dungeon(self):
        # 未声明身份键的子类是纯单人副本（页面无组队入口，如业原火），按单人走
        status = self.config.get("UserStatus", "单人")
        if status != "单人" and self.config.get(self.PRESET_ENABLE_KEY):
            # 队长/队员/自动匹配：组队房间内没有换队入口（房间换队是伪需求），预设=任务
            # 开始时在式神录按队伍名应用御魂（与斗技/妖气/秘闻同口径）；失败即收尾，
            # 绝不拿错误御魂进组队流程
            if not self._apply_preset_souls():
                return False

        if status in ("队长", "自动匹配"):
            # 「自动匹配」身份由子类 dungeon_page/leader_page/invitation/leader_battle
            # 按 _hub_matched 分流为队员语义（匹配进房等房主开打），与队长共用这条入口链
            if not self.dungeon_page():
                self.log_warning("进入副本页面失败")
                return False
            if not self.leader_page():
                self.log_warning("Leader_page 失败")
                return False
            if not self.invitation():
                self.log_warning("Invitation 失败")
                return False
            self.log_info("进入battle")
            return bool(self.leader_battle())

        elif status == "单人":
            if self.SOLO_PRESET_AT_HOME and self.config.get(self.PRESET_ENABLE_KEY) \
                    and not self._apply_preset_souls():
                return False
            if not self.dungeon_page():
                self.log_warning("进入副本页面失败")
                return False
            if not self.SOLO_PRESET_AT_HOME and not self._apply_alone_page_preset():
                return False
            return bool(self.Alone_battle())

        else:  # 队员
            # buff 主页化：进探索前此刻仍在主页（庭院），加成在此开启，探索路径不碰加成
            self._open_buff_logged()

            if not self.click_explore_entrance(time_out=6):  # 部分皮肤下 Home_Explore 模板匹配不到，统一走探索入口点击
                self.log_warning("找不到探索入口（Home_Explore/Fox_Home_Explore）")
                self.snapshot('组队队员-找不到探索入口')
            self.info_set("步骤", "进入探索页面")

            self.log_info("等待邀请")
            if self.wait_click_feature('Invitation_Confirm', threshold=0.7,
                                       box=self.B('Invitation_Confirm'),
                                       raise_if_not_found=False, time_out=300, after_sleep=1,
                                       post_action=lambda: self.sleep(0.5)):
                return bool(self.Member_battle())
            self.log_warning("等待邀请超时")
            return False

    # ---------- 单人模式：页面「队伍预设」面板换队 ----------
    # 觉醒与御魂（八岐大蛇）的副本选层页共用同一面板布局：入口在页面底部
    # 「阴阳术/队伍预设/式神录」图标行，面板居中弹出，左栏分组、右侧预设卡片列、
    # 底部「出战」；面板不遮住入口行（1920x1080）。
    PANEL_ENTRY_BOX: tuple[float, float, float, float] = (0.56, 0.84, 0.66, 0.90)   # 底部「队伍预设」文字
    PANEL_ENTRY_POINT: tuple[float, float] = (0.61, 0.81)    # 入口图标中心（OCR 框偏低，点图标不点文字框）
    # 面板左栏分组按钮列（分组列连续可见到 y≈0.78 且可滚动，y1 0.47 会漏 分组5-8）
    PANEL_GROUP_BOX: tuple[float, float, float, float] = (0.315, 0.21, 0.41, 0.81)
    PANEL_NAME_BOX: tuple[float, float, float, float] = (0.43, 0.215, 0.625, 0.685) # 面板右侧预设卡片名称列
    PANEL_GO_BOX: tuple[float, float, float, float] = (0.52, 0.66, 0.625, 0.745)    # 面板底部「出战」按钮
    # 右侧预设卡片列滚动条（strip=窄亮缘带；track=滑块中心行程）。旧口径 strip(0.713,0.724)
    # 量到的是列表卡片亮边而非滑块带，track_y0 0.282 又比真顶态滑块中心低 ~18px——顶态整段
    # 出窗只剩 1 行亮缘（段长<5）读 None，即「仅顶态不可读」的根因；修正后实机三态
    # （顶 0.025/中 0.514/底 0.980）与素材五帧全验证。只接回顶（同准备页口径：深处未必真底）。
    PANEL_SCROLLBAR: tuple[float, float, float, float] = (0.725, 0.737, 0.265, 0.618)

    def _apply_alone_page_preset(self):
        """单人模式：进副本选层页后在页面「队伍预设」面板按预设选队出战（同时替换
        御魂和队伍），成功后面板收起、仍停留在选层页，由原挑战流程继续开战。
        未开启预设或未填队伍名返回 True 走原流程（空名=不换队按当前阵容）；
        填了名而面板任一步失败都返回 False 结束任务——绝不允许按当前阵容回落开打。"""
        if not self.config.get(self.PRESET_ENABLE_KEY):
            return True
        team_name = self._dungeon_team_name() or self._preset_team_name()
        if not team_name:
            self.log_info("开启了预设换队但未填写队伍名，跳过换队，按当前阵容战斗")
            return True
        group_name = str(self.config.get("Group Name") or "").strip()
        if self.switch_team_by_page_panel(
                team_name, group_name,
                entry_box=self.PANEL_ENTRY_BOX, entry_point=self.PANEL_ENTRY_POINT,
                group_box=self.PANEL_GROUP_BOX, name_box=self.PANEL_NAME_BOX,
                go_box=self.PANEL_GO_BOX, scrollbar=self.PANEL_SCROLLBAR):
            return True
        self.log_warning(f"{self.PRESET_PAGE_NAME}页面「队伍预设」换队失败，结束任务")
        return False

    # ---------- 差异钩子 ----------

    def _dungeon_team_name(self):
        """单人模式面板换队时按副本优先使用的预设队伍名；返回 None 则回退通用的 Team Name。"""
        return None

    def dungeon_page(self):
        """进入副本页面（探索 → 开加成 → 副本导航），失败返回 False。"""
        raise NotImplementedError(f"{type(self).__name__} 必须实现 dungeon_page")

    def _enter_team_room(self):
        """点击「组队」后进入组队房间，子类按页面差异覆写。"""
        self.click_relative(0.84, 0.87, after_sleep=1)  # 组队

    def _click_room_challenge(self) -> bool:
        """从协战房间点击右下「挑战」：按钮消失（连续 2 轮）确认进战，落空补点一次。
        点击落空返回 False 供调用方归因。"""
        clicked = False

        def click_once():
            nonlocal clicked
            if self.wait_click_feature('Challenge_Featrue', threshold=0.7,
                                       box=self.box_of_screen(*self.ROOM_CHALLENGE_BOX),
                                       raise_if_not_found=False,
                                       time_out=1.5 if clicked else 2, after_sleep=0.5):
                clicked = True

        started = self.click_entry_confirm(
            click_once,
            lambda: clicked and not self.find_one('Challenge_Featrue', threshold=0.7,
                                                  box=self.box_of_screen(*self.ROOM_CHALLENGE_BOX)),
            window=3, signal='disappear', pre_check=False)
        if started:
            self.log_info("已点击房间挑战")
        else:
            self.log_warning("协战房间找不到「挑战」按钮")
        return started

    def _prepare_and_start_battle(self):
        """在协战房间点击挑战。"""
        self._round_entered = False
        self._click_room_challenge()

    def _leader_first_settle_extra(self):
        """队长模式首场结算后的额外弹窗处理，默认无。"""

    def _member_first_settle_extra(self):
        """队员模式首场结算后的额外弹窗处理，默认无。"""

    def _alone_round(self):
        """单人模式单场战斗：进场（钩子）→ 首场检测自动/后续绿标 → 结算 →
        首场结算弹窗（钩子），失败返回 False。

        返回 'done' 表示本圈未开战、按完成收尾（如入场券用完）：循环不再开新场，
        也不把这一圈计入已完成场次。"""
        if not self._enter_solo_battle():
            return False
        if not self._prepare_dungeon_round() or not self._wait_battle_result():
            return False
        if self.count == 1:
            self._alone_first_settle()
        return True

    def _enter_solo_battle(self):
        """单人从选层页锁定阵容并挑战。找不到挑战按钮按失败收场，
        不再默默 True 交给下游 8 秒战斗等待超时误报。"""
        if self.SOLO_LOCK_BOX:
            self.ensure_lineup_locked(self.SOLO_LOCK_BOX, scope='solo')
        if self.wait_click_ocr(match=re.compile("挑战"), box=self.box_of_screen(0.88, 0.8, 0.98, 0.96),
                               raise_if_not_found=False, time_out=2):
            self.log_info("进入挑战")
            return True
        self.snapshot("单人-找不到挑战按钮")
        self.log_warning("选层页找不到「挑战」按钮")
        return False

    def _alone_first_settle(self):
        """单人模式首场结算后的弹窗处理：队长邀请弹窗。"""
        if self.wait_click_feature('Leader_Invitation', threshold=0.7,
                                   box=self.B('Leader_Invitation'),
                                   raise_if_not_found=False, time_out=6, after_sleep=1):
            if not self.ocr_and_click('确定', time_out=6, box=self.box_of_screen(0.51, 0.53, 0.67, 0.63)):
                self.log_warning("找不到确定")
        else:
            self.log_warning("找不到Leader_Invitation")

    def _alone_exit(self):
        """单人模式结束：Back → 确定 → Home_Button → 回主页。"""
        self._exit_with_back_confirm(self.box_of_screen(*self.EXIT_CONFIRM_BOX))
        # 打满/体力收工=任务完成：回主页失败不翻已完成场次的账
        self.in_home_and_back()
        return True

    # ---------- 公共步骤 ----------

    def _prepare_dungeon_round(self):
        """逐场处理准备鼓。已进战时首场确认自动，续场按配置点绿标。"""
        member = self.config['UserStatus'] == '队员'
        wait = self.MEMBER_READY_WAIT if member else self.LEADER_READY_WAIT
        if self.config['UserStatus'] == '队长' and self._invite_targets():
            wait = max(wait, self.TEAM_WAIT_TIMEOUT)
        following = member and self.count > 1

        def landing(_clicked):
            if self._stamina_recent():
                return 'stamina'
            in_room = getattr(self, '_still_in_room', None)
            if following and in_room and in_room():
                return None
            if self._battle_clear_time_visible():
                return 'settled'
            hub = getattr(self, '_hub_page_visible', None)
            if following and ((hub and hub()) or self.base_scene()):
                return 'disbanded'
            return None

        if self.AUTO_READY_FEATURE:
            state = self._battle_ready_up(wait, self.READY_BOX, self.AUTO_READY_BOX, self.AUTO_READY_FEATURE,
                                          auto_ready_check_patch=self.AUTO_READY_CHECK_PATCH, on_unknown=landing)
            if state == 'ready':
                state, _ = self.wait_battle_start(timeout=self.MEMBER_READY_WAIT, on_unknown=landing)
        else:
            state, _ = self.wait_battle_start(timeout=wait, on_unknown=landing)
        self._round_entered = state in ('battle', 'settled')
        if state == 'stamina':
            return None
        if state == 'battle':
            self.apply_battle_controls(first_battle=self.count == 1)
        elif not state:
            self.log_warning('未确认进入组队副本战斗或结算')
        return state

    def _lock_team(self, lock: bool = True):
        """同一房间续场时沿用已确认的阵容锁。"""
        if not self.LOCK_BOX:
            return

        def check_room():
            return self._still_in_room() and self.Lock_team(self.LOCK_BOX, lock=lock, confirm=2)

        if lock:
            return self.ensure_lineup_locked(self.LOCK_BOX, scope='room', check=check_room)
        return check_room()

    def _wait_battle_result(self):
        """关闭本场结算，胜利画面和奖励页都消失后才计数。"""
        res = self.Find_finish(self.BattleTime)
        if res != 1:
            self.log_warning("战斗失败！！" if res == 2 else "战斗超时！！")
            return False
        return True

    def _exit_with_back_confirm(self, confirm_box):
        """点 Back → 确认弹窗 → Home_Button 回主页。场景退出弹窗用字是「确认」、
        战斗内退出是「确定」，两字都点。"""
        if not self.wait_click_feature('Back', threshold=0.7,
                                       box=self.B('Back'),
                                       raise_if_not_found=False, time_out=5, after_sleep=1):
            self.log_warning("找不到返回按钮")
        if self.ocr_and_click(["确定", "确认"], box=confirm_box):
            self.wait_click_feature("Home_Button", box=self.B("Home_Button"), threshold=0.8,
                                    raise_if_not_found=False, time_out=6, after_sleep=2)

    def _battle_ready_up(self, wait, ready_box, auto_ready_box,
                         auto_ready_feature='Trueorochi_Auto_Ready', *,
                         auto_ready_check_patch=None, on_unknown=None):
        """等待准备、直接开战或结算。手动就绪后才检查「自动准备」开关；
        auto_ready_check_patch 提供蓝勾色块时已勾选跳过补点（开关已开启时再点
        会把它关掉，实帧 333/334：模板两态同位命中，蓝勾占比 0.0/0.382 判态）。"""
        state, _ = self.wait_battle_start(timeout=wait, rect=ready_box, on_unknown=on_unknown, return_on_ready=True)
        if not state:
            self.log_warning(f"{wait:g} 秒内未等到准备页/战斗界面")
            return False
        if state != 'ready':
            return state

        def auto_ready_or_battle():
            if entered := self.battle_entry_state():
                return entered
            button = self.find_one(auto_ready_feature, threshold=0.7, box=self.box_of_screen(*auto_ready_box))
            if button:
                if auto_ready_check_patch and self._blue_patch_checked(auto_ready_check_patch):
                    self.log_info("「自动准备」已开启，不重复点击")
                    return 'ready'
                self.click_box(button, after_sleep=0.5)
                self.log_info("已点击「自动准备」")
                return 'ready'
            return None

        return self.wait_until(auto_ready_or_battle, time_out=3, settle_time=0, raise_if_not_found=False,
                               post_action=lambda: self.sleep(0.3)) or state

    # ---------- 队长流程 ----------

    def leader_page(self):
        """从副本页面创建不公开协战队伍（点创建后以「协战队伍」标题确认进房，
        与组队大厅 create_team 同口径）。现状：觉醒/石距/御魂子类经大厅建队
        （dungeon_page 置 _hub_room_ready）或覆写本方法（真蛇），这条场景链
        当前无实际调用方，作为共享骨架保留。"""
        if self.ocr_and_click(['组队'], box=self.box_of_screen(0.74, 0.82, 0.83, 0.92)):
            self.log_info('点击组队')
        self.sleep(0.5)
        self._enter_team_room()

        if self.ocr_and_click(['不公开', '仅邀请'], box=self.box_of_screen(0.61, 0.67, 0.78, 0.74)):
            self.log_info("已点击「不公开/仅邀请」")
            self.click_relative(0.68, 0.80, after_sleep=1)
            if self._room_title_visible(time_out=8):
                self.log_info("已进入协战房间")
                return True
            self.snapshot("建队后未进入协战房间")
            self.log_warning("点创建后未确认进入协战房间")
            return False
        self.log_warning("未找到「不公开/仅邀请」选项")
        return False

    def _room_title_visible(self, time_out=6):
        """协战房间落位判据：左上「协战队伍」标题（ROOM_TITLE_* 单源 BuffBattleTask，
        与大厅房间同框同词）。"""
        return bool(self.wait_ocr(match=re.compile(self.ROOM_TITLE_PATTERN),
                                  box=self.box_of_screen(*self.ROOM_TITLE_BOX),
                                  raise_if_not_found=False, time_out=time_out))

    def invitation(self):
        """进入协战队伍后依次邀请已配置好友；未见房间标题不按邀请位盲点。"""
        if not self._room_title_visible():
            self.snapshot("邀请前未确认协战房间")
            self.log_warning("未确认进入协战房间，跳过邀请")
            return False
        self.log_info("已确认协战房间")

        for i, friend in enumerate(self._invite_targets()):
            if i >= len(self.INVITE_SLOT_POINTS):
                self.log_warning(f"好友{i + 1}超出房间空位数（{len(self.INVITE_SLOT_POINTS)}），跳过邀请")
                continue
            ok = self._invite_one(friend, self.INVITE_SLOT_POINTS[i], self.INVITE_CONFIRM_BOXES[i],
                                  findmode=self.config["FindMode"])
            if not ok:
                # 邀请失败记缺席照常开战：不再整队失败，
                # 空位开局游戏侧容忍（石距房间「+」空位可开战，实测）
                self.log_warning(f"邀请好友「{friend}」失败，记缺席照常开战")
                continue
        return True

    def _wait_teammates_ready(self, targets):
        """逐个等待好友进入队伍（AND 语义），全部到位返回 True。"""
        for i, _ in enumerate(targets):
            self.log_info(f"等待队友{i + 1}")
            box = self.box_of_screen(*self.TEAM_SLOT_BOXES[i])
            if not self.wait_ocr(box=box, time_out=self.TEAM_WAIT_TIMEOUT, raise_if_not_found=False,
                                 post_action=lambda: self.sleep(0.3)):
                self.log_info(f"队友{i + 1}不在了")
                return False
            self.log_info(f"队友{i + 1}进入队伍")
        return True

    def leader_battle(self):
        """队长模式循环：等全部队友到位才开战，直至次数/时限用完。"""
        targets = self._invite_targets()
        self.count = 1

        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if self._stamina_recent():
                self._stamina_quit("队长连战")
                break
            # 记缺席照常开战：缺席队友
            # 下轮循环会重新等（可能在等待窗口内迟到），空位开局游戏侧容忍
            if not self._wait_teammates_ready(targets):
                self.log_warning("部分队友未到位，照常开战（记缺席）")
            self._lock_team()
            self._prepare_and_start_battle()

            if not self._prepare_dungeon_round() or not self._wait_battle_result():
                if self._stamina_recent():
                    self._stamina_quit("队长连战")
                    break
                return False

            if self.count == 1:
                self._leader_first_settle_extra()
                # 首场后处理默认队伍确认弹窗
                if self.wait_click_ocr(match=re.compile("默认"), box=self.box_of_screen(0.43, 0.45, 0.6, 0.56),
                                       raise_if_not_found=False, time_out=6):
                    if not self.ocr_and_click('确定', time_out=6, box=self.box_of_screen(0.31, 0.5, 0.69, 0.79)):
                        self.log_warning("找不到确定")
                else:
                    self.log_info("无默认队伍确认弹窗")

            # 多人玩法循环期间不休息，避免队友干等
            self.log_info(f"第 {self.count} 次战斗结束 总共{self._attack_total_text} 第 {self.trigger_count} 次战斗")
            self.count += 1
            self.trigger_count += 1

        self._exit_with_back_confirm(self.box_of_screen(*self.EXIT_CONFIRM_BOX))
        # 打满/体力收工=任务完成：回主页失败不再把已完成场次翻成 FAIL
        if self.LEADER_EXIT_HOME_AND_BACK:
            self.in_home_and_back()
        else:
            self.Back_Home()
        return True

    # ---------- 单人 / 队员流程 ----------

    def Alone_battle(self):
        """单人模式循环：点挑战 → 战斗 → 结算，直至次数/时限用完。"""
        self.count = 1
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if self._stamina_recent():
                self._stamina_quit("单人副本")
                break
            played = self._alone_round()
            if not played:
                if self._stamina_recent():
                    self._stamina_quit("单人副本")
                    break
                return False
            if played == 'done':
                break
            self.log_info(f"第 {self.count} 次战斗结束 总共{self._attack_total_text} 第 {self.trigger_count} 次战斗")
            self.count += 1
            self.trigger_count += 1
        return self._alone_exit()

    def Member_battle(self):
        """队员模式循环：跟随队长进战与结算，直至次数/时限用完。"""
        self.count = 1
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if self._stamina_recent():
                self._stamina_quit("队员跟随")
                break
            self._lock_team()
            state = self._prepare_dungeon_round()
            if state == 'disbanded':
                self.log_info("队伍已散，队员收工")
                break
            if not state or not self._wait_battle_result():
                if self._stamina_recent():
                    self._stamina_quit("队员跟随")
                    break
                return False

            if self.count == 1:
                self._member_first_settle_extra()
                if not self.wait_click_feature('Member_Confirm', threshold=0.7,
                                               box=self.B('Member_Confirm'),
                                               raise_if_not_found=False,
                                               time_out=self.MEMBER_CONFIRM_TIMEOUT, after_sleep=1):
                    self.log_warning("找不到Member_Confirm")
                if self.wait_click_feature('Leader_Invitation', threshold=0.7,
                                           box=self.B('Leader_Invitation'),
                                           raise_if_not_found=False, time_out=6, after_sleep=1):
                    if not self.ocr_and_click('确定', time_out=6, box=self.box_of_screen(0.45, 0.45, 0.70, 0.70)):
                        self.log_warning("找不到确认")

            self.log_info(f"第 {self.count} 次战斗结束 总共{self._attack_total_text} 第 {self.trigger_count} 次战斗")
            self.count += 1
            self.trigger_count += 1

        self.Back_Home()
        return True
