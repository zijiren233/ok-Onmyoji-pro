import re
import time

from ok import TaskDisabledException

from src.task_settings import configure_preset_settings, order_settings
from src.tasks.BaseBattleTask import BaseBattleTask
from src.tasks.stop_navigation import default_return_action, queue_return_home
from src.tasks.battle_readings import ConsecutiveThreshold, read_battle_score


class HuntTask(BaseBattleTask):
    COUNT_DRIVEN = False   # 非次数驱动：一场打完即收工，移除无效的「挑战时限」选项
    TEAM_SESSION = True     # 寮内狩猎战是多人玩法（带协战、全寮一起打）：休息/摸鱼不做（等待的抖动和走神停顿照做）
    # ---------- 换队：狩猎战详情页底部「队伍预设」面板 ----------
    # （1920x1080）量取：入口在页面底部「阴阳术/队伍预设/式神录」图标行，
    # 面板居中弹出：左栏分组（默认分组-分组7 连续可见到 y≈0.80 且可滚动）、
    # 右侧预设卡片列、底部「出战」；与觉醒/御魂选层页同一面板布局。
    _PRESET_ENTRY_BOX = (0.55, 0.92, 0.90, 1.0)     # 底部图标行整排文字（实机 OCR 会把 协战/阴阳术/队伍预设/式神录 读成一行合并文本，窄框会切断匹配——19:36 悬赏同类教训）
    _PRESET_ENTRY_POINT = (0.744, 0.908)            # 入口图标中心（OCR 框偏低，点图标不点文字框）
    _PRESET_GROUP_BOX = (0.465, 0.33, 0.535, 0.81)  # 面板左栏分组按钮列（74 帧文字 0.472-0.528 / 0.345-0.797）
    _PRESET_NAME_BOX = (0.564, 0.319, 0.853, 0.757) # 面板右侧预设卡片整列（74 帧卡边 x 0.564-0.853，队名文字在其中）
    _PRESET_GO_BOX = (0.66, 0.765, 0.75, 0.845)     # 面板底部「出战」按钮
    # 卡列右缘滑槽：暗红轨道 cx 0.8695（74 帧裁片定 x），螺母（滑块）中心 0.375、
    # 槽到 0.764，行程下锚=槽尾-半螺母 0.739
    _PRESET_SCROLLBAR = (0.864, 0.875, 0.375, 0.74)
    # 详情页「挑战」按钮（ (0.878,0.825,0.960,0.907)）；今日打完变「已挑战」（78 号）
    DETAIL_CHALLENGE_BOX = (0.87, 0.81, 0.97, 0.92)
    TITLE_BOX = (0.06, 0.01, 0.24, 0.11)
    RESULT_BOX = (0.30, 0.445, 0.69, 0.618)
    PERSONAL_DAMAGE_BOX = (0.09, 0.512, 0.21, 0.551)  # 排行榜下方固定的个人成绩行。
    SCORE_MODES = ("打满一场", "摸一下", "自定义成绩")
    MIN_BATTLE_TIMEOUT = 270  # 单场四分钟，另留半分钟给加载和结算。
    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 鬼王麒麟
