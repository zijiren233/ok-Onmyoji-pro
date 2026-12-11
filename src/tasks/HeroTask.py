import re

from src.task_settings import configure_preset_settings, order_settings
from src.tasks.BuffBattleTask import BuffBattleTask


class HeroTask(BuffBattleTask):
    """英杰试炼（HomeBuffMixin 经 BuffBattleTask 入 MRO：加成可主页化在庭院开）。"""
    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
英杰试炼挂机打经验本：英杰选「源赖光」走鬼兵演武，选「藤原道长」走传承试炼，循环点「挑战」打满次数/时限。
## 要点
- **加成在主页庭院提前开启**：任务开头直接点庭院「加成」灯笼开加成（加成面板主页化），
  进探索后不再重复开。
- 进英杰页自动识别当前英杰并按配置切换（源赖光/藤原道长）。
- 预设换队：开启后首场进副本详情页时在右下角「队伍预设」面板按「队伍名」选队出战
  （同时替换御魂和队伍，出战直接开战）；换队失败任务结束，不按当前阵容硬打。
- 场间 _grind_rest 时间制短休；连续找不到「挑战」按当日次数用尽收尾。"""
    FLOW_CHART = [
        ("start", "启动：战斗-英杰试炼"),
        ("step", "回主页 → 庭院开加成 → 进探索 → 底栏「英杰试炼」"),
        ("step", "读左下英杰页签，按配置切换英杰", "源赖光 / 藤原道长，识别失败 return False"),
        ("dec", "配置的英杰已在位?", [
            ("是", [
                ("step", "点对应副本进详情页", "源赖光=鬼兵演武，藤原道长=传承试炼"),
            ]),
            ("否", [
                ("step", "左上角切换英杰 → 选择 → 点对应副本进详情页"),
            ]),
        ]),
        ("dec", "开启预设换队且已填队伍名?", [
            ("是", [
                ("step", "「队伍预设」面板换队出战", "按「队伍名」选卡+「出战」（同时替换御魂和队伍，出战直接开战）；失败 → return False"),
                ("sub", "进入 battle 循环（见下）"),
            ]),
            ("否", [
                ("step", "锁定阵容，点「挑战」开战"),
            ]),
        ]),
        ("title", "battle 战斗循环"),
        ("loop", "挑战循环（挑战次数 / 挑战时限）", [
            ("step", "配置预设时首场从预设面板出战", "首次点「挑战」前确认阵容锁"),
            ("step", "首场检测自动，后续 click_green"),
            ("step", "Find_finish 等结算", "失败/超时 → return False"),
            ("step", "_grind_rest 短休（时间制）"),
            ("step", "连续 3 次找不到「挑战」→ 结束", "当日次数用尽/入口异常，防空转"),
        ]),
        ("step", "Back_Home"),
        ("end", "结束"),
    ]

    # 英杰副本详情页右下角「队伍预设」面板几何（assets 12 号面板 / 63 号详情页入口行量取，1920x1080 相对坐标）
    # 入口「队伍预设」与「阴阳术/式神录」同排：OCR 整排确认入口可见，点固定坐标防文字框偏移点空
    _PRESET_ENTRY_BOX = (0.615, 0.82, 0.83, 0.875)
    _PRESET_ENTRY_POINT = (0.724, 0.855)            # 「队伍预设」文字标签中心
    _PRESET_GROUP_BOX = (0.435, 0.21, 0.53, 0.74)   # 面板左栏分组列（整列延伸到 y≈0.726，旧值 0.35 截断分组3-7）
    _PRESET_NAME_BOX = (0.545, 0.19, 0.66, 0.66)    # 预设卡片名（⑪ 道长技能/⑫ 真蛇/⑬ 麒麟/⑭ 金币）
    _PRESET_GO_BOX = (0.62, 0.64, 0.75, 0.73)       # 面板底部「出战」按钮

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "战斗-英杰试炼"
        self.description = ("英杰试炼挂机打经验本：英杰选「源赖光」走鬼兵演武，选「藤原道长」走传承试炼；"
                            "可开启预设换队，进副本详情页后在右下角「队伍预设」面板按「队伍名」选队出战")
        self.default_config.update({
            "Hero": "源赖光",
            "Preset Enable": False,
            "Team Name": "",
            "Group Name": "",
        })
        self.config_description.update({
            "Hero": "选择挑战的英杰：源赖光（鬼兵演武）或藤原道长（传承试炼）",
            "Preset Enable": "预设换队：开启后首场进英杰副本详情页时在右下角「队伍预设」面板按「队伍名」"
                             "选队出战（同时替换御魂和队伍）；换队失败任务结束，不按当前阵容硬打",
            "Team Name": "英杰副本「队伍预设」名字（开启预设换队后按此名字选队并出战；留空跳过换队，按当前阵容战斗）",
            "Group Name": "英杰队伍预设分组名（留空则不切换分组，直接在当前分组里找队伍）",
        })
        self.config_type.update({
            "Hero": {
                "type": "drop_down",
                "options": ["源赖光", "藤原道长"],
            },
        })
        configure_preset_settings(self.config_type)
        # 显示顺序：选哪个英杰 → 场数/时限 → 战斗/加成参数 → 拟人留证 → 换队预设
        order_settings(self.default_config,
                       "Hero",
                       "AttackNumber", "Time Limit", "BattleTime", "Green Enable",
                       "Humanize Enable", "Humanize Min", "Humanize Max", "Evidence Shots",
                       "Buff Enable",
                       "Preset Enable", "Team Name", "Group Name", "翻页上限")
        self.israikou = True

    # 小结名走 SUMMARY_TITLE（run() 统一由 BuffBattleTask 提供）
    SUMMARY_TITLE = "英杰小结"

    def _run_impl(self):
        self.in_home_and_back()
        # buff 主页化：任务开头此刻位于主页（庭院），提前点「加成」灯笼开启配置加成，
        # 探索途中（hero_page 进探索大地图后）不再开加成。
        # 实例可能被调度器跨轮复用：上一轮收尾已关加成，这里复位提前开启标记。
        self._buff_early_done = False
        self._open_buff_early()
        if not self.hero_page():
            return False
        if not self.battle_page():
            return False
        self.Back_Home()
        return True

    def hero_page(self):
        if not self.into_explore():
            self.log_warning("未进入探索地图")
            return False

        # buff 主页化：加成已在任务开头于主页（庭院）提前开启（_open_buff_early），探索途中
        # 不再开；加成只在主页操作（buff 主页化最终形态），调用点时序变化也不做探索途中补开
        # 探索底栏默认收起，「英杰」不在画面内（48 号收起态实测 Exploration_Hero 分 0.3007、
        # 49 号展开态 0.9925）：先试展开态匹配，收起则点 »（Exploration_Expand）展开再匹配
        def click_hero():
            if self.wait_click_feature('Exploration_Hero', threshold=0.7,
                                       box=self.B('bottom'),
                                       raise_if_not_found=False, time_out=1.5, after_sleep=0.8):
                self.log_info("点击英杰试炼")
                return
            if not self.wait_click_feature('Exploration_Expand', threshold=0.8,
                                           box=self.box_of_screen(0.54, 0.91, 0.61, 0.99),
                                           raise_if_not_found=False, time_out=1.5, after_sleep=0.8):
                self.click_rect_random((0.562, 0.93, 0.60, 0.99), after_sleep=0.8)
            if self.wait_click_feature('Exploration_Hero', threshold=0.7,
                                       box=self.B('bottom'),
                                       raise_if_not_found=False, time_out=3, after_sleep=1):
                self.log_info("点击英杰试炼")
            else:
                self.log_warning("展开底栏后仍未找到英杰试炼入口")

        # 以「英杰试炼」标题确认到达（与御灵同款页面家族锚；点击被吞补点一次）
        if self.click_entry_confirm(
                click_hero,
                lambda: self.ocr(match=re.compile("英杰|试炼"), box=self.box_of_screen(0, 0, 0.23, 0.2)),
                window=6):
            self.log_info("进入英杰试炼")
        else:
            self.log_warning("未确认进入英杰试炼页面")
            return False
        res = self.wait_ocr(box=self.box_of_screen(0.02, 0.85, 0.11, 0.99),
                            time_out=6, raise_if_not_found=False)
        if not res:
            self.log_warning("未识别到当前英杰页签")
            return False
        text = str(res)
        if "藤原" in text:
            self.israikou = False
        elif "源氏" in text:
            self.israikou = True
        else:
            self.log_warning(f"未识别到英杰名称: {text}")
            return False

        if self.config["Hero"] == "源赖光" and not self.israikou:
            self.sleep(1)
            self.click_rect_random((0.04, 0.17, 0.08, 0.23))
            if self.wait_ocr(match=re.compile("选择"), box=self.box_of_screen(0.11, 0, 0.23, 0.1),
                         time_out=6,raise_if_not_found=False):
                self.log_info("进入英杰选择")
            else:
                return False
            self.sleep(1)
            self.click_rect_random((0.2, 0.37, 0.29, 0.54))
            self.israikou = True

        if self.config["Hero"] == "藤原道长" and self.israikou:
            self.sleep(1)
            self.click_rect_random((0.04, 0.17, 0.08, 0.23))
            if self.wait_ocr(match=re.compile("选择"), box=self.box_of_screen(0.11, 0, 0.23, 0.1),
                         time_out=6,raise_if_not_found=False):
                self.log_info("进入英杰选择")
            else:
                return False
            self.sleep(1)
            self.click_rect_random((0.46, 0.38, 0.53, 0.59))
            self.israikou = False
        return True

    def battle_page(self):
        if self.israikou:
            if self.wait_click_ocr(match=re.compile("鬼兵|演武|经验"), box=self.box_of_screen(0.05, 0.39, 0.17, 0.76),
                         time_out=6,raise_if_not_found=False):
                # 副本页标题行与「选择英杰」同排（「选择英杰」实测 x 至 0.219），右缘放宽避免切字
                if self.wait_ocr(match=re.compile("鬼兵|演武"), box=self.box_of_screen(0.11, 0, 0.23, 0.1),
                         time_out=6,raise_if_not_found=False):
                    self.log_info("进入鬼兵演武经验副本")
                    return self.battle()
                else:
                    return False
            return False
        else:
            if self.wait_click_ocr(match=re.compile("传承|试炼|经验"), box=self.box_of_screen(0.22, 0.23, 0.32, 0.68),
                         time_out=6,raise_if_not_found=False):
                if self.wait_ocr(match=re.compile("传承|试炼"), box=self.box_of_screen(0.11, 0, 0.23, 0.1),
                         time_out=6,raise_if_not_found=False):
                    self.log_info("进入传承试炼经验副本")
                    return self.battle()
                else:
                    return False
            return False
    def battle(self):
        self.count = 1
        self._no_challenge = 0  # 入口清零连败计数，避免实例复用残留

        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if self._stamina_recent():
                return self._stamina_quit("英杰试炼")
            if self.count == 1 and (team_name := self._preset_swap_team()):
                # 首场用详情页「队伍预设」面板换队出战（同时替换御魂和队伍，出战直接开战）；
                # 应用失败按失败收尾，绝不按当前阵容硬打（未开开关/未填名=不换队直接打）
                group_name = str(self.config.get("Group Name") or "").strip()
                if not self.switch_team_by_page_preset(team_name, group_name=group_name):
                    self.log_warning(f"英杰试炼「队伍预设」面板换队失败（找不到「{team_name}」或面板未响应），结束任务")
                    return False
            else:
                self.ensure_lineup_locked((0.56, 0.86, 0.76, 0.99))
                if not self.wait_click_ocr(match=re.compile("挑战"), box=self.box_of_screen(0.87, 0.79, 0.97, 0.95),
                                           time_out=2, raise_if_not_found=False):
                    self._no_challenge += 1
                    if self._no_challenge >= 3:
                        self.log_warning("连续 3 次找不到「挑战」按钮，结束英杰试炼")
                        return False
                    continue
            self._no_challenge = 0
            self.log_info("进入战斗")

            self.prepare_battle(first_battle=self.count == 1)
            res = self.Find_finish(self.BattleTime)
            if res == 2:
                self.log_warning("战斗失败！！")
                return False
            elif res == 3:
                self.log_warning("战斗超时！！")
                return False
            self._grind_rest("英杰试炼")  # 时间制短休
            self.count += 1
        return True
