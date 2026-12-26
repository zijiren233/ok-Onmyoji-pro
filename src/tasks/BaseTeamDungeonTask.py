import re
import time

from ok import TaskDisabledException

from src.task_settings import configure_preset_settings, show_when
from src.tasks.BuffBattleTask import BuffBattleTask
from src.tasks.mixins.invite import FriendInviterMixin
from src.tasks.mixins.team_room import TeamRoomMixin


class BaseTeamDungeonTask(FriendInviterMixin, TeamRoomMixin, BuffBattleTask):
    """组队副本基类（觉醒之塔与御魂八岐大蛇共用）：队长/单人/队员三分支与战斗循环骨架。

    open_buff 庭院「加成」灯笼入口（buff 主页化：加成只在主页开/关，探索大地图加成入口已下岗）
    经 BuffBattleTask 混入的 HomeBuffMixin 提供；基类内既有开加成调用点保持原位不动。

    差异通过类属性与钩子方法参数化：
    - LOCK_BOX / SOLO_LOCK_BOX：组队房间和单人选层页的阵容锁区域
    - EXIT_CONFIRM_BOX / LEADER_EXIT_HOME_AND_BACK：队长模式结束确认框与回主页方式
    - dungeon_page：进入副本导航；_dungeon_team_name：按副本选择预设队伍名
    - _enter_team_room / _prepare_and_start_battle / _extra_settle_prompts /
      _solo_settle_prompts / _alone_round / _alone_exit：流程差异钩子
    邀请好友、等人进队、默认邀请询问见 FriendInviterMixin；房间存活、队友位有人、
    点「挑战」见 TeamRoomMixin。

    队长填了好友名单时，所有好友在「等好友时长」内进队才开战，期间定期重发邀请；到时
    仍有人未进队就退出房间结束任务，不带空位开战。没填好友的私房不会有队友，直接提示
    配置问题收尾。等不到人的房间被游戏收走（空房约 5 分钟自动离开）时回大厅重建，连续
    两轮按收工。队员原地等邀请，不进探索页面。
    匹配接任房主与公开房由 TeamRoomMixin 等人：空房不点；同一房间续场时每场回到房间
    要等上一场一起打的队友都回来才开下一场，有人一直不回则等满宽限期按到场的人开战；
    接任房主后房里只剩自己、房间又不公开（御魂的匹配房，路人进不来）就不再等，退房重新匹配。
    队员身份只跟随：队长中途离开、本方被提成房主时不代为开战，退队收尾。
    「自动匹配」身份由 MatchedRoomBattleMixin 接管进房、开战与重配（_rematch_room）。
    每进一个新房间（建队、重建、重新匹配），首场结算后房主会被问一次默认邀请；队员侧的
    「默认接受」是房主邀请条上的齿轮，房主开了默认邀请才有，确认一次之后游戏自动接受他的
    邀请，没有齿轮的房主每轮都由任务手动点「接受」。这些询问连同玩法自己的弹窗一趟同帧
    巡检收掉；同一房间的续场不再问，也就不再等。
    队员侧一场打完房间可能已经散了（跨区房主打完会散队、再重新邀请）：原地等房主的重新
    邀请，在邀请条上点「接受」回房续打，等不到才收工（_member_room_or_reinvite）。接到时
    房主手快、人一进房战就开了的，落位是准备页（还没点准备）、战斗或结算，同样接着打。

    页面「队伍预设」面板换队：单人模式进副本选层页后自动按预设选队出战
    （_apply_alone_page_preset，面板几何见 PANEL_* 类属性）；队长/队员模式在
    组队房间内没有换队入口（房间换队已确认为伪需求），预设=任务开始时在式神录
    应用御魂（_apply_preset_souls，与斗技/妖气/秘闻同口径），失败即结束任务。
    开了 PREP_PRESET_SWAP 的玩法（御魂、觉醒）另在首场的战斗准备页左下「预设」面板换一次
    出战式神。阵容锁是各人自己的：自己锁着时房主一点「挑战」自己就直接进战斗、不出准备页，
    所以首场前先解锁自己的阵容（_lock_team，队长和队员都一样）。
    """

    # 子类按副本覆盖的差异参数
    LOCK_BOX: tuple[float, float, float, float] | None = (0.01, 0.88, 0.05, 0.95)
    SOLO_LOCK_BOX: tuple[float, float, float, float] | None = None
    # 队员等队长开战的上限；房主点「挑战」后等准备页/战斗界面的上限（已确认人到齐，
    # 只兜底转场慢与点击落空）
    MEMBER_READY_WAIT = 300
    TEAM_START_TIMEOUT = 30
    # 新房间首场结算后等弹窗出现的时间（队员侧另有 MEMBER_CONFIRM_TIMEOUT）
    SETTLE_PROMPT_WAIT = 6
    AUTO_READY_FEATURE = None
    # 「自动准备」开关蓝勾色块 (x1,y1,x2,y2)：子类提供时，已勾选不再补点——
    # 开关模板两态同位命中（真蛇实帧 333/334），盲点会把已开启的开关切回关闭
    AUTO_READY_CHECK_PATCH: tuple[float, float, float, float] | None = None
    # 队长模式结束确认弹窗的「确定」按钮区（复核放宽：按钮行 y 0.55-0.66、x 0.53-0.66）
    EXIT_CONFIRM_BOX: tuple[float, float, float, float] = (0.53, 0.55, 0.66, 0.66)
    LEADER_EXIT_HOME_AND_BACK: bool = True
    # 页面级「队伍预设」面板尚未接入时告警用的页面名（子类按副本覆盖）
    PRESET_PAGE_NAME = "组队副本"
    TEAM_ROLES = ("队长", "队员", "单人")
    # 单人预设形态：False=进副本选层页后页面「队伍预设」换队；True=庭院先套御魂再一次进本
    SOLO_PRESET_AT_HOME: bool = False
    # 首场后会遇到默认邀请询问的身份（队员侧是邀请条上的「默认接受」齿轮）
    DEFAULT_INVITE_ROLES = ("队长", "队员")
    # 组队身份在战斗准备页左下「预设」面板换出战式神（与妖气/秘闻同一个面板，御魂、觉醒有，
    # 真蛇准备页没有）。阵容锁人人各有一把，这里读和点的都是本方自己的：自己锁着时开战
    # 直接进战斗、不出准备页，所以每轮任务的首场先解锁，
    # 准备页换过一次之后下一场开战前再看一眼锁态、没锁才锁：实测打完一场回到房间，游戏
    # 已经自己把锁锁回去了，这一眼通常只是确认；一间房只认一次，之后不再重检
    PREP_PRESET_SWAP: bool = False
    _prep_preset_done = False     # 本次运行已在准备页换过队（面板出战后阵容在本玩法内持续生效）
    _prep_swap_failed = False     # 本次运行的准备页换队失败过：不拿当前阵容开打，匹配循环也不再换房间重试
    # 按副本变体分的专用队伍名（御魂按层、觉醒按属性）：VARIANT_OPTION 是变体所在的配置键，
    # VARIANT_TEAMS 是 {选项值: 专用队伍名的配置键}。单人挑战该变体时选层页优先换成专用队伍，
    # 留空回退通用的 Team Name；组队身份不用它。没有这一层的玩法两个都不声明
    VARIANT_OPTION: str | None = None
    VARIANT_TEAMS: dict[str, str] = {}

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
            "Default Invite": self.DEFAULT_INVITE_OPTIONS[0],
            "Preset Enable": False,
            "Team Name": "",
            "Group Name": "",
        })
        self.config_description.update({
            "UserStatus": "身份：队长创建的队伍，队员加入队伍，单人独自挑战"
                          "（支持大厅匹配的玩法另有「自动匹配」=匹配路人队伍进房，本方可能是队员也可能是房主）。",
            "Friend 1": "邀请几位就填几位，不邀请请不要填写",
            "Friend 2": "第二位邀请的好友昵称（只邀请一位请留空）",
            "Friend 1 Tab": self.FRIEND_TAB_DESCRIPTION,
            "Friend 2 Tab": self.FRIEND_TAB_DESCRIPTION,
            "FindMode": self.FINDMODE_DESCRIPTION,
            "Team Wait": "队长模式等好友进队的总时长（秒）：填了的好友全部进队才开战，期间定期重发邀请；"
                         "到时仍有人未进队就退出房间结束任务，不带空位开战。队长模式需填写好友，"
                         "不邀请好友请换用其他身份",
            "Default Invite": "首场结束后房主会被问是否默认邀请这位队友：勾选默认=之后自动邀请，"
                              "每次询问=不勾选、每场照常邀请。队员侧的「默认接受」是房主邀请条上的齿轮，"
                              "房主开了默认邀请才有：勾选默认=替它确认一次，之后自动接受这位房主的邀请；"
                              "选了每次询问、或条上没有齿轮，就每轮手动点「接受」",
            "Preset Enable": "预设换队：单人模式进副本选层页后按队伍名在「队伍预设」选队出战"
                             "（同时替换御魂和队伍），换队失败即结束任务；"
                             + ("队长/队员/自动匹配先在式神录按队伍名应用御魂，每轮任务的首场再在战斗准备页"
                                "左下「预设」面板换成同一队伍的出战式神，任一步失败即结束任务"
                                if self.PREP_PRESET_SWAP else
                                "队长/队员模式在任务开始时按队伍名于式神录应用御魂"
                                "（组队房间内没有换队入口，只套御魂不换出战式神），应用失败即结束任务"),
            "Team Name": "要应用的队伍预设名称（游戏内「队伍预设」里的名字）；留空跳过换队/御魂应用，"
                         "按当前阵容与配置战斗",
            "Group Name": "队伍预设分组名（可选）：先定位到该分组再找队伍，留空在当前分组里直接找",
        })
        self._configure_team_roles(list(self.TEAM_ROLES))
        configure_preset_settings(self.config_type)

    def _configure_variant_teams(self):
        """专用队伍名的显隐接线（声明了 VARIANT_TEAMS 的玩法在定好变体下拉之后调用）：
        专用队伍行只显示当前所选变体的那一行，并且只属于「单人」且开了预设的身份；当前
        变体填了专用队伍名时通用的 Team Name 不再显示，分组和翻页上限改跟着专用队伍名走。"""
        option, teams = self.VARIANT_OPTION, self.VARIANT_TEAMS
        self.config_type[option]["sub_configs"] = {value: [key] for value, key in teams.items()}
        self.config_type["UserStatus"]["sub_configs"]["单人"].extend(teams.values())
        self.config_type[self.PRESET_ENABLE_KEY]["sub_configs"][True].extend(teams.values())

        def dedicated(config):
            return config.get("UserStatus") == "单人" and bool(self._variant_team_name(config))

        settings = ("UserStatus", option, *teams.values())
        show_when(self.config_type, "Team Name", *settings, condition=lambda config: not dedicated(config))
        for key in ("Group Name", "翻页上限"):
            show_when(self.config_type, key, "Team Name", *settings,
                      condition=lambda config: dedicated(config) or bool(str(config.get("Team Name") or "").strip()))

    def _humanize_reset(self):
        super()._humanize_reset()
        self._prep_preset_done = False
        self._prep_swap_failed = False
        self._default_accept_done = False

    # ── 匹配/协战房间战斗链几何（同族实测同框，
    #    原 BaseTeamDungeonTask/TrueOrochiTask/matched_room 三处重声明，单源化） ──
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

        if status == "自动匹配":
            # 匹配进的房本方可能是队员也可能是房主：开战、房主不开或散房后的重配统一由
            # 匹配骨架负责，不走下面的建队邀请链
            self._open_buff_logged()
            return bool(self._matched_room_battle(match=self._rematch_room))

        if status == "队长":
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
            # 队员原地等邀请：邀请条在庭院同样弹出，不必进探索（此刻仍在主页，加成在此开启）
            self._open_buff_logged()
            self.info_set("步骤", "等待队长邀请")

            self.log_info("等待邀请")
            if self.wait_click_feature('Invitation_Confirm', threshold=0.7,
                                       box=self.B('Invitation_Confirm'),
                                       raise_if_not_found=False, time_out=300, after_sleep=1,
                                       post_action=lambda: self.sleep(0.5)):
                self._mark_room_entered()     # 进了队长的房间：首场结算后要收「默认接受」
                return bool(self.Member_battle())
            self.log_warning("等待邀请超时")
            return False

    def _rematch_room(self):
        """「自动匹配」进房（房主不开或散房时匹配骨架会再次调用），由提供该身份的子类实现。"""
        raise NotImplementedError(f"{type(self).__name__} 未实现自动匹配")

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

    def _variant_team_name(self, config):
        """config 里当前所选变体的专用队伍名（去空白）；没有这一层或该变体没有专用键时为空串。"""
        key = self.VARIANT_TEAMS.get(config.get(self.VARIANT_OPTION)) if self.VARIANT_OPTION else None
        return str(config.get(key) or "").strip() if key else ""

    def _dungeon_team_name(self):
        """单人模式面板换队时按副本变体优先使用的专用队伍名；返回 None 则回退通用的 Team Name。"""
        name = self._variant_team_name(self.config)
        if name:
            self.log_info(f"{self.config[self.VARIANT_OPTION]} 使用专用队伍「{name}」")
            return name
        return None

    def dungeon_page(self):
        """进入副本页面（探索 → 开加成 → 副本导航），失败返回 False。"""
        raise NotImplementedError(f"{type(self).__name__} 必须实现 dungeon_page")

    def _enter_team_room(self):
        """点击「组队」后进入组队房间，子类按页面差异覆写。"""
        self.click_relative(0.84, 0.87, after_sleep=1)  # 组队

    def _prepare_and_start_battle(self):
        """在协战房间点击挑战。"""
        self._round_entered = False
        self._click_room_challenge()

    def _extra_settle_prompts(self):
        """组队身份下，玩法在新房间首场结算后自己的弹窗，登记成 (名称, 识别, 处理)，默认没有。"""
        return []

    def _solo_settle_prompts(self):
        """单人模式首场结算后的弹窗，默认只有邀请好友弹窗。"""
        def handle(hit, frame):
            self._click_on_frame(frame, self.click_box, hit, after_sleep=1)
            if not self.ocr_and_click('确定', time_out=6, box=self.box_of_screen(0.51, 0.53, 0.67, 0.63)):
                self.log_warning("邀请好友弹窗找不到「确定」")

        return [('邀请好友', lambda frame: self._feature_on(frame, 'Leader_Invitation', self.B('Leader_Invitation')),
                 handle)]

    def _settle_prompts(self):
        """新房间首场结算后要收的弹窗，按处理先后登记：玩法专属的在前，默认邀请在后。"""
        if self.config.get('UserStatus') == '单人':
            return self._solo_settle_prompts()
        return [*self._extra_settle_prompts(), *self.default_invite_prompts()]

    def _after_settle(self):
        """每场结算后的收尾。刚进的新房间首场之后，房主会被问一次默认邀请、队员侧的邀请条上
        可能挂着「默认接受」齿轮，玩法还可能有自己的弹窗：一趟同帧巡检收掉。同一房间的续场
        不再问，也就不再等；单人模式只看首场。"""
        solo = self.config.get('UserStatus') == '单人'
        fresh = self.count == 1 if solo else self._room_fresh
        self._room_fresh = False
        if not fresh:
            return
        prompts = self._settle_prompts()
        # 长窗口是给可能晚一点才出现的「默认接受」留的：登记了它才等这么久。自动匹配
        # 两边的询问都登记（进房前不知道本方是哪一边），设成「每次询问」的队员一个都不会
        # 被问，照普通的短窗口等；进了房主视角（右下有「挑战」键）同样不会被问，队友在
        # 结算前走了更是一个弹窗都没有，也不陪长窗口
        wait = (self.MEMBER_CONFIRM_TIMEOUT
                if self._sees_default_accept() and not self.room_host_view() else self.SETTLE_PROMPT_WAIT)
        # 队员还在收弹窗时房主可能已经开战：准备页或战斗一出现就不等了，赶紧去点准备；
        # 房主的重新邀请条已经弹出等着点「接受」、又不必先替它确认「默认接受」的，同样不等——
        # 齿轮要有房主开了默认邀请才会挂在邀请条上，条来了却没有齿轮，这位房主的邀请每轮都得
        # 手动点「接受」，等多久都不会再有，而邀请条等不了那么久
        handled = self.sweep_prompts(prompts, wait=wait, gone=None if solo else self._settle_page_left)
        if prompts and not handled:
            if not solo and self._left_room_for_battle():
                self.log_info("已经被带离房间（房主开战或到点自动开战），首场后的弹窗不再等")
            elif not solo and self._reinvite_waiting():
                self.log_info("房主已经重新邀请，首场后的弹窗不再等，先去接邀请")
            else:
                self.log_info("结算后没有出现待处理的弹窗")

    def _settle_page_left(self):
        """首场结算后这一页是不是已经翻过去了：被房主带离房间去打下一场，或者房主已经重新邀请
        （邀请条上没有要替它确认的「默认接受」齿轮）。"""
        return self._left_room_for_battle() or self._reinvite_waiting()

    def _follows_the_host(self):
        """这一场是跟着房主打的身份（队员，或自动匹配进了别人的房）：打完房主可能重新邀请。"""
        role = self.config.get('UserStatus')
        return role == '队员' or (role == '自动匹配' and getattr(self, '_round_host', None) is False)

    def _reinvite_waiting(self):
        """房主的重新邀请条已经弹出来等着点「接受」，而且接它之前不必经「默认接受」那一道：
        设成了「每次询问」、这次运行里已经替这位房主确认过，或者条上没有齿轮（房主没开默认
        邀请的就不挂齿轮，他的邀请每轮都要手动接受；确认过一次齿轮之后游戏才自动接受）。
        房主侧身份不认：别人随手发来的邀请条不该打断房主自己的「默认邀请」弹窗。"""
        if not self._follows_the_host():
            return False
        if not self._reinvite_card(self._reinvite_target()):
            return False
        return (not self._sees_default_accept()
                or not self.find_one('Member_Confirm', threshold=0.7, box=self.B('Member_Confirm')))

    def _left_room_for_battle(self):
        """别人开的战已经把本方带离房间的判据：房间标题不在了，并且准备页的亮「准备」鼓
        或战斗中的操作按钮读得到。标题还在就一定没走，房间里的东西一律不算；被弹窗压暗
        的鼓、上一场没散的结算页也不算。"""
        if self._room_title_on():
            return False
        return bool(self.battle_controls_visible() or self.ready_drum_button(self.READY_BOX))

    def _alone_round(self):
        """单人模式单场战斗：进场（钩子）→ 首场检测自动/后续绿标 → 结算 →
        首场结算弹窗，失败返回 False。

        返回 'done' 表示本圈未开战、按完成收尾（如入场券用完）：循环不再开新场，
        也不把这一圈计入已完成场次。"""
        if not self._enter_solo_battle():
            return False
        if not self._prepare_dungeon_round() or not self._wait_battle_result():
            return False
        self._after_settle()
        return True

    def _enter_solo_battle(self):
        """单人从选层页锁定阵容并挑战。找不到挑战按钮按失败收场，
        不再默默 True 交给下游战斗等待超时误报。"""
        if self.SOLO_LOCK_BOX:
            self.ensure_lineup_locked(self.SOLO_LOCK_BOX, scope='solo')
        if self.wait_click_ocr(match=re.compile("挑战"), box=self.box_of_screen(0.88, 0.8, 0.98, 0.96),
                               raise_if_not_found=False, time_out=2):
            self.log_info("进入挑战")
            return True
        self.snapshot("单人-找不到挑战按钮")
        self.log_warning("选层页找不到「挑战」按钮")
        return False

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
        wait = self.MEMBER_READY_WAIT if member else self.TEAM_START_TIMEOUT
        following = member and self.count > 1

        def landing(_clicked):
            if self._stamina_recent():
                return 'stamina'
            if member and self.promoted_to_host():
                # 队长走了，本方被提成房主：队员只跟随不开战，交给 Member_battle 退队收尾
                return 'promoted'
            if following and self._still_in_room():
                return None
            if self._battle_clear_time_visible():
                return 'settled'
            hub = getattr(self, '_hub_page_visible', None)
            if following and ((hub and hub()) or self.base_scene()):
                return 'disbanded'
            return None

        if self._prep_swap_pending():
            ok, wait = self._prep_preset_swap(wait, landing)
            if not ok:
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

    # 进房刚落位时房间标题先到、左下阵容锁图标晚一拍才画出来：等它画出来的上限（秒）。
    # 只有认不出图标时才会等满，正常落位第一二拍就过去
    LOCK_ICON_WAIT = 5
    # 队员接受邀请后等房间画出来的上限（秒），与队长建队后确认进房的窗口同口径
    MEMBER_LANDING_WAIT = 8

    # 队员侧一场打完房间已经散了：等房主重新邀请的上限（秒）。跨区房主打完会散队重新邀请；
    # 等到头也没有就按散房收工或重新匹配
    MEMBER_REINVITE_WAIT = 20
    # 邀请条「接受」绿勾右侧的文字带（x1, x2；y 贴着绿勾所在那一行）：邀请人的昵称和副本名。
    # 左界要盖到没有「默认接受」齿轮的邀请条：少一个齿轮位，昵称和副本名整体左移到 x≈0.18
    REINVITE_TEXT_X = (0.165, 0.62)
    REINVITE_TEXT_HALF_HEIGHT = 0.075

    def _reinvite_target(self):
        """接重新邀请之前核对邀请条上写的是不是本任务要打的副本，返回要在绿勾那一行找到的
        名字；None=不核对。"""
        return None

    def _reinvite_text_box(self, accept):
        """绿勾右侧的文字带（已换算的屏幕框）：以绿勾为中心上下各半高，罩着昵称和副本名两行。"""
        height = self.frame.shape[0]
        middle = (accept.y + accept.height / 2) / height
        return self.box_of_screen(self.REINVITE_TEXT_X[0], middle - self.REINVITE_TEXT_HALF_HEIGHT,
                                  self.REINVITE_TEXT_X[1], middle + self.REINVITE_TEXT_HALF_HEIGHT)

    def _reinvite_card(self, target):
        """这一帧上的组队邀请条：「接受」绿勾在，而且（要核对时）条上写着要打的副本名，
        返回绿勾框；别的副本的邀请和没有邀请条都返回 None。副本名容忍形近字（御魂的「虚无」
        读作「虛无」、妖灵「日和坊」读作「目和坊」）。条上两行字：上面一行是邀请者的昵称
        （后头可能带「跨区」签），下面一行才是副本名；文字带罩着两行，只认副本名那一行——
        昵称里恰好带着要打的副本名不算数。"""
        accept = self.find_one('Invitation_Confirm', threshold=0.7, box=self.B('Invitation_Confirm'))
        if not accept or not target:
            return accept
        height = self.frame.shape[0]
        # 两行以绿勾的中心线分开：昵称在中心线以上，副本名在中心线以下
        middle = (accept.y + accept.height / 2) / height
        name = self._name_regex(target)
        hits = self.ocr(box=self._reinvite_text_box(accept), frame=self.frame) or []
        if any((hit.y + hit.height / 2) / height >= middle and name.search(hit.name or '') for hit in hits):
            return accept
        return None

    def _member_room_or_reinvite(self):
        """队员侧一场打完人还在不在队里，返回现在在哪：
        - 'room'：在房间里。还在原来的队，或者房间散了、接了房主的重新邀请回到他的新房——
          接到的算一个新房间，首场后照例收默认接受这类询问
        - 'battle' / 'settled' / 'prep'：队还在，下一场已经开打（战斗中 / 已结算 / 准备页还没点准备）。
          接邀请时房主手快、人一进房战就开了的也在这里：来不及锁阵容，直接落到这几页
        - None：房间散了，等到头也没等来房主的重新邀请
        房间散了就在原地等邀请条，一出就点「接受」。设了「勾选默认」而条上带着「默认接受」齿轮的，
        先把齿轮连同它引出的确认做完——之后游戏自动接受这位房主的邀请，多半等不到点绿勾；
        房主没开默认邀请的条上没有齿轮，他的邀请每轮都这样手动点。"""
        if self._still_in_room():
            return 'room'
        if self._left_room_for_battle():
            return self._match_fight_page() or 'battle'
        target = self._reinvite_target()

        def landing():
            # 等的这几秒里队长也可能直接开下一场（房间没散，只是上一拍标题没读出来）
            if self._left_room_for_battle():
                return self._match_fight_page() or 'battle'
            if self._room_title_on():
                return 'room'
            return self._reinvite_card(target) or None

        page = self.wait_until(landing, time_out=self.MEMBER_REINVITE_WAIT, settle_time=0,
                               raise_if_not_found=False, post_action=lambda: self.sleep(0.5))
        if not page:
            if target and self.find_one('Invitation_Confirm', threshold=0.7, box=self.B('Invitation_Confirm')):
                self.log_info(f"邀请条上写的不是{target}，不接")
            else:
                self.log_info(f"{self.MEMBER_REINVITE_WAIT} 秒内没有等到房主的重新邀请")
        elif page not in ('room', 'battle', 'settled', 'prep'):
            # 设了「勾选默认」就先确认条上的齿轮。确认过一次的房主之后游戏自动接受、不会再出条；
            # 条上还带着齿轮的是换了房主（或者上一回确认没做成），同样先替他确认
            if self._default_invite_on():
                gear = self.find_one('Member_Confirm', threshold=0.7, box=self.B('Member_Confirm'))
                if gear:
                    self._confirm_default_accept(gear, self.frame)
            box = self.B('Invitation_Confirm')
            clicked = False
            for _ in range(2):
                # 确认过默认接受的游戏可能已经把人放进了房间，邀请条不在了；还在就点「接受」
                hit = self.find_one('Invitation_Confirm', threshold=0.7, box=box)
                if hit:
                    clicked = True
                    self.click_box(hit, after_sleep=1)
                    self.log_info("已接受房主的重新邀请")
                # 点了「接受」后落到了哪：房间画出来了，或者房主手快、人一进房战就开了——来不及锁
                # 阵容，直接落在准备页（还没点准备）、战斗或结算。只认房间标题会把这种落位当成没回到房间
                page = self._invite_landing(self.MEMBER_LANDING_WAIT)
                if page:
                    break
            else:
                self.snapshot('重新邀请-没回到房间')
                self.log_warning('接受了房主的重新邀请却没有回到房间' if clicked
                                 else '邀请条已经不见了，人却没有进入房间')
                return None
            # 经邀请条进的房，不管落在哪一页都算新房间
            self._mark_room_entered()
            self.log_info("已回到房间" if page == 'room' else
                          "接到邀请时房主已经开战" + ("，直接落在准备页" if page == 'prep' else ""))
            return page
        if page == 'room':
            self._mark_room_entered()
            self.log_info("已回到房间")
        return page

    def _lock_team(self, lock: bool = True):
        """同一房间续场时沿用已确认的阵容锁，一间房只认一次。首场要在准备页换队时反过来
        先解锁：自己锁着阵容时开战直接进战斗，不出准备页。"""
        if not self.LOCK_BOX:
            return
        if lock and self._prep_swap_pending():
            lock = False

        def room_lock_state():
            # 等图标画出来的这段时间里房间没了（房主开战、到点自动开战）就不碰锁
            if not self._still_in_room():
                return 'gone'
            return self.lineup_lock_state(self.LOCK_BOX)

        def check_room():
            state = self.wait_until(room_lock_state, time_out=self.LOCK_ICON_WAIT, settle_time=0,
                                    raise_if_not_found=False, post_action=lambda: self.sleep(0.3))
            if not state or state == 'gone':
                return False
            # 等的是本方这把锁的图标。房主视角何时开战自己说了算：点完锁等图标真翻过去，没翻到
            # 补点。队员视角房主随时可能开战：点了就走，不等翻转——没点上也只是后面多走一次准备页
            confirm = 2 if self.room_host_view() else 0
            return self.Lock_team(self.LOCK_BOX, lock=lock, confirm=confirm)

        if lock:
            return self.ensure_lineup_locked(self.LOCK_BOX, scope='room', check=check_room)
        return check_room()

    def _prep_swap_pending(self):
        """本场开战前要不要在准备页换队：组队身份、玩法有这个面板、预设开着且填了队伍名、
        本次运行还没换过。单人不在其列——单人用的是各层专用队伍，在选层页换好了直接进战。"""
        name = str(self.config.get("Team Name") or "").strip()
        return (self.PREP_PRESET_SWAP and self.config.get("UserStatus") != "单人"
                and not self._prep_preset_done
                and bool(self.config.get(self.PRESET_ENABLE_KEY)) and bool(name))

    def _prep_preset_swap(self, wait, passed):
        """等准备页落定（右下亮鼓连两帧可见），在左下「预设」面板换一次出战式神。
        passed(是否点过鼓) 返回真值=这场已经不用等准备页（直接开战、已结算、体力到点），
        不换，下一场再换。返回 (是否继续, 剩余等待秒数)：换队失败按失败收尾，不拿当前
        阵容硬打；这场没赶上准备页时窗口原样留给后面的开战等待。"""
        team_name = self._preset_swap_team()
        began = time.monotonic()
        drum = self.new_ready_drum_check(self.READY_BOX)

        def page():
            if passed(False) or self.battle_entry_state():
                return 'passed'
            return bool(drum()) or None

        def left():
            return max(wait - (time.monotonic() - began), self.TEAM_START_TIMEOUT)

        found = self.wait_until(page, time_out=wait, settle_time=0, raise_if_not_found=False,
                                post_action=lambda: self.sleep(self.BATTLE_POLL_INTERVAL))
        if found is None:
            # 等到头既没出准备页也没进战：这段等待已经花掉，只给后面的开战等待留一小段余量，
            # 不把整个窗口再给一遍（队员侧要两段 300 秒才报未确认进战）
            return True, left()
        if found is not True:
            return True, wait
        if not self.prep_panel_swap(team_name, str(self.config.get("Group Name") or "").strip()):
            self.log_warning(f"{self.PRESET_PAGE_NAME}准备页「预设」面板换队失败（找不到队伍或面板未响应），结束任务")
            self.snapshot(f'{self.PRESET_PAGE_NAME}-准备页预设换队失败')
            # 先点左上箭头回主页（从准备页退出人就出了队，不会退回房间）：通用的回主页认不出这个箭头，
            # 留在准备页收尾会一路等到重启游戏
            self.click_rect_random(self.PREP_BACK_RECT, after_sleep=1)
            self._prep_swap_failed = True
            return False, 0
        self._prep_preset_done = True
        return True, left()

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
                self._mark_room_entered()
                return True
            self.snapshot("建队后未进入协战房间")
            self.log_warning("点创建后未确认进入协战房间")
            return False
        self.log_warning("未找到「不公开/仅邀请」选项")
        return False

    def leader_battle(self):
        """队长/公开组队循环：等人进队（好友全部到齐/公开房任意路人）→ 开战，直至
        次数/时限用完。返回 False 表示没按预定阵容打完（好友到时没到齐、重建失败）。"""
        self.count = 1
        empty_rounds = 0
        done = True
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if self._stamina_recent():
                self._stamina_quit("队长连战")
                break
            state = self._gather_team(returning=self.count > 1)   # 续场：等上一场的好友都回房
            if state is False:
                done = False
                break
            if state == 'limit':
                break
            if state in ('disbanded', None):
                if state is None and not self._public_room():
                    self.log_warning(f"等好友时长 {self._team_wait():g} 秒内好友未全部进队，不带空位开战，"
                                     "退出房间结束任务", notify=True)
                    self.snapshot('队长-等好友超时')
                    done = False
                    break
                # 公开房没人来、或房间被游戏收走（空房约 5 分钟自动离开）：回大厅重建，
                # 连续 EMPTY_ROOM_ROUNDS 轮按收工，避免房间反复空散的无限循环
                empty_rounds += 1
                if empty_rounds >= self.EMPTY_ROOM_ROUNDS:
                    self.log_warning(f"连续 {empty_rounds} 轮等不到人进队，收工", notify=True)
                    break
                self.log_info(f"{'房间已不在' if state == 'disbanded' else '无人入队'}"
                              f"（第 {empty_rounds} 轮），回大厅重建")
                if not self._rebuild_room():
                    done = False
                    break
                continue
            empty_rounds = 0

            self._lock_team()
            self._prepare_and_start_battle()

            if not self._prepare_dungeon_round() or not self._wait_battle_result():
                if self._stamina_recent():
                    self._stamina_quit("队长连战")
                    break
                return False

            self._after_settle()

            # 多人玩法循环期间不休息，避免队友干等
            self.log_info(f"第 {self.count} 次战斗结束 总共{self._attack_total_text} 第 {self.trigger_count} 次战斗")
            self.count += 1
            self.trigger_count += 1

        if self._still_in_room():
            self._exit_with_back_confirm(self.box_of_screen(*self.EXIT_CONFIRM_BOX))
        # 打满/体力收工=任务完成：回主页失败不再把已完成场次翻成 FAIL
        if self.LEADER_EXIT_HOME_AND_BACK:
            self.in_home_and_back()
        else:
            self.Back_Home()
        return done

    def _rebuild_room(self):
        """等不到人的房间作废后重建：人还在房间里就先退房回庭院，再走一遍建队与邀请。"""
        if self._still_in_room():
            self._exit_with_back_confirm(self.box_of_screen(*self.EXIT_CONFIRM_BOX))
        self.in_home_and_back()
        if not (self.dungeon_page() and self.leader_page() and self.invitation()):
            self.log_warning("重建队伍失败")
            return False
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
        """队员模式循环：跟随队长进战与结算，直至次数/时限用完。队长中途离开、本方被提成
        房主时不代为开战，退队：打过就按已完成场次收工，一场没打按失败收尾。"""
        self.count = 1
        # 刚接受邀请时房间可能还在加载：等它画出来再碰阵容锁，首场的解锁才来得及
        # （自己锁着阵容时房主一点「挑战」就直接进战斗，不出准备页，预设换队就要拖到下一场）
        page = self._invite_landing(self.MEMBER_LANDING_WAIT)
        if page != 'room':
            self.log_info("接受邀请时房主已经开战，直接跟上" if page
                          else "接受邀请后没见到协战房间，直接等房主开战")
        promoted = False
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if self._stamina_recent():
                self._stamina_quit("队员跟随")
                break
            # 一场打完房间散了：等房主重新邀请再跟，等满也没有才收工
            if self.count > 1:
                page = self._member_room_or_reinvite()
                if not page:
                    self.log_info("队伍已散，队员收工")
                    break
            # 只有落在房间里（或还没认出来）才碰阵容锁：房主手快、人一进房战就开了的，锁和准备
            # 都已经来不及，也不需要——准备页由下面的单场流程点「准备」，已在战斗里的直接接手
            if page in (None, 'room'):
                self._lock_team()
            state = self._prepare_dungeon_round()
            if state == 'promoted':
                promoted = True
                self.log_info("队长离开了房间，本方接任房主；队员只跟随不代为开战，退队"
                              + ("，按已完成的场次收工" if self.count > 1 else ""))
                break
            if state == 'disbanded':
                self.log_info("队伍已散，队员收工")
                break
            if not state or not self._wait_battle_result():
                if self._stamina_recent():
                    self._stamina_quit("队员跟随")
                    break
                return False

            self._after_settle()

            self.log_info(f"第 {self.count} 次战斗结束 总共{self._attack_total_text} 第 {self.trigger_count} 次战斗")
            self.count += 1
            self.trigger_count += 1

        if promoted:
            self._exit_with_back_confirm(self.box_of_screen(*self.EXIT_CONFIRM_BOX))
        self.Back_Home()
        return not promoted or self.count > 1
