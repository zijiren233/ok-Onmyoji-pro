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
    TEAM_ROLES = ("队长", "自动匹配")
    TEAM_WAIT_TIMEOUT = 60
    LOCK_BOX = None  # 石距房间左下角是「发言」。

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
- 「队长」创建仅限邀请的房间，再邀请设置中的好友。每个位置最多等 60 秒，超时后尝试开战。
- 「自动匹配」加入系统匹配的队伍。排队超时会取消匹配。房主未开战或房间解散时，还有场次就重新匹配。
## 阵容
- 开启预设并填写队伍名后，任务先在式神录应用御魂。队伍名留空时沿用当前配置。
- 开启「自动轮换」会尝试打开大厅里的轮换开关。开启失败时沿用游戏当前设置。"""
    FLOW_CHART = [
        ("start", "庭院应用预设御魂并开启加成"),
        ("step", "组队大厅选择石距，检查剩余次数，按设置开启轮换"),
        ("dec", "组队身份", [
            ("队长", [
                ("step", "创建仅限邀请的房间，邀请设置中的好友"),
                ("step", "等待队友入房，点击「挑战」"),
            ]),
            ("自动匹配", [
                ("step", "自动匹配进房，等待开战"),
                ("step", "房主未开战或房间解散时，剩余场次重新匹配"),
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
        self.description = "邀请好友或自动匹配石距队伍，周末挑战愤怒的石距。"
        self._drop_config_keys("Humanize Min", "Humanize Max", "Humanize Enable")
        cap = 1 if self._is_weekend() else 2
        self.default_config.update({
            "Auto Rotation": False,
            "AttackNumber": cap,
        })
        self.config_description.update({
            "UserStatus": "队长建房邀请好友。自动匹配由系统分配队伍。",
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
                       "UserStatus", "Friend 1", "Friend 2", "FindMode",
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
        if not self.invitation():
            self.log_warning("邀请好友失败")
            return False
        return bool(self.leader_battle())

    # ---------- 差异钩子 ----------

    def dungeon_page(self):
        """从庭院进入组队大厅，检查次数后创建石距房间。"""
        self._open_buff_logged()
        if not self.open_hub():
            return False
        if not self.select_target("石距"):
            return False
        if self._hub_badge_veto("石距"):
            return False
        if self.config.get("Auto Rotation"):
            self._toggle_hub_rotation()
        if not self.create_team("石距"):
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

    def create_team(self, item, sub_item=None):
        """在石距的两列建队弹窗确认权限为「不公开」，创建并等待进房。"""
        if not self._open_create_dialog():
            self.snapshot('石距大厅-找不到创建队伍按钮')
            return False
        if not self.wait_ocr(match=re.compile('创建队伍'),
                             box=self.box_of_screen(*self.SEKIJI_DLG_TITLE_BOX),
                             raise_if_not_found=False, time_out=4):
            self.snapshot('石距大厅-创建队伍弹窗未打开')
            return False
        if not self._private_confirmed(box=self.SEKIJI_PRIVATE_BOX,
                                       patch=self.SEKIJI_PRIVATE_CHECK_PATCH):
            self.log_info('权限未勾「不公开」，补点一次')
            self.ocr_and_click(['不公开', '仅邀请'], box=self.box_of_screen(*self.SEKIJI_PRIVATE_BOX),
                               time_out=2, after_sleep=0.6)
            if not self._private_confirmed(box=self.SEKIJI_PRIVATE_BOX,
                                           patch=self.SEKIJI_PRIVATE_CHECK_PATCH):
                self.snapshot('石距大厅-权限设不上不公开')
                return False
        # OCR 可能将体力数字与「创建」读成一条，因此按子串点击。
        if not self.ocr_and_click(['创建'], box=self.box_of_screen(*self.SEKIJI_CREATE_BTN_BOX),
                                  time_out=4, after_sleep=1.5):
            self.snapshot('石距大厅-找不到创建按钮')
            return False
        if not self.wait_ocr(match=re.compile(self.ROOM_TITLE_PATTERN),
                             box=self.box_of_screen(*self.ROOM_TITLE_BOX),
                             raise_if_not_found=False, time_out=8):
            self.snapshot('石距大厅-创建后未进房间')
            return False
        self.log_info('已进入协战房间')
        return True

    def _prepare_and_start_battle(self):
        """队长点击房间的「挑战」。"""
        self._round_entered = False
        if self.wait_click_feature('Challenge_Featrue', threshold=0.7,
                                   box=self.box_of_screen(*self.ROOM_CHALLENGE_BOX),
                                   raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_info("点击挑战")
        else:
            self.log_warning("石距房间找不到「挑战」按钮")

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
