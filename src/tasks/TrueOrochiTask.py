import re

from src.tasks.BaseTeamDungeonTask import BaseTeamDungeonTask


class TrueOrochiTask(BaseTeamDungeonTask):
    """真八岐大蛇的副本入口、协战房间和逐场准备流程。"""

    COUNT_DRIVEN = False  # 只按挑战场数结束，不提供任务总时限。
    SUMMARY_TITLE = "真蛇小结"
    LOCK_BOX = None  # 保留游戏内的阵容锁设置。

    ENTRY_ICON_BOX = (0.01, 0.13, 0.11, 0.34)
    ENTRY_OCR_BOX = (0.00, 0.13, 0.14, 0.36)
    DETAIL_ATTACK_BOX = (0.74, 0.64, 0.85, 0.86)
    ENTER_CONFIRM_BOX = (0.53, 0.55, 0.66, 0.66)
    CREATE_DIALOG_BOX = (0.61, 0.67, 0.78, 0.74)
    CREATE_CLICK = (0.68, 0.80)

    TEAM_WAIT_TIMEOUT = 60    # 每个好友位置的等待秒数
    MEMBER_READY_WAIT = 300   # 队员等队长开战
    LEADER_READY_WAIT = 10    # 队长或单人点击房间挑战后等准备页
    AUTO_READY_FEATURE = 'Trueorochi_Auto_Ready'

    README = """## 真八岐大蛇
一场包含十层挑战。默认完成 1 场，单场最多等待 30 分钟。战斗失败或结算超时会结束任务。
## 组队方式
- 队长从探索地图进入副本，创建仅限邀请的房间并邀请好友。队友未到时最多等 60 秒，再尝试开战。
- 队员在探索地图等待邀请，最多等 5 分钟。入房后由队长开战。
- 单人从副本详情页创建房间，直接挑战。三种身份都可在式神录应用预设御魂，队伍名留空时沿用当前御魂。
## 使用提示
真蛇专属入口、建房确认、准备与最终结算仍缺少完整实战验证。首次使用时请留意这些页面，以及绿标是否落在所选单位。"""
    FLOW_CHART = [
        ("start", "返回庭院"),
        ("dec", "组队身份", [
            ("队长", [
                ("step", "按设置应用御魂和加成，从探索地图进入真蛇"),
                ("step", "点「挑战」建房，选择「不公开」，邀请好友"),
                ("step", "等待队友入房，点击房间「挑战」"),
            ]),
            ("队员", [
                ("step", "按设置应用御魂和加成，进入探索地图"),
                ("step", "接受邀请，等待队长开战"),
            ]),
            ("单人", [
                ("step", "按设置开启加成，从探索地图进入真蛇"),
                ("step", "指定预设时返回庭院应用御魂，再进入副本"),
                ("step", "创建仅限邀请的房间，点击房间「挑战」"),
            ]),
        ]),
        ("loop", "按设置的场数挑战", [
            ("step", "准备鼓持续亮起时点准备，出现「自动准备」时开启。首场开战后确认自动战斗"),
            ("step", "等待最终结算，成功后记录场次"),
        ]),
        ("end", "完成目标场次后返回庭院"),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "周常-战斗-真八岐大蛇"
        self.description = "以队长、队员或单人身份挑战真八岐大蛇，默认完成一场。"
        self.default_config["BattleTime"] = 1800
        self.config_type["BattleTime"] = {"min": 60, "max": 3600}
        self.config_description.update({
            "UserStatus": "队长建房邀请好友，队员等待邀请，单人建房后直接挑战。",
            "AttackNumber": "要完成的场数，默认 1 场。填 0 或留空表示不限场数。战斗失败或超时会结束任务。",
            "BattleTime": "等待一场十层挑战结算的最长时间，默认 1800 秒。",
            "Green Enable": "填 1 至 6 标记对应式神，填 7 标记阴阳师，填 0 关闭绿标。",
            "Preset Enable": "开战前在式神录应用预设御魂。应用失败时结束任务。",
            "Team Name": "式神录中的预设队伍名称。留空时沿用当前御魂。",
        })
        self.config_type.update({
            "Green Enable": {"min": 0, "max": 7},
        })
        # 真蛇有六个式神位置，第七个位置对应阴阳师。
        self.green = {
            1: (0.19, 0.62),
            2: (0.26, 0.77),
            3: (0.39, 0.62),
            4: (0.56, 0.63),
            5: (0.67, 0.71),
            6: (0.75, 0.54),
            7: (0.48, 0.84),   # 7 = 阴阳师
        }
        # 点击区域沿用上游位置，尚缺真蛇战斗全屏截图校准。
        self.green_rects = {
            1: (0.17, 0.58, 0.21, 0.66),
            2: (0.24, 0.73, 0.28, 0.81),
            3: (0.37, 0.58, 0.41, 0.66),
            4: (0.54, 0.59, 0.58, 0.67),
            5: (0.65, 0.67, 0.69, 0.75),
            6: (0.73, 0.50, 0.77, 0.58),
            7: (0.46, 0.80, 0.50, 0.88),   # 7 = 阴阳师
        }
        # 每场确认开战或已结算后才等待十层挑战结果。
        self._round_entered = False

    # ---------- 副本导航 ----------

    def dungeon_page(self):
        """从庭院开启加成，在探索地图进入真蛇，以详情页的「挑战」确认到达（点击被吞补点一次）。"""
        self._open_buff_logged()
        if not self.into_explore():
            self.log_warning("未进入探索地图")
            return False
        self.info_set("步骤", "进入探索页面")

        def click_entry():
            if self.wait_click_feature('Trueorochi', threshold=0.7,
                                       box=self.box_of_screen(*self.ENTRY_ICON_BOX),
                                       raise_if_not_found=False, time_out=6, after_sleep=1.5):
                self.log_info("已点击真蛇入口")
                return
            if self.wait_click_ocr(match=re.compile('真八岐|八岐|大蛇'),
                                   box=self.box_of_screen(*self.ENTRY_OCR_BOX),
                                   raise_if_not_found=False, time_out=3, after_sleep=1.5):
                self.log_info("已通过 OCR 兜底点击真蛇入口")
            else:
                self.log_warning("探索大地图找不到真八岐大蛇入口")

        # 确认进入详情页后才能继续建房；以右下「挑战」可见为准
        if self.click_entry_confirm(
                click_entry,
                lambda: self.find_feature('Trueorochi_Attack_Ocr', threshold=0.7,
                                          box=self.box_of_screen(*self.DETAIL_ATTACK_BOX)),
                window=6):
            self.info_set("步骤", "进入真蛇页面")
            return True
        self.snapshot("真蛇-详情页未确认")
        self.log_warning("未确认进入真蛇详情页（右下「挑战」不可见）")
        return False

    def leader_page(self):
        """在详情页点「挑战」，处理可能出现的确认弹窗后创建仅限邀请的房间。"""
        if not self.wait_click_feature('Trueorochi_Attack_Ocr', threshold=0.7,
                                       box=self.box_of_screen(*self.DETAIL_ATTACK_BOX),
                                       raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_warning("真蛇详情页找不到「挑战」按钮")
            return False
        self.log_info("点击挑战")
        if self.wait_click_ocr(match=re.compile('确定|确认'),
                               box=self.box_of_screen(*self.ENTER_CONFIRM_BOX),
                               raise_if_not_found=False, time_out=4, after_sleep=1):
            self.log_info("已确认进入弹窗")
        if not self.ocr_and_click(['不公开', '仅邀请'],
                                  box=self.box_of_screen(*self.CREATE_DIALOG_BOX)):
            self.log_warning("创建队伍弹窗未找到「不公开/仅邀请」选项")
            return False
        self.log_info("已选择「不公开/仅邀请」")
        self.click_relative(*self.CREATE_CLICK, after_sleep=1)
        # 点创建后以「协战队伍」标题确认进房（与基类/组队大厅同口径），
        # 未进房时失败归因落在建队环节而非下游邀请
        if self._room_title_visible(time_out=8):
            return True
        self.snapshot("真蛇-建队后未进入协战房间")
        self.log_warning("点创建后未确认进入协战房间")
        return False

    # ---------- 开战链（挑战 → 准备 → 自动准备） ----------

    def _click_room_challenge(self):
        """从协战房间发起本场挑战。"""
        if self.wait_click_feature('Challenge_Featrue', threshold=0.7,
                                   box=self.box_of_screen(*self.ROOM_CHALLENGE_BOX),
                                   raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_info("点击挑战")
            return True
        self.log_warning("协战房间找不到「挑战」按钮")
        return False

    def _prepare_and_start_battle(self):
        """队长每场从房间发起挑战。"""
        self._round_entered = False
        if not self._click_room_challenge():
            return
        self.log_info("进入battle")

    def _wait_battle_result(self):
        """本轮已确认战斗或结算界面时才等待最终结果。"""
        if not self._round_entered:
            self.log_warning("真蛇战斗未开启（未点到挑战/准备），本轮按失败处理")
            return False
        return super()._wait_battle_result()

    # ---------- 单人模式 ----------

    def _apply_alone_page_preset(self):
        """单人从详情页返回式神录应用指定御魂，再进副本建房。"""
        if not self.config.get("Preset Enable"):
            return True
        if not self._preset_team_name():
            # 无预设名时可以直接在当前详情页建房。
            self.log_info("开启了预设换队但未填队伍名，跳过御魂应用，按当前配置战斗")
            return True
        self.in_home_and_back()
        if not self._apply_preset_souls():
            return False
        return self.dungeon_page()

    def _enter_solo_battle(self):
        """单人首场建房，每场在房间点击「挑战」。"""
        if self.count == 1 and not self.leader_page():
            return False
        self._round_entered = False
        return self._click_room_challenge()

    def _alone_first_settle(self):
        """单人结算跳过队友邀请。"""
