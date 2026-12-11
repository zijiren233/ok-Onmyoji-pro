import re
from src.task_settings import configure_preset_settings, order_settings
from src.tasks.BuffBattleTask import BuffBattleTask

class GoryouRealmTask(BuffBattleTask):
    """御灵副本（HomeBuffMixin 经 BuffBattleTask 入 MRO：加成可主页化在庭院开）。"""
    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
御灵副本（神龙/白藏主/黑豹/孔雀四选一）：任务开头在庭院开加成（加成面板主页化）→ 进探索 →
底栏「御灵」→ 点选配置的御灵 → 开启预设换队时先在页面「队伍预设」面板按队伍名选队并出战
（出战同时替换御魂和队伍，确认后直接进入战斗，失败即结束任务），随后循环点「挑战」打满
次数/时限；场间按伪装休息间隔短休。失败/超时直接结束。"""
    FLOW_CHART = [
        ("start", "启动：战斗-御灵"),
        ("step", "回主页"),
        ("step", "庭院开加成 → 进探索 → 底栏「御灵」→ 确认「御灵|之境」页"),
        ("step", "按配置点对应御灵", "神龙/白藏主/黑豹/孔雀 各自固定区域"),
        ("dec", "开启预设换队?", [
            ("是", [
                ("step", "「队伍预设」面板按队伍名选队 → 点「出战」",
                 "出战同时替换御魂和队伍；确认弹窗点「确定」，确认后直接进战斗；任一步失败结束任务"),
            ]),
            ("否", [
                ("step", "锁定阵容"),
            ]),
        ]),
        ("loop", "战斗循环（挑战次数 / 挑战时限）", [
            ("step", "进入战斗", "预设首场由「出战」开战，其余场次使用锁定阵容点「挑战」"),
            ("step", "首场检测自动战斗，后续标绿标集火"),
            ("step", "等待战斗结算", "失败/超时 → 结束任务"),
            ("step", "场间短休（时间制）"),
        ]),
        ("step", "回主页"),
        ("end", "结束"),
    ]
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "战斗-御灵"
        self.default_config.update({
            "GoryouRealm": "神龙",
            "Preset Enable": False,
            "Team Name": "",
            "Group Name": "",
        })
        self.config_description.update({
            "GoryouRealm": "选择要挑战的御灵：神龙/白藏主/黑豹/孔雀",
            "Preset Enable": "预设换队：开启后进御灵页面在底部「队伍预设」面板按「队伍名」选队并出战，"
                             "出战同时替换御魂和队伍，确认后直接进入战斗；换队失败结束任务。"
                             "未开启预设时锁定当前阵容点「挑战」",
            "Team Name": "要应用的队伍预设名称（游戏内「队伍预设」里的名字）；留空跳过换队，"
                         "锁定当前阵容点「挑战」",
            "Group Name": "队伍预设分组名（可选）：先定位到该分组再找队伍，留空在当前分组里直接找",
        })
        self.config_type.update({
            "GoryouRealm": {
                "type": "drop_down",
                "options": ["神龙", "白藏主", "黑豹","孔雀"],
            },
        })
        configure_preset_settings(self.config_type)
        # 显示顺序：打哪个御灵 → 场数/时限 → 战斗/加成参数 → 拟人留证 → 换队预设
        order_settings(self.default_config,
                       "GoryouRealm",
                       "AttackNumber", "Time Limit", "BattleTime", "Green Enable",
                       "Humanize Enable", "Humanize Min", "Humanize Max", "Evidence Shots",
                       "Buff Enable",
                       "Preset Enable", "Team Name", "Group Name", "翻页上限")
    # 小结名走 SUMMARY_TITLE（run() 统一由 BuffBattleTask 提供）
    SUMMARY_TITLE = "御灵小结"

    # ---------- 换队：御灵页「队伍预设」面板 ----------
    # 入口在页面底部「阴阳术/队伍预设/式神录」图标行；面板居中弹出：左栏分组、
    # 右侧预设卡片列、底部「出战」，与觉醒/御魂选层页同一布局（1920x1080 量取）
    # 右界取 0.65 避开右侧「式神录」左缘「式」字粘连（纯净「队伍预设」conf 1.0）
    PANEL_ENTRY_BOX = (0.56, 0.84, 0.65, 0.90)    # 底部「队伍预设」文字标签
    PANEL_ENTRY_POINT = (0.606, 0.815)            # 「队伍预设」入口图标中心（OCR 框偏低，点图标不点文字框）
    PANEL_GROUP_BOX = (0.315, 0.21, 0.41, 0.81)   # 面板左栏分组按钮列（分组列可见到 y≈0.78 且可滚动）
    PANEL_NAME_BOX = (0.43, 0.215, 0.625, 0.685)  # 面板右侧预设卡片名称列
    PANEL_GO_BOX = (0.52, 0.66, 0.625, 0.745)     # 面板底部「出战」按钮

    def _switch_preset_team(self):
        """在御灵页「队伍预设」面板按「队伍名」选队并点「出战」（需停留在对应御灵详情页）。
        出战同时替换御魂和队伍，确认后直接进入战斗；可选先按「分组名」切分组再找队伍。
        返回 True 表示选队出战成功，False 表示面板任一步失败（调用方按失败收尾，不回落）。"""
        group_name = str(self.config.get("Group Name") or "").strip()
        return self.switch_team_by_page_panel(
            self._preset_team_name(), group_name,
            entry_box=self.PANEL_ENTRY_BOX, entry_point=self.PANEL_ENTRY_POINT,
            group_box=self.PANEL_GROUP_BOX, name_box=self.PANEL_NAME_BOX,
            go_box=self.PANEL_GO_BOX)

    def _run_impl(self):
        self.in_home_and_back()
        self.count = 1
        # buff 主页化：任务开头此刻位于主页（庭院），提前点「加成」灯笼开启配置加成，
        # 探索途中（GoryouRealm_page 进探索大地图后）不再开加成。
        # 实例可能被调度器跨轮复用：上一轮收尾已关加成，这里复位提前开启标记。
        self._buff_early_done = False
        self._open_buff_early()
        if not self.GoryouRealm_page():
            self.log_warning("找不到页面", screenshot=True)
            return False
        if not self.battle():
            self.log_warning("御灵战斗失败")
            return False
        self.Back_Home()
        return True

    def GoryouRealm_page(self):
        if not self.into_explore():
            self.log_warning("未进入探索地图")
            return False
        # buff 主页化：加成已在任务开头于主页（庭院）提前开启（_open_buff_early），探索途中
        # 不再开；加成只在主页操作（buff 主页化最终形态），调用点时序变化也不做探索途中补开
        # 探索底栏默认收起，「御灵」排底栏第 8 位不在画面内（48 号收起态实测模板分 0.328、
        # 49 号展开态 0.966）：先试展开态匹配，收起则点 »（Exploration_Expand）展开再匹配
        def click_goryou():
            if self.wait_click_feature('Exploration_GoryouRealm', threshold=0.7,
                                       box=self.B('bottom'),
                                       raise_if_not_found=False, time_out=1.5, after_sleep=0.8):
                self.log_info("点击御灵")
                return
            if not self.wait_click_feature('Exploration_Expand', threshold=0.8,
                                           box=self.box_of_screen(0.54, 0.91, 0.61, 0.99),
                                           raise_if_not_found=False, time_out=1.5, after_sleep=0.8):
                self.click_rect_random((0.562, 0.93, 0.60, 0.99), after_sleep=0.8)
            if self.wait_click_feature('Exploration_GoryouRealm', threshold=0.7,
                                       box=self.B('bottom'),
                                       raise_if_not_found=False, time_out=3, after_sleep=1):
                self.log_info("点击御灵")
            else:
                self.log_warning("展开底栏后仍未找到御灵入口")

        # 以「御灵之境」标题确认到达（点击被吞补点一次）
        if self.click_entry_confirm(
                click_goryou,
                lambda: self.ocr(match=re.compile("御灵|之境"), box=self.box_of_screen(0.11, 0, 0.24, 0.1)),
                window=6):
            self.log_info("进入御灵页面")
            self.sleep(1)
            if self.config["GoryouRealm"] == "神龙":
                self.click_rect_random((0.11, 0.22, 0.22, 0.53))
            elif self.config["GoryouRealm"] == "白藏主":
                self.click_rect_random((0.36, 0.21, 0.47, 0.52))
            elif self.config["GoryouRealm"] == "黑豹":
                self.click_rect_random((0.58, 0.22, 0.71, 0.54))
            else:
                self.click_rect_random((0.82, 0.22, 0.95, 0.54))
            return True
        self.log_warning("未确认进入御灵页面")
        return False
    def battle(self):
        self.count = 1
        # 首场预设换队：开启预设且填了队伍名时，先在「队伍预设」面板选队出战——出战同时
        # 替换御魂和队伍，确认后直接进战斗（替代点「挑战」）；任一步失败都结束任务，
        # 不允许按当前阵容回落开打。未开启预设或未填名走原锁定 + 「挑战」流程（空名=不换队）。
        first_by_panel = False
        if self._preset_swap_team():   # 填了队伍名才走面板（None=不换队直接锁阵开打）
            if not self._switch_preset_team():
                self.log_warning("御灵页「队伍预设」换队失败，结束任务")
                return False
            first_by_panel = True
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if self._stamina_recent():
                return self._stamina_quit("御灵")
            if first_by_panel and self.count == 1:
                self.log_info("预设出战已直接进入战斗")
            else:
                self.ensure_lineup_locked((0.53, 0.9, 0.63, 1.0))
                if not self.wait_click_ocr(match=re.compile("挑战"), box=self.box_of_screen(0.79, 0.75, 0.93, 0.98),
                                           raise_if_not_found=False, time_out=2, after_sleep=1):
                    self.log_warning("未找到御灵挑战按钮，结束本轮")
                    return False
                self.log_info("进入战斗")
            self.prepare_battle(first_battle=self.count == 1)
            res = self.Find_finish(self.BattleTime)
            if res == 2:
                self.log_warning("战斗失败！！")
                return False
            elif res == 3:
                self.log_warning("战斗超时！！")
                return False

            self._grind_rest("御灵")  # 时间制短休
            self.count += 1
            self.trigger_count += 1
        return True
