import re

from src.task_settings import order_settings, show_when
from src.tasks.BaseTeamDungeonTask import BaseTeamDungeonTask
from src.tasks.mixins.team_hub import TeamHubNavigator


class AwakeTask(TeamHubNavigator, BaseTeamDungeonTask):
    """觉醒之塔：组队/单人/队员骨架复用 BaseTeamDungeonTask，本类保留副本导航差异。

    基类默认参数（锁区域、邀请框、等好友时长、结束走 in_home_and_back 等）即觉醒流程，
    无需再覆写。
    队长组队一律走组队大厅（组队入口配置删除，能走大厅的全部走大厅）：
    庭院底栏「组队」进大厅左列选属性塔项+层建队（觉醒在左列按属性分项
    「觉醒业火轮/风转符/水灵鲤/天雷鼓」，各有层列二级；右下创建队伍同位）。
    大厅路无「智能匹配」：觉醒页底部只有 刷新/创建队伍，无匹配按钮，不提供匹配身份。
    组队身份首场的战斗准备页换队、队员接重新邀请等与御魂同一条链（PREP_PRESET_SWAP）。
    加成在任务开头于庭院开（BuffBattleTask 混入的 HomeBuffMixin 场景自适应入口；
    显式声明 HomeBuffMixin 会与基类 MRO 冲突，故不在此列出），探索路径不再碰加成。
    单人模式必须进场景（选层页挑战），不受大厅定版影响。
    """
    # 页面「队伍预设」面板尚未接入时告警用的页面名
    PRESET_PAGE_NAME = "觉醒"
    SOLO_LOCK_BOX = (0.53, 0.90, 0.59, 0.97)
    # 组队身份的战斗准备页与御魂是同一个页面（协战房间也逐项同位：标题、阵容锁、自动挑战、
    # 挑战键）：首场在左下「预设」面板换一次出战式神。入口是读「预设」两个字定位的，读不到
    # 不盲点，按换队失败结束任务并留证，不会带着没换的阵容开打
    PREP_PRESET_SWAP = True

    # 运行小结标题
    SUMMARY_TITLE = "觉醒小结"

    # 大厅左列属性塔项与「Awake」配置值的映射（四项，各有层列二级）
    AWAKE_HUB_ITEMS = {
        "火": "觉醒业火轮",
        "风": "觉醒风转符",
        "水": "觉醒水灵鲤",
        "雷": "觉醒天雷鼓",
    }
    # 四个属性塔各用各的阵容：所选属性可填专用队伍名，单人选层页换队时优先用它
    VARIANT_OPTION = "Awake"
    VARIANT_TEAMS = {"火": "Fire Team", "风": "Wind Team", "水": "Water Team", "雷": "Thunder Team"}

    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
觉醒之塔（火/风/水/雷四属性，壹层/拾层可选）：队长组队、队员跟随、单人三种模式。
确认阵容锁定后可连续挑战。点过准备后，下次开战前重新检查阵容锁。
## 要点
- 加成在任务开头于**庭院**开启（加成面板主页化），进探索后不再重复开。
- 队长模式等好友全部进队才开战：等好友时长内未到的好友会定期重发邀请，到时仍有人未进队就退出房间结束任务，不带空位开战。需要填写好友；空房的「挑战」开不了战，没填好友会提示并结束。续场同样等上一场的好友都回到房间才开下一场。
- 队长组队一律走组队大厅：庭院底栏点「组队」进大厅左列选属性塔（火=觉醒业火轮/
  风=觉醒风转符/水=觉醒水灵鲤/雷=觉醒天雷鼓）+所选层建队（不公开默认已勾，复核
  一遍）。觉醒大厅项无「智能匹配」（底部只有 刷新/创建队伍），不提供匹配身份。
  任一步失败即结束不回落。注意：选「壹层」时目标在二级层列的可见范围之外会直接
  失败（二级列滚动暂不支持，拾层实测可见）。
