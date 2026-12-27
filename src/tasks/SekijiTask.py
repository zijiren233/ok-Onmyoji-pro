"""在组队大厅邀请好友或自动匹配石距队伍。"""
import datetime
import re

from src.task_settings import order_settings
from src.tasks.BaseTeamDungeonTask import BaseTeamDungeonTask
from src.tasks.mixins.matched_room import MatchedRoomBattleMixin
from src.tasks.mixins.team_hub import TeamHubNavigator
from src.tasks.mixins.youkai_card import YoukaiCardMixin
from src.tasks.youkai_guide import attempts_description


class SekijiTask(YoukaiCardMixin, TeamHubNavigator, MatchedRoomBattleMixin, BaseTeamDungeonTask):
    SUMMARY_TITLE = "石距小结"
    TEAM_SESSION = True
    TEAM_ROLES = ("队长", "自动匹配", "公开组队")
    LOCK_BOX = None  # 石距房间左下角是「发言」。
    # 队长私房等好友就位、公开房等任意路人、空房不点「挑战」、房间被收走后重建，
    # 均由基类 leader_battle 与 FriendInviterMixin._gather_team 负责

    ROTATION_BTN_BOX = (0.78, 0.80, 0.97, 0.94)
    ROTATION_KNOB_PATCH = (0.806, 0.854, 0.832, 0.892)
    # 石距建队弹窗只有权限和等级两列。
    SEKIJI_DLG_TITLE_BOX = (0.38, 0.21, 0.62, 0.30)
    SEKIJI_PRIVATE_BOX = (0.30, 0.55, 0.55, 0.65)
    SEKIJI_PRIVATE_CHECK_PATCH = (0.308, 0.572, 0.336, 0.618)
    SEKIJI_CREATE_BTN_BOX = (0.42, 0.66, 0.62, 0.78)

    README = """## 石距
在组队大厅挑战石距，周末自动选择「愤怒的石距」。默认挑战次数为平日 2 场、周末 1 场。
## 组队方式
- 「队长」创建仅限邀请的房间，再邀请设置中的好友。等好友时长内好友全部进队才开战，期间会重发邀请；
  到时仍有人未进队就退出房间结束任务。需要填写好友；不邀请好友请用「公开组队」或「自动匹配」。
- 「自动匹配」加入系统匹配的队伍。排队超时会取消匹配（取消的时候刚好匹配成功的照常进房）；排队中手动停止任务会先取消匹配再回庭院。
  房主未开战或房间解散时，还有场次就重新匹配；
  一场打完房间散了，先等房主重新邀请（20 秒内），接到就回同一个队接着打，等不到再重新匹配——
  回主页、进大厅、排队的路上房主才邀请的也同样接回房，不必非得匹配进别的队。
  接到时房主已经开战的，人会直接落在战斗准备页，任务在那里点「准备」跟上。
  进房时是队员、等人途中房主走了，本方接任房主：有队友入队就点「挑战」替全场开战（空房不点），续场从回到
  房间起最多等 30 秒让上一场的队友回房再开；接任后房里只剩自己、房间又是不公开的（路人进不来），连等 8 秒
  就退房重新匹配。房主不开打、房间解散、接任后没人来，退房重配连续三间房都没能开战就结束任务。
- 「公开组队」建公开房（所有人可进），有路人入队就点「挑战」开战，空房不点；续场从回到房间起最多等 30 秒
  让上一场的队友回房再开，到时按已回房的人开战。无人入队到房间自动离开就重建，连续两轮无人按收工处理。好友配置被忽略。
## 阵容
- 开启预设并填写队伍名后，任务先在式神录应用御魂。队伍名留空时沿用当前配置。
- 开启「自动轮换」会尝试打开大厅里的轮换开关。开启失败时沿用游戏当前设置。"""
    FLOW_CHART = [
        ("start", "庭院应用预设御魂并开启加成"),
        ("step", "组队大厅选择石距，检查剩余次数，按设置开启轮换"),
        ("dec", "组队身份", [
            ("队长", [
                ("step", "创建仅限邀请的房间，邀请设置中的好友"),
                ("step", "等好友全部进队，未到的定期重发邀请", "到时仍有人未进队 → 退出房间，结束任务"),
                ("step", "点击「挑战」"),
            ]),
            ("自动匹配", [
                ("step", "自动匹配进房，等待开战"),
                ("step", "房主未开战或房间解散时，剩余场次重新匹配",
                 "解散后先等房主重新邀请，接到就回房续打；等不到再匹配，路上见到房主的邀请就直接接回房；"
                 "接到时房主已开战，在准备页点「准备」跟上"),
                ("step", "等人途中原房主退出、本方接任房主：有队友入队就点「挑战」替全场开战，空房不点",
                 "房里只剩自己、房间不公开 → 连等 8 秒退房重新匹配；连续三间房没能开战 → 结束任务"),
            ]),
            ("公开组队", [
                ("step", "建公开房（所有人可进）"),
                ("step", "等任意路人入队后点「挑战」，空房不点；无人入队到房间自动离开就重建"),
            ]),
        ]),
        ("loop", "按挑战次数和时限连战", [
            ("step", "开启自动战斗，结算后记录已完成场次"),
        ]),
        ("end", "达到目标、次数用完或体力不足时回庭院"),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "战斗-石距"
        self._hub_room_ready = False
        self.description = "邀请好友、公开组队等路人或自动匹配石距队伍，周末挑战愤怒的石距。"
        self._drop_config_keys("Humanize Min", "Humanize Max", "Humanize Enable")
        cap = 1 if self._is_weekend() else 2
        self.default_config.update({
            "Auto Rotation": False,
            "AttackNumber": cap,
        })
        self.config_description.update({
            "UserStatus": "队长建房邀请好友；自动匹配由系统分配队伍；公开组队建公开房"
                          "等任意路人入队即开战（好友配置被忽略）。",
            "AttackNumber": attempts_description("平日 2 次、周末 1 次"),
            "Auto Rotation": "在石距大厅打开「自动轮换」。开启失败时继续使用游戏当前设置。",
            "Preset Enable": "开战前在式神录应用所选队伍的御魂。应用失败会停止任务。",
            "Team Name": "式神录中的预设队伍名称。留空时沿用当前御魂。",
            "Group Name": "在此分组查找预设队伍。留空时使用当前分组。",
        })
        # 显示顺序：场数/时限 → 战斗/加成参数 → 大厅轮换 → 身份与邀请 → 预设御魂
        order_settings(self.default_config,
                       "AttackNumber", "Time Limit",
                       "BattleTime", "Green Enable", "Evidence Shots", "Buff Enable",
                       "Auto Rotation",
                       "UserStatus", "Friend 1", "Friend 1 Tab", "Friend 2", "Friend 2 Tab", "FindMode",
                       "Team Wait", "Default Invite",
                       "Preset Enable", "Team Name", "Group Name", "翻页上限")

    # ---------- 任务入口 ----------

    @staticmethod
    def _is_weekend():
        return datetime.datetime.now().weekday() >= 5

    def _matched_selected_hook(self):
        """开始匹配前按设置打开轮换，并检查次数是否已用完。"""
        if self.config.get("Auto Rotation"):
            self._toggle_hub_rotation()
        self._hub_badge_veto("石距")

    def _run_impl(self):
        self.in_home_and_back()
        if self.config.get("Preset Enable") and not self._apply_preset_souls():
            return False
        if self.config["UserStatus"] == "自动匹配":
            self._open_buff_logged()
            return bool(self._matched_room_battle(
                match=lambda: self.auto_match("石距", on_selected=self._matched_selected_hook)))
        if not self.dungeon_page():
            if getattr(self, '_attempts_exhausted', False):
                self._attempts_exhausted = False
                self.log_warning("石距今日次数已用完，收工", notify=True)
                self.Back_Home()
                return True
            self.log_warning("进入石距组队房间失败")
            return False
        if not self.leader_page():
            self.log_warning("石距建队后置位异常")
            return False
        # 公开组队：_invite_targets 覆写为空 → invitation/等好友均为 no-op，
        # 等任意路人入队由基类 _gather_team 的公开房等待承担
        if not self.invitation():
            self.log_warning("邀请好友失败")
            return False
        return bool(self.leader_battle())

    # ---------- 差异钩子 ----------

    def _reinvite_target(self):
        """只接石距的重新邀请。"""
        return "石距"

    def _invite_targets(self):
        """公开组队等任意路人入队，不按好友名单等待/邀请。"""
        if self.config["UserStatus"] == "公开组队":
            return []
        return super()._invite_targets()

    def dungeon_page(self):
        """从庭院进入组队大厅，检查次数后创建石距房间（公开组队建公开房）。"""
        self._open_buff_logged()
        if not self.open_hub():
            return False
        if not self.select_target("石距"):
            return False
        if self._hub_badge_veto("石距"):
            return False
        if self.config.get("Auto Rotation"):
            self._toggle_hub_rotation()
        if not self.create_team("石距", public=self.config["UserStatus"] == "公开组队"):
            return False
        self._hub_room_ready = True
        return True

    def leader_page(self):
        """已在大厅完成建队时直接进入邀请阶段。"""
        if getattr(self, "_hub_room_ready", False):
            self._hub_room_ready = False
            self.log_info("石距已在协战房间，跳过场景建队链")
            return True
        return super().leader_page()

    def create_team(self, item, sub_item=None, public=False):
        """在石距的两列建队弹窗按模式确认权限勾选（默认勾「不公开」；public=True
        反而要取消勾选建公开房），创建并等待进房。勾选收敛与创建进房走共享链
        （BuffBattleTask，与经验/金币大厅弹窗、真蛇建队弹窗同口径）。"""
        if not self._open_create_dialog():
            self.snapshot('石距大厅-找不到创建队伍按钮')
            return False
        if not self.wait_ocr(match=re.compile('创建队伍'),
                             box=self.box_of_screen(*self.SEKIJI_DLG_TITLE_BOX),
                             raise_if_not_found=False, time_out=4):
            self.snapshot('石距大厅-创建队伍弹窗未打开')
            return False
        if not self._set_private_checked(self.SEKIJI_PRIVATE_BOX, self.SEKIJI_PRIVATE_CHECK_PATCH,
                                         checked=not public, snapshot_prefix='石距大厅'):
            return False
        return self._click_create_and_enter_room(self.SEKIJI_CREATE_BTN_BOX, snapshot_prefix='石距大厅')

    # ---------- 大厅「自动轮换」开关 ----------

    def _toggle_hub_rotation(self):
        """打开自动轮换并检查开关状态。失败时保留当前设置。"""
        if self._hub_rotation_on():
            self.log_info("石距自动轮换已开启")
            return True
        if not self.ocr_and_click(['自动轮换'], box=self.box_of_screen(*self.ROTATION_BTN_BOX),
                                  time_out=3, after_sleep=1):
            self.log_info("未找到「自动轮换」按钮（页面异常），按原状继续")
            return False
        if self._hub_rotation_on():
            self.log_info("已开启石距自动轮换")
            return True
        self.log_warning("「自动轮换」开启未生效（可能未配置轮换式神），不影响流程继续")
        return False

    def _hub_rotation_on(self):
        """先定位轮换开关，再按旋钮区域的白色和蓝色占比判断状态。"""
        if not self.ocr(match=re.compile('自动轮换'), box=self.box_of_screen(*self.ROTATION_BTN_BOX)):
            return False
        frame = getattr(self, 'frame', None)
        if frame is None:
            return False
        fh, fw = frame.shape[:2]
        x1, y1, x2, y2 = self.ROTATION_KNOB_PATCH
        patch = frame[int(y1 * fh):int(y2 * fh), int(x1 * fw):int(x2 * fw)].astype(int)
        if patch.size == 0:
            return False
        b, g, r = patch[..., 0], patch[..., 1], patch[..., 2]
        white = ((b > 200) & (g > 200) & (r > 200)).mean()
        blue = ((b > r + 40) & (b > 90)).mean()
        return bool(white > 0.08 or blue > 0.22)
