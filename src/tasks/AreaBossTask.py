import re
import time

from ok import TaskDisabledException

from src.task_settings import configure_preset_settings, order_settings
from src.tasks.BaseBattleTask import BaseBattleTask
from src.tasks.stop_navigation import default_return_action, queue_return_home


class AreaBossTask(BaseBattleTask):
    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
地域鬼王每日挑战：按配置筛选页签（悬赏/热门/最新/征服/收藏），三只鬼王按 1→2→3 轮换挑战
（1 级锁定阵容自动战斗即可）；建议锁定阵容（打鬼王限定式神）。
## 要点
- 筛选页已开时直点配置页签；没开 → 点「筛选」按钮（模板优先、OCR 兜底）再点页签。
- 预设换队：开启后首场选定鬼王时在右侧「队伍预设」面板按「队伍名」选队出战（同时替换御魂和队伍，
  可选先切「分组名」）；换队失败直接结束任务，不按当前阵容硬打；后续场次直接锁定阵容点「挑战」。
- 三只鬼王按 1→2→3 轮换挑战；每日挑战完成后自动关弹窗收尾。"""
    FLOW_CHART = [
        ("start", "启动：日常-战斗-地域鬼王"),
        ("step", "进探索 → 底栏「地域鬼王」入口（模板优先，OCR 兜底）"),
        ("loop", "挑战循环（挑战次数 / 挑战时限）", [
            ("step", "筛选页已开 → 直点配置的页签", "没开 → 点「筛选」按钮（模板/OCR）再点页签"),
            ("step", "轮换点鬼王行：第 N 场 = (N-1)%3+1 行", "三只鬼王轮换，越界取模"),
            ("dec", "首场且开启「预设换队」?", [
                ("是", [
                    ("step", "右侧「队伍预设」面板换队出战", "按「分组名」（可选）与「队伍名」选卡+「出战」并点确认弹窗；换队失败直接结束（未填队伍名=不换队直接打）"),
                    ("step", "面板收起后若仍见「挑战」则锁定并点击开战", "若「出战」已直接进战斗则直接衔接战斗检测"),
                ]),
                ("否", [
                    ("step", "锁定阵容并点「挑战」", "未找到「挑战」（如当日已打完）直接结束"),
                ]),
            ]),
            ("step", "首场检测自动战斗，后续点绿标"),
            ("step", "等待战斗结算", "失败或超时直接结束"),
            ("step", "关闭「今日挑战完成」弹窗", "找不到则回主页结束"),
        ]),
        ("step", "返回主页"),
        ("end", "结束"),
    ]

    # ---------- 换队：鬼王详情页右侧「队伍预设」面板 ----------
    # 02/03/04/05（已通关 4 按钮）与 71（未通关 3 按钮）截图（1920x1080）量取：入口在右缘
    # 竖排图标栏，但两种详情页按钮数不同导致「队伍预设」整格 y 位置漂移（实测 conf 1.0
    # 中心分别为 (0.944,0.561)/(0.944,0.443)）——固定点击点会点空，改点 OCR 命中框中心
    # （基类 entry_point=None 支持），搜索框纵向加宽同时罩住两态
    _PRESET_ENTRY_BOX = (0.895, 0.375, 0.995, 0.635)   # 右缘「队伍预设」文字 OCR 框（罩 3/4 按钮两态）
    _PRESET_GROUP_BOX = (0.475, 0.325, 0.570, 0.850)   # 面板左栏分组列（默认分组/分组2… 整列覆盖）
    _PRESET_NAME_BOX = (0.585, 0.325, 0.765, 0.775)    # 预设卡片队名区域（右界避开背景评分与卡头图标）
    _PRESET_GO_BOX = (0.675, 0.778, 0.775, 0.842)      # 面板底部「出战」按钮
    _PRESET_SCROLLBAR = (0.885, 0.896, 0.378, 0.728)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-战斗-地域鬼王"

        self.default_config.update({
            "Area Boss": "悬赏",
            # 每日三只鬼王 1→2→3 轮换（README/流程图承诺），默认打满一轮
            "AttackNumber": 3,
            "Preset Enable": False,
            "Team Name": "",
            "Group Name": "",
        })
        self.config_description.update({
            "Area Boss": "要挑战的鬼王筛选页签：悬赏/热门/最新/征服/收藏；页内三只鬼王按 1→2→3 轮换挑战",
            "Preset Enable": "预设换队：开启后首场选定鬼王时在右侧「队伍预设」面板按「队伍名」选队出战（同时替换御魂和队伍）；换队失败直接结束任务，不按当前阵容硬打",
            "Team Name": "要应用的队伍预设名称（开启预设换队后按此名字在「队伍预设」面板选队并出战；留空跳过换队，按当前阵容战斗）",
            "Group Name": "队伍预设分组名（可选）：先定位到该分组再找队伍，留空则不切换分组、直接在当前分组里查找",
        })
        self.config_type.update({
            "Area Boss": {
                "type": "drop_down",
                "options": ["悬赏", "热门", "最新", "征服", "收藏"],
            },
        })
        configure_preset_settings(self.config_type)
        # 显示顺序：打哪类鬼王 → 场数/时限 → 战斗/拟人参数 → 换队预设
        order_settings(self.default_config,
                       "Area Boss",
                       "AttackNumber", "Time Limit", "BattleTime", "Green Enable",
                       "Humanize Enable", "Humanize Min", "Humanize Max", "Evidence Shots",
                       "Preset Enable", "Team Name", "Group Name", "翻页上限")

    def run(self):
        self._humanize_reset()
        t0 = time.time()
        owner = getattr(self.executor, 'current_task', None)
        try:
            self.in_home_and_back()
            if not self.AreaBoss_page():
                self.log_warning("找不到鬼王页面")
                return False
            if not self.Battle():
                self.log_warning("地域鬼王挑战失败")
                return False
            self.sleep(1)
            self.Back_Home()
            return True
        except TaskDisabledException:
            queue_return_home(self, owner, default_return_action, self.name)
            raise
        finally:
            self.log_summary(t0, "鬼王小结")

    def AreaBoss_page(self):
        """进探索大地图后点底栏「地域鬼王」，以筛选按钮可见确认到达鬼王页（被吞补点一次）。"""
        if not self.into_explore():
            self.log_warning("未进入探索地图")
            return False

        def click_area_boss():
            if self.wait_click_feature('Exploration_AreaBoss', threshold=0.7,
                                       box=self.B('bottom'),
                                       raise_if_not_found=False, time_out=6, after_sleep=1):
                self.log_info("探索 AreaBoss")
                return
            if self.ocr_and_click(['地域', '鬼王'], 1, box=self.box_of_screen(0.48, 0.94, 0.55, 0.98)):
                self.log_info("已点击「地域鬼王」入口")
            else:
                self.log_warning("未找到「地域鬼王」入口")

        # 筛选按钮仅鬼王页可见（Battle 首轮页签步骤依赖它），作为到达判据
        if self.click_entry_confirm(
                click_area_boss,
                lambda: self.find_one('Areaboss_Filter', threshold=0.7, box=self.B('Areaboss_Filter')),
                window=4):
            self.info_set("步骤", "进入探索页面")
            return True
        self.log_warning("未确认进入地域鬼王页面")
        return False

    def _boss_daily_cap_toast(self, time_out=2.5):
        """挑战后探测「每日最多挑战1个鬼王」上限 toast（双 toast 叠现），
        命中=今日次数用尽，按正常完成收尾（按钮仍可见但不会再开局）。"""
        return bool(self.wait_ocr(match=re.compile('每日最多挑战'),
                                  box=self.box_of_screen(0.38, 0.29, 0.82, 0.68),
                                  raise_if_not_found=False, time_out=time_out))

    def Battle(self):
        self.log_info("进入battle")
        self.count = 1
        self.trigger_count = 1  # 任务实例跨次启动复用，不重置会在第二次运行首战越界
        # 悬赏页签顶部多出「每日悬赏奖励0/1」横条且卡片无底部条件栏，三行「挑战」按钮 Y 坐标与热门/收藏不同（补2 vs 补1/补3）
        if self.config["Area Boss"] == "悬赏":
            group_rows = {
                1: (0.84, 0.38, 0.90, 0.48),
                2: (0.84, 0.55, 0.90, 0.65),
                3: (0.84, 0.72, 0.90, 0.82),
            }
        else:
            group_rows = {
                1: (0.84, 0.32, 0.90, 0.42),
                2: (0.84, 0.53, 0.90, 0.63),
                3: (0.84, 0.75, 0.90, 0.84),
            }
        tab = self.config["Area Boss"]
        tab_pattern = f"^{re.escape(tab)}$"
        # 「收藏」页签位于筛选栏底端（y≈0.90）；限定下半段可与详情页右缘
        # 上部 y≈0.32 处的「收藏/已收藏」按钮物理隔离，避免残留在详情页时误点
        tab_box = (self.box_of_screen(0.92, 0.78, 0.97, 0.96)
                   if tab == "收藏" else self.B('Areaboss_Filter_Page'))
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if self._stamina_recent():
                return self._stamina_quit("地域鬼王")
            # 筛选页已开时直点配置的页签
            if self.ocr_and_click(tab_pattern, 0.5, time_out=2, box=tab_box):
                self.log_info(f"已点击「{tab}」页签")
            else:
                if self.wait_click_feature('Areaboss_Filter', threshold=0.7,
                                            box=self.B('Areaboss_Filter'),
                                            raise_if_not_found=False, time_out=5, after_sleep=1):
                    self.log_info("打开地域鬼王筛选")
                    self.info_set("步骤", "选择鬼王")
                elif self.ocr_and_click(['筛','选'],time_out=5,box=self.B('Areaboss_Filter')):
                    self.log_info("已点击「筛选」按钮")
                if not self.wait_click_ocr(match=re.compile(tab_pattern), box=tab_box,
                                           time_out=3, raise_if_not_found=False):
                    self.log_warning(f"未找到地域鬼王「{tab}」页签，结束挑战")
                    return False
            self.sleep(1)
            self.click_rect_random(group_rows[(self.trigger_count - 1) % 3 + 1])  # 三只鬼王轮换，越界取模

            if self.count == 1 and (team_name := self._preset_swap_team()):
                # 首场在鬼王详情页右侧「队伍预设」面板换队出战（同时替换御魂和队伍）；
                # 应用失败按失败收尾，绝不按当前阵容硬打（未开开关/未填名=不换队直接打）
                group_name = str(self.config.get("Group Name") or "").strip()
                if not self.switch_team_by_page_preset(team_name, group_name=group_name,
                                                       scrollbar=self._PRESET_SCROLLBAR):
                    self.log_warning(f"地域鬼王「队伍预设」面板换队失败（找不到「{team_name}」或面板未响应），结束任务")
                    return False
                # 面板「出战」收起后若仍停留在详情页（可见「挑战」鼓），补锁并点击开战；
                # 若「出战」已直接进入战斗，短超时未见「挑战」则直接衔接战斗检测
                if challenge := self.wait_ocr(match=re.compile('挑战'),
                                              box=self.box_of_screen(0.85, 0.71, 0.95, 0.82),
                                              raise_if_not_found=False, time_out=2):
                    # 换队当场可能重置锁态：补锁等翻转确认（confirm=2 防双击回翻）
                    self.Lock_team((0.86, 0.88, 1, 1), confirm=2)
                    self.click_box(challenge[0], after_sleep=0.5)
                    self.log_info("换队后检测到「挑战」按钮，已锁定并点击开战")
                    if self._boss_daily_cap_toast():
                        self.log_info("鬼王今日次数已达上限，今日地域鬼王完成")
                        return True
                else:
                    self.log_info("换队出战后未见「挑战」按钮，按已直接进入战斗继续")
            else:
                # 无换队的续场：自动确认成功后沿用已锁阵容，不再每场重检
                self.lock_lineup_while_auto_pending((0.86, 0.88, 1, 1))
                if self.ocr_and_click(['挑战'], 0.5, box=self.box_of_screen(0.85, 0.71, 0.95, 0.82)):
                    self.log_info("已点击「挑战」")
                    if self._boss_daily_cap_toast():
                        self.log_info("鬼王今日次数已达上限，今日地域鬼王完成")
                        return True
                else:
                    # 未识别到「挑战」（如当日已打完），打日志并中止，不再干等换队与结算超时
                    self.log_warning("未找到「挑战」按钮，结束本轮地域鬼王")
                    return False
            self.prepare_battle(first_battle=self.count == 1)
            res = self.Find_finish(self.BattleTime)
            if res == 2:
                self.log_warning("战斗失败！！")
                return False
            elif res == 3:
                self.log_warning("战斗超时！！")
                return False

            # 胜利后收尾：66→67→68 链路是 胜利→奖励掉落→回详情页，无「开启礼包」弹窗；
            # 弹窗出现（部分账号有日常弹窗）则顺手关掉，绝不再把「无弹窗」当失败——
            # 旧逻辑会导致打完一场即判负，三鬼王轮换成死代码
            self.wait_click_feature('Daily_New_Cancel', threshold=0.7,
                                    box=self.B('Daily_New_Cancel'),
                                    raise_if_not_found=False, time_out=2, after_sleep=1)
            self.log_info(f"第 {self.count} 次战斗结束 总共{self._attack_total_text} 第 {self.trigger_count} 次战斗")
            self.count+=1
            self.trigger_count+=1
        return True