- 队员原地等待队长邀请，不进入探索页面。队长开了默认邀请时，首场后房主的邀请条上挂着「默认接受」齿轮，
  按「默认邀请」设置确认一次或不碰（确认后游戏自动接受这位队长的邀请）；条上没有齿轮的，队长的邀请每轮手动点「接受」。
  每场打完房间散了就等队长重新邀请，接到回房续打，等满 20 秒没有按散队收工。
  接到时队长已经开战的，人会直接落在战斗准备页，任务在那里点「准备」跟上。
  队长中途离开、本方被提成房主时不代为开战，退队收工。
- 觉醒选层页有「队伍预设」选队出战（同时替换御魂和队伍）：单人模式选层后自动按
  队伍名换队，失败即结束任务；火/风/水/雷可各填专用队伍名，留空时使用通用队伍名。
  队长/队员模式先在式神录按通用队伍名应用御魂，每轮任务的首场再在战斗准备页左下「预设」
  面板换成同一队伍的出战式神，之后锁定阵容续场；任一步失败即结束任务。
- 属性/层数由下拉配置决定，页内按 OCR 导航。"""
    FLOW_CHART = [
        ("start", "启动：战斗-觉醒"),
        ("dec", "身份（队长/队员/单人）?", [
            ("队长", [
                ("title", "队长流程"),
                ("step", "庭院开加成 → 底栏「组队」进大厅 → 左列选属性塔+所选层 → 创建队伍"
                 "（不公开默认已勾，复核一遍）→ 邀请好友"),
                ("step", "等好友全部进队，未到的定期重发邀请", "到时仍有人未进队 → 退出房间，结束任务"),
                ("loop", "战斗循环（挑战次数 / 挑战时限）", [
                    ("step", "在协战房间处理阵容锁 → 点击挑战"),
                    ("note", "开启了预设换队：首场先解锁阵容，进战斗准备页后在左下「预设」面板换成指定队伍的出战式神，之后锁定阵容续场"),
                    ("step", "首场检测自动，后续 click_green"),
                    ("step", "Find_finish 等结算", "失败/超时 → return False"),
                    ("step", "首场后：默认邀请弹窗（按设置勾选「默认」或不勾 → 「确定」）"),
                ]),
                ("step", "Back → 确认 → Home_Button → in_home_and_back"),
            ]),
            ("单人", [
                ("title", "单人流程"),
                ("step", "庭院开加成 → 觉醒之塔 → 选属性/层数"),
                ("step", "开启预设时：选层页「队伍预设」面板按队伍名选队出战",
                 "换队失败 → return False；未开启预设直接走原流程"),
                ("loop", "战斗循环（挑战次数 / 挑战时限）", [
                    ("step", "在选层页锁定阵容 → 点「挑战」→ 首场检测自动"),
                    ("step", "Find_finish 等结算", "失败/超时 → return False"),
                    ("step", "首场后：队长邀请弹窗处理"),
                ]),
                ("step", "Back → 确认 → Home_Button → in_home_and_back"),
            ]),
            ("队员", [
                ("title", "队员流程"),
                ("step", "庭院开加成 → 原地等队长邀请（Invitation_Confirm，300s）"),
                ("dec", "收到邀请?", [
                    ("是", [
                        ("step", "Member_battle：跟随进战",
                         "首场检测自动；邀请条上带「默认接受」齿轮（队长开了默认邀请才有）的按「默认邀请」设置确认一次、"
                         "之后自动接受；没有齿轮的每轮手动点「接受」"),
                        ("note", "开启了预设换队：首场在战斗准备页左下「预设」面板换成指定队伍的出战式神"),
                        ("step", "每场打完房间散了就等队长重新邀请，接到回房续打，等不到收工",
                         "队长中途离开、本方被提成房主时不代为开战，退队收工"),
                    ]),
                    ("否", [
                        ("step", "等待邀请超时 → return False"),
                    ]),
                ]),
            ]),
        ]),
        ("end", "结束"),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "战斗-觉醒"
        self._hub_room_ready = False

        self.default_config.update({
            "Awake": "火",
            "Awake Zones": "拾层",
            "Fire Team": "",
            "Wind Team": "",
            "Water Team": "",
            "Thunder Team": "",
        })
        self.config_description.update({
            "Awake": "挑战的属性塔：火=觉醒业火轮、风=觉醒风转符、水=觉醒水灵鲤、雷=觉醒天雷鼓；"
                     "各属性可配专用队伍名（仅单人换队时使用）",
            "Fire Team": "业火轮专用队伍预设名称（游戏内「队伍预设」里的名字），留空则使用通用队伍名",
            "Wind Team": "风转符专用队伍预设名称，留空则使用通用队伍名",
            "Water Team": "水灵鲤专用队伍预设名称，留空则使用通用队伍名",
            "Thunder Team": "天雷鼓专用队伍预设名称，留空则使用通用队伍名",
            "Team Name": "通用队伍预设名称：所选属性未配置专用队伍名时使用；留空跳过换队/御魂应用，"
                         "按当前阵容与配置战斗",
        })
        self.config_type.update({
            "Awake": {
                "type": "drop_down",
                "options": ["火", "风", "水", "雷"],
            },
            "Awake Zones": {
                "type": "drop_down",
                "options": ["拾层", "壹层"],
            },
        })
        # 属性/层数是「打什么」的核心选择：独立成行置顶，不再缩进在身份选项下；
        # 队员跟随房主的塔，不选层（仅队长/单人可见）
        for key in ("Awake", "Awake Zones"):
            show_when(self.config_type, key, "UserStatus",
                      condition=lambda cfg: cfg.get("UserStatus") != "队员")
        self._configure_variant_teams()
        # 觉醒大厅无匹配按钮（实测底行只有 刷新/创建队伍），基类共享描述里的
        # 「自动匹配」注记在本任务界面上不适用，覆写为本任务口径
        self.config_description.update({
            "UserStatus": "身份：队长=大厅建队邀请好友；队员=原地等待队长邀请；单人=独自挑战"
                          "（觉醒大厅无匹配入口，无「自动匹配」选项）",
        })
        # 显示顺序：属性/层数（专用队伍行缩进其下）→ 场数/时限 → 战斗/加成参数 → 身份邀请
        # （拟人缩进在「单人」下）→ 换队预设
        order_settings(self.default_config,
                       "Awake", "Awake Zones", "Fire Team", "Wind Team", "Water Team", "Thunder Team",
                       "AttackNumber", "Time Limit", "BattleTime", "Green Enable",
                       "Evidence Shots", "Buff Enable",
                       "UserStatus", "Friend 1", "Friend 1 Tab", "Friend 2", "Friend 2 Tab",
                       "FindMode", "Team Wait", "Default Invite",
                       "Humanize Enable", "Humanize Min", "Humanize Max",
                       "Preset Enable", "Team Name", "Group Name", "翻页上限")

    def awake_page(self):
        # buff 主页化：任务开头在庭院开加成（此时未进探索，HomeBuffMixin 自适应走
        # 庭院「加成」灯笼入口），进探索后不再碰加成
        if self.open_buff(self.config.get("Buff Enable", [])):
            self.log_info("open buff")
        else:
            self.log_info("not open buff")

        if not self.click_explore_entrance(time_out=6):  # 部分皮肤下 Home_Explore 模板匹配不到，统一走探索入口点击
            self.log_warning("找不到探索入口（Home_Explore/Fox_Home_Explore）")
        self.info_set("步骤", "进入探索页面")

        if self.wait_click_feature('Exploration_Awake', threshold=0.7,
                                        box=self.B('bottom'),
                                        raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_info("Exploration_Awake")
        elif self.ocr_and_click(['觉醒','材料'],1,box=self.box_of_screen(0.03, 0.88, 0.19, 0.99)):
            # 兜底框覆盖底栏「觉醒材料」文字（48 号截图实测 x≈0.1135-0.19，旧版底栏在 x≈0.05）；
            # 右缘 0.19 是硬边界：底栏标签会被 OCR 合并成一行「觉醒材料妖气探索结界突破…」，
            # 放宽到 0.30 会在合并框内随机点击点进相邻入口（实测仅 ~1/3 命中真标签）
            self.log_info("已点击「觉醒/材料」入口")
        else:
            self.log_info('找不到觉醒 ')
            return False

        if not self.wait_ocr(match=re.compile("觉醒|之塔"), box=self.box_of_screen(0.11, 0, 0.24, 0.1), time_out=6):
            # 25 号截图：觉醒之塔标题在左上 (0.11-0.17, 0-0.1)；未确认页面前禁止盲点属性坐标
            self.log_warning("未确认觉醒之塔页标题，进入觉醒失败")
            return False
        # 属性四宫格 y≈0.34 一线固定位：火 0.094-0.242 /
        # 风 0.325-0.483 / 水 0.565-0.717 / 雷 0.804-0.950，四点全落对应面板、边距≥0.024
        if self.config["Awake"] == "火":
            self.click_relative(0.15,0.34)
            self.sleep(1)
        if self.config["Awake"] == "风":
            self.click_relative(0.4,0.34)
            self.sleep(1)
        if self.config["Awake"] == "水":
            self.click_relative(0.63,0.34)
            self.sleep(1)
        if self.config["Awake"] == "雷":
            self.click_relative(0.86,0.34)
            self.sleep(1)
        if self.config["Awake Zones"] == "壹层":
            # 25b：层列表列 x≈0.10-0.16，壹层 y≈0.145-0.195；先回顶再点选
            self._swipe(0.11, 0.22,0.11, 0.69,  0.5)
            self._swipe(0.11, 0.22,0.11, 0.69,  0.5)
            self.sleep(0.5)
            return self._pick_layer('壹层', (0.11, 0.22, 0.11, 0.69),
                                    box=self.box_of_screen(0.05, 0.1, 0.21, 0.26))
        elif self.config["Awake Zones"] == "拾层":
            # 25c：列表到底后拾层 y≈0.885-0.935；需至少滚动 4 行，惯性不足时补滑重试
            self._swipe(0.11, 0.69, 0.11, 0.22, 0.5)
            self._swipe(0.11, 0.69, 0.11, 0.22, 0.5)
            self.sleep(0.5)
            return self._pick_layer('拾层', (0.11, 0.69, 0.11, 0.22),
                                    box=self.box_of_screen(0.05, 0.67, 0.21, 0.96))
        return False

    def _pick_layer(self, name: str, swipe: tuple[float, float, float, float], box) -> bool:
        """OCR 点选层项；未命中按原方向补滑重试（列表滚动惯性有波动，
        靠补滑保证目标层进入可视区，25b/25c 实测列表列 x≈0.10-0.16）。"""
        for attempt in range(3):
            if attempt:
                self._swipe(*swipe, 0.5)
                self.sleep(0.5)
            if self.ocr_and_click(name, 1, box=box, time_out=2):
                self.log_info(name)
                return True
        self.log_warning(f'找不到{name}')
        return False

    # ---------- 队长组队大厅路 ----------

    def dungeon_page(self):
        """基类 _run_impl 的副本导航钩子：队长一律走组队大厅建队链（庭院开加成 →
        底栏「组队」→ 左列选属性塔项+所选层 → 创建队伍），单人保持原觉醒选层页
        导航（单人必须进场景）。大厅链任一步失败即 False，不回落（失败即败口径；
        此时仍在庭院/大厅，由基类统一收尾）。建队成功后置 _hub_room_ready，
        leader_page 据此跳过场景建队链直接交给 invitation()。
        觉醒大厅项无「智能匹配」按钮，不提供匹配身份。"""
        if self.config["UserStatus"] == "队长":
            if self.open_buff(self.config.get("Buff Enable", [])):
                self.log_info("open buff")
            else:
                self.log_info("not open buff")
            item = self.AWAKE_HUB_ITEMS[self.config["Awake"]]
            layer = self.config["Awake Zones"]
            if not self.open_hub():
                return False
            if not self.select_target(item, layer):
                return False
            if not self.create_team(item, layer):
                return False
            self._hub_room_ready = True
            return True
        return self.awake_page()

    def leader_page(self):
        """大厅路已在协战房间（dungeon_page 内建队完成）：跳过场景「组队→创建队伍」
        链，直接进入邀请阶段；单人路原样走基类逻辑。"""
        if getattr(self, "_hub_room_ready", False):
            self._hub_room_ready = False
            self.log_info("大厅路已在房间，跳过场景建队")
            return True
        return super().leader_page()

    def _reinvite_target(self):
        """队员只接觉醒的重新邀请；层随队长，不核对到层。"""
        return "觉醒"