周一至周四，每人每天可挑战一次。鬼王被击败后，尚未挑战的成员仍可打残影，按本场总伤害参与排名。
## 成绩模式
- 《打满一场》战斗至自然结算，适合争取伤害排名。
- 《摸一下》确认自己的当前成绩大于 0 后提前结算，适合只想参与的成员。
- 《自定义成绩》达到《目标伤害（万）》后提前结算。例如填 1000，目标就是 1000 万伤害。识别和退出期间仍可能继续造成伤害。
成绩读不到时继续战斗。提前退场和自然结束都以实际结算为准，当天只打这一场。
## 阵容
开启《预设换队》并填写《队伍名》，会在挑战前同时更换式神和御魂。可指定《队伍分组名》。详情已显示「已挑战」时直接结束。"""
    FLOW_CHART = [
        ("start", "寮内狩猎战"),
        ("step", "从阴阳寮进入鬼王麒麟详情"),
        ("dec", "今日已挑战？", [
            ("是", [("step", "今日已完成")]),
            ("否", [
                ("step", "按设置换队，点击挑战并准备"),
                ("dec", "成绩模式是「打满一场」？", [
                    ("是", [("step", "战斗至自然结算")]),
                    ("否", [("step", "读取自己的当前成绩", "摸一下取得正分或达到自定义目标时，提前结算")]),
                ]),
                ("step", "核对本场结算伤害"),
            ]),
        ]),
        ("end", "返回庭院"),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-寮内-狩猎战"
        self.description = "挑战阴阳寮的鬼王麒麟，可打满一场或达到个人伤害目标后提前结算。"
        self.default_config.update({
            "Score Mode": self.SCORE_MODES[0],
            "Hunt Target Score": 1000,
            "Preset Enable": False,
            "Team Name": "",
            "Group Name": "",
            "BattleTime": self.MIN_BATTLE_TIMEOUT,
        })
        self.config_type.update({
            "Score Mode": {"type": "drop_down", "options": list(self.SCORE_MODES),
                           "sub_configs": {"自定义成绩": ["Hunt Target Score"]}},
            "Hunt Target Score": {"min": 1, "max": 99_999_999},
            "BattleTime": {"min": self.MIN_BATTLE_TIMEOUT, "max": 600},
        })
        configure_preset_settings(self.config_type)
        self.config_description.update({
            "Score Mode": "打满一场可争取排名。摸一下在个人成绩大于 0 后结算，自定义成绩在达到目标后结算。",
            "Hunt Target Score": "按万填写个人伤害目标。例如填 1000 表示 1000 万。自然结算时即使未达标，当天也不再开战。",
            "BattleTime": "等待本场结算的秒数。麒麟单场限时 4 分钟，至少等待 270 秒。",
            "Preset Enable": "挑战前在麒麟详情页应用队伍和御魂。换队失败会结束任务。",
            "Team Name": "填写游戏中的队伍预设名称。留空时沿用当前阵容。",
            "Group Name": "填写队伍预设所在的分组。留空时在当前分组内查找。",
        })
        # 狩猎战一场打完即收工，次数与时限都不适用；多人玩法永不触发伪装人类
        self._drop_config_keys("AttackNumber", "Time Limit",
                               "Humanize Enable", "Humanize Min", "Humanize Max")
        # 显示顺序：成绩模式（目标分缩进其下）→ 战斗参数 → 留证 → 换队预设
        order_settings(self.default_config,
                       "Score Mode", "Hunt Target Score",
                       "BattleTime", "Green Enable", "Evidence Shots",
                       "Preset Enable", "Team Name", "Group Name", "翻页上限")
        # 绿标固定点表：仅作量测记录/矩形中心参考保留，点击一律走下方 green_rects
        self.green = {
            1: (0.04, 0.59),
            2: (0.23, 0.43),
            3: (0.37, 0.53),
            4: (0.58, 0.58),
            5: (0.44, 0.92),
            6: (0.2, 0.71),
        }
        # 绿标矩形随机口径（x 半宽 ±0.02、y 半高 ±0.04，DuelTask 先例 x ±0.01 放宽一倍）
        self.green_rects = {
            1: (0.02, 0.55, 0.06, 0.63),
            2: (0.21, 0.39, 0.25, 0.47),
            3: (0.35, 0.49, 0.39, 0.57),
            4: (0.56, 0.54, 0.60, 0.62),
            5: (0.42, 0.88, 0.46, 0.96),
            6: (0.18, 0.67, 0.22, 0.75),
        }

    def run(self):
        self._humanize_reset()
        t0 = time.time()
        owner = getattr(self.executor, 'current_task', None)
        try:
            self.in_home_and_back()

            if not self.hunt_page():
                self.log_warning("没有进入狩猎战页面")
                self.Back_Home()
                return False
            completed = self.battle()
            if completed:
                self.Back_Home()
            return completed
        except TaskDisabledException:
            queue_return_home(self, owner, default_return_action, self.name)
            raise
        finally:
            self.log_summary(t0, "狩猎小结")

    def hunt_page(self):
        if not self.enter_lodge():
            return False
        self.info_set("步骤", "进入狩猎战")
        if not self.wait_click_ocr(match=re.compile("狩猎"), time_out=3,
                                   box=self.box_of_screen(0.01, 0.21, 0.19, 0.71), raise_if_not_found=False):
            if not self.wait_click_feature("YinYang_Shrine", threshold=0.7,
                                           box=self.box_of_screen(0.65, 0.83, 0.76, 0.99),
                                           raise_if_not_found=False, time_out=6, after_sleep=1):
                return False
            if not self.wait_click_feature("YinYang_Hunt", threshold=0.7,
                                           box=self.box_of_screen(0.10, 0.28, 0.31, 0.60),
                                           raise_if_not_found=False, time_out=6, after_sleep=1):
                return False
        return bool(self.wait_ocr(match="狩猎战", box=self.box_of_screen(*self.TITLE_BOX), time_out=6,
                                  raise_if_not_found=False))

    def _score_target(self):
        mode = self.config.get("Score Mode", self.SCORE_MODES[0])
        if mode == "打满一场":
            return None
        if mode == "摸一下":
            return 1
        if mode != "自定义成绩":
            raise ValueError("狩猎成绩模式无效，请重新选择")
        value = self.config.get("Hunt Target Score")
        if type(value) is not int or not 1 <= value <= self.config_type["Hunt Target Score"]["max"]:
            raise ValueError("狩猎目标伤害须为设置范围内的正整数（万）")
        return value * 10_000

    def battle(self):
        button_box = self.box_of_screen(*self.DETAIL_CHALLENGE_BOX)
        buttons = self.wait_ocr(match=re.compile(r'^(已挑战|挑战)$'), box=button_box,
                                raise_if_not_found=False, time_out=4)
        if not buttons:
            self.log_warning("未识别到麒麟详情页的挑战状态", screenshot=True)
            return False
        if buttons[0].name == "已挑战":
            self.log_info("今日狩猎战已挑战，无需再打")
            return True
        try:
            target = self._score_target()
        except ValueError as exc:
            self.log_warning(str(exc))
            return False
        if team_name := self._preset_swap_team():
            group_name = str(self.config.get("Group Name") or "").strip()
            if not self.switch_team_by_page_preset(team_name, group_name=group_name,
                                                   scrollbar=self._PRESET_SCROLLBAR):
                self.log_warning("狩猎战「队伍预设」面板换队失败（找不到队伍或面板未响应），结束任务")
                return False
            buttons = self.wait_ocr(match="挑战", box=button_box, time_out=2, raise_if_not_found=False)
            if not buttons:
                self.log_warning("换队后未找到麒麟挑战按钮", screenshot=True)
                return False
        self.click_box(buttons[0], after_sleep=0.3)
        state, _ = self.wait_battle_start(self._hunt_entry_state, timeout=10)
        if not state:
            self.log_warning("未确认进入麒麟战斗", screenshot=True)
            return False
        if state == 'battle':
            self.change_auto()
        return self._wait_hunt_result(target)

    def _hunt_entry_state(self):
        if self._hunt_result_visible():
            return 'settled'
        if self.battle_controls_visible() or self.ocr(match="当前成绩",
                                                     box=self.box_of_screen(0.041, 0.107, 0.135, 0.158)):
            return 'battle'
        return None

    def _hunt_result_visible(self):
        banner = self.find_one('Battle_Success', threshold=0.8, box=self.box_of_screen(0.2, 0, 0.5, 0.43))
        if banner:
            return True
        return bool(self.ocr(match='本次伤害', box=self.box_of_screen(*self.RESULT_BOX)))

    def _completed_detail_visible(self):
        return (self.ocr(match='已挑战', box=self.box_of_screen(*self.DETAIL_CHALLENGE_BOX))
                and self.ocr(match='狩猎战', box=self.box_of_screen(*self.TITLE_BOX)))

    def _close_hunt_result(self):
        def page():
            frame = self.frame
            if self._completed_detail_visible():
                state = 'done'
            elif self._hunt_result_visible():
                state = 'result'
            else:
                state = None
            return state if self.frame is frame else None

        for attempt in range(4):
            state = self.wait_until(page, time_out=5, settle_time=0)
            if state == 'done':
                return True
            if not state or attempt == 3:
                break
            self.click_rect_random(self.CONTINUE_TAP_RECT, after_sleep=0.8)
        self.log_warning("狩猎结算后未确认回到「已挑战」详情页", screenshot=True)
        return False

    def _wait_hunt_result(self, target):
        threshold = ConsecutiveThreshold(target, frames=3) if target is not None else None
        exit_clicks = confirm_clicks = 0
        next_click = 0

        def observe():
            nonlocal exit_clicks, confirm_clicks, next_click
            if self._hunt_result_visible():
                return 'result', self._read_damage_points(self.RESULT_BOX, ('本次伤害',))
            if threshold is None:
                return None
            now = time.monotonic()
            if exit_clicks:
                if self._completed_detail_visible():
                    own = self.ocr(match=re.compile(r'^[0-9]{1,12}$'), box=self.box_of_screen(*self.PERSONAL_DAMAGE_BOX))
                    return 'done', int(own[0].name) if len(own) == 1 else None
                if button := self._exit_confirmation():
                    if now >= next_click and confirm_clicks < 2:
                        self.click_box(button, after_sleep=0.3)
                        confirm_clicks += 1
                        next_click = now + 2
                    return None
            if confirm_clicks or exit_clicks >= 2 or now < next_click:
                return None
            if threshold.observe(read_battle_score(self)):
                self.log_info(f"狩猎连续三帧成绩至少 {threshold.confirmed:,}，已达到目标 {target:,}，请求提前结算")
                self.click_rect_random(self.BATTLE_EXIT_RECT, after_sleep=0.3)
                exit_clicks += 1
                threshold.reset()
                next_click = now + 1
            return None

        # 旧配置可能仍保存着 210 秒，给四分钟的完整场次留够结算时间。
        event = self.wait_until(observe, time_out=max(self.MIN_BATTLE_TIMEOUT, self.BattleTime),
                                settle_time=0, post_action=lambda: self.sleep(0.5))
        if not event:
            self.log_warning("等待麒麟结算超时，未确认本场完成", screenshot=True)
            return False
        page, damage = event
        if page == 'result' and damage is None:
            # 胜利横幅可能先于伤害数字出现；零分也是有效读数。
            def read_result():
                score = self._read_damage_points(self.RESULT_BOX, ('本次伤害',))
                return None if score is None else (score,)

            result = self.wait_until(read_result, time_out=2, settle_time=0)
            damage = result[0] if result else None
        if damage is not None:
            self.info_set("本次伤害", f"{damage:,}")
            if target is not None and damage < target:
                self.log_warning(f"麒麟已结算，实际伤害 {damage:,}，未达目标 {target:,}")
            else:
                self.log_info(f"麒麟已结算，本次伤害 {damage:,}")
        else:
            self.log_warning("麒麟已结算，未能读到本次伤害")
        return page == 'done' or self._close_hunt_result()

