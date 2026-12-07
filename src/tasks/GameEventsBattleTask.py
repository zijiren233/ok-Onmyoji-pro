import re
import time

from src.task_settings import configure_preset_settings
from src.tasks.BaseBattleTask import BaseBattleTask
from src.tasks.feature_mask import apply_feature_masks

_TITLE_RE = re.compile('罪狱试炼')
_REMAIN_RE = re.compile(r'剩余\s*(\d+)\s*次')
_TICKET_RE = re.compile(r'^\d+$')
_CHALLENGE_RE = re.compile('挑战')
_EVENT_HOME_RE = re.compile('罪狱试炼|牌中幻境')
_SUPPLY_RE = re.compile('归席补给')
_ENTRY_RE = re.compile('罪狱试炼|牌中幻境|获得奖励|归席补给')


class GameEventsBattleTask(BaseBattleTask):
    COUNT_DRIVEN = False
    README = """## 罪狱试炼
从庭院蓝鸟入口进入活动并自动领取当日「归席补给」。任务只打「罪狱试炼」。
## 设置
- 《挑战次数》限制本次胜场数。填 0 会打完剩余次数。如果读不到剩余次数，只有设置了正数才会开始挑战。
- 开启《预设换队》并填写《队伍名》，即可从试炼页的「队伍预设」选择阵容。《分组名》留空时使用面板当前选中的分组。
- 保留当前阵容时，《队伍名》留空即可。单场经常超时时，可调高《战斗耗时》。
## 停止条件
胜利会扣除一次挑战次数。战败后会重试，连续失败三场、体力不足或达到本次胜场上限时结束。"""
    FLOW_CHART = [
        ("start", "从庭院进入活动"),
        ("step", "领取当日归席补给，进入「罪狱试炼」"),
        ("step", "读取剩余次数，按设置选队"),
        ("loop", "按剩余次数和挑战次数连战", [
            ("step", "锁定阵容并挑战"),
            ("step", "结算后记录胜场，连续失败三场或体力不足时停止"),
        ]),
        ("end", "返回庭院"),
    ]

    # 蒙版排除蓝鸟周围的动画背景。阈值需同时覆盖不同帧的蓝鸟，并排除活动首页。
    ENTRY_ICON_BOX = (0.30, 0.20, 0.80, 0.55)
    ENTRY_ICON_THRESHOLD = 0.55
    EVENT_MAIN_BOX = (0.13, 0.26, 0.27, 0.78)
    ENTRY_ANCHORS_BOX = (0.06, 0.17, 0.72, 0.78)
    ENTRY_SETTLE_SECONDS = 10
    POPUP_SETTLE_SECONDS = 8
    CLAIM_REWARD_CLICK = (0.42, 0.57, 0.58, 0.63)
    SUPPLY_TITLE_BOX = (0.06, 0.24, 0.44, 0.48)
    SUPPLY_CLOSE_RECT = (0.82, 0.15, 0.88, 0.24)

    TRIAL_CARD_BOX = (0.14, 0.52, 0.22, 0.78)
    TITLE_BOX = (0.10, 0.01, 0.24, 0.09)
    TICKET_PILL_BOX = (0.545, 0.02, 0.67, 0.09)
    REMAIN_BOX = (0.0, 0.83, 0.60, 0.90)
    CHALLENGE_BOX = (0.85, 0.81, 0.97, 0.95)
    LOCK_BOX = (0.60, 0.88, 0.66, 0.99)
    PRESET_ENTRY_BOX = (0.656, 0.77, 0.726, 0.88)
    PRESET_ENTRY_POINT = (0.685, 0.802)  # 图标中心；文字位置偏下，点击容易落空。
    PRESET_GROUP_BOX = (0.395, 0.19, 0.49, 0.68)
    PRESET_NAME_BOX = (0.49, 0.19, 0.83, 0.68)
    PRESET_NOTE_BOX = (0.50, 0.68, 0.82, 0.76)
    MAX_LOSE_STREAK = 3

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "活动-战斗-当期爬塔"
        self.description = "领取归席补给并连续挑战罪狱试炼。"
        self.default_config.update({
            "AttackNumber": 0,
            "BattleTime": 300,
            "Preset Enable": True,
            "Group Name": "",
            "Team Name": "",
        })
        configure_preset_settings(self.config_type)
        self.config_description.update({
            "AttackNumber": "本次最多打赢的场数。填 0 会打完剩余次数。",
            "BattleTime": "单场结算等待上限（秒）。战斗超时后结束任务。",
            "Preset Enable": "开启后按队伍名换队。关闭时使用当前阵容。",
            "Group Name": "「队伍预设」中的分组名。留空时使用当前分组。",
            "Team Name": "「队伍预设」中的队伍名。留空时使用当前阵容。",
        })

    def run(self):
        self._humanize_reset()
        t0 = time.time()
        entered_battle = False
        try:
            self.in_home_and_back()
            if not self.event_page():
                return False
            if not self.trial_page():
                return False
            entered_battle = True
            return self.battle()
        finally:
            # battle() 自行返回庭院。
            if not entered_battle:
                self._back_home_after_task()
            self.log_summary(t0, "活动小结")

    def event_page(self):
        """从庭院进入活动首页，并处理每日领票弹窗。"""
        self.info_set("步骤", "进活动入口")
        feature = "GameEvents_Entry"
        apply_feature_masks(self, (feature,))
        entry_box = self.box_of_screen(*self.ENTRY_ICON_BOX)
        main_box = self.box_of_screen(*self.EVENT_MAIN_BOX)
        threshold = self.ENTRY_ICON_THRESHOLD
        if not self.wait_click_feature(feature, threshold=threshold, box=entry_box,
                                       raise_if_not_found=False, time_out=6, after_sleep=2):
            self.log_warning("找不到活动入口图标（活动可能已结束）", screenshot=True)
            return False

        def transition_started():
            return (not self.find_one(feature, threshold=threshold, box=entry_box)
                    or self.ocr(match=_EVENT_HOME_RE, box=main_box))

        def wait_transition():
            return self.wait_until(transition_started, time_out=5, settle_time=0,
                                   raise_if_not_found=False, post_action=lambda: self.sleep(0.3))

        if not wait_transition():
            self.log_info("点击后入口图标仍在，重试一次")
            clicked = self.wait_click_feature(feature, threshold=threshold, box=entry_box,
                                              raise_if_not_found=False, time_out=3, after_sleep=2)
            if clicked and not wait_transition():
                self.log_warning("重试后活动入口仍未打开", screenshot=True)
                return False
        return self._wait_for_event_home()

    def _wait_for_event_home(self):
        deadline = time.monotonic() + self.ENTRY_SETTLE_SECONDS
        # 只把弹窗操作时间加回检测预算，两种弹窗共用这段时间。
        popup_budget = self.POPUP_SETTLE_SECONDS
        while True:
            page = self._event_entry_state()
            if page == "home":
                self.log_info("进入活动主界面")
                return True

            if page:
                if popup_budget <= 0:
                    self.log_warning("归席补给弹窗未能关闭", screenshot=True)
                    return False
                start = time.monotonic()
                if page == "reward":
                    closed = self.dismiss_reward_scroll(tap_rect=self.CLAIM_REWARD_CLICK, attempts=1)
                    if closed is True:
                        self.log_info("已领取归席补给")
                    elif closed is None:
                        self.sleep(1)
                else:
                    self.click_rect_random(self.SUPPLY_CLOSE_RECT, after_sleep=1)
                action_time = time.monotonic() - start
                deadline += min(action_time, popup_budget)
                popup_budget -= action_time

            interval = min(1, deadline - time.monotonic())
            if interval <= 0:
                break
            if page is None:
                self.sleep(interval)
        self.log_warning("点了活动入口但没等到活动主界面", screenshot=True)
        return False

    def _event_entry_state(self):
        frame = self.frame
        if frame is None:
            return None
        height, width = frame.shape[:2]
        hits = self.ocr(match=_ENTRY_RE, box=self.box_of_screen(*self.ENTRY_ANCHORS_BOX),
                        frame=frame, target_height=min(height, 720))
        # 透明弹窗上可能同时读到背景卡名。始终先处理前景。
        for page, pattern, (left, top, right, bottom) in (
                ("reward", self.REWARD_SCROLL_RE, self.REWARD_SCROLL_BOX),
                ("supply", _SUPPLY_RE, self.SUPPLY_TITLE_BOX),
                ("home", _EVENT_HOME_RE, self.EVENT_MAIN_BOX)):
            for hit in hits:
                x, y = (hit.x + hit.width / 2) / width, (hit.y + hit.height / 2) / height
                if left <= x <= right and top <= y <= bottom and pattern.search(hit.name):
                    return page
        return None

    def trial_page(self):
        self.info_set("步骤", "进罪狱试炼")
        # 首页文字会先于按钮完成加载。
        self.sleep(1)
        card_box = self.box_of_screen(*self.TRIAL_CARD_BOX)
        if not self.wait_click_ocr(match=_TITLE_RE, box=card_box,
                                   time_out=5, after_sleep=1.5):
            self.log_warning("找不到「罪狱试炼」入口卡片", screenshot=True)
            return False

        title_box = self.box_of_screen(*self.TITLE_BOX)

        def title_seen():
            return self.wait_ocr(match=_TITLE_RE, box=title_box, time_out=6)

        if not title_seen():
            if self.ocr(match=_TITLE_RE, box=card_box):
                self.log_info("「罪狱试炼」卡片仍在，重试一次")
                self.wait_click_ocr(match=_TITLE_RE, box=card_box, time_out=2, after_sleep=1.5)
            if not title_seen():
                self.log_warning("未进入罪狱试炼", screenshot=True)
                return False
        self.log_info("进入罪狱试炼")
        return True

    def battle(self):
        """按剩余次数挑战，结束后返回庭院。"""
        try:
            tickets = self._read_remaining()
            cap = self.AttackNumber
            if tickets < 0 and cap <= 0:
                self.log_warning("剩余次数没读到且未配置挑战次数，结束任务", screenshot=True)
                return False
            if tickets == 0:
                self.log_info("剩余次数为 0，今日已完成")
                return True
            limit = min(x for x in (tickets, cap) if x > 0)
            self.log_info(f"剩余次数 {tickets if tickets >= 0 else '未知'}，本次最多打 {limit} 场")

            self.info_set("步骤", "罪狱试炼准备")
            if not self._select_trial_team():
                self.log_warning("未能选中队伍预设")
                return False

            cleared = 0
            lose_streak = 0
            first_battle = True
            while cleared < limit and lose_streak < self.MAX_LOSE_STREAK and self.enabled:
                if self._stamina_recent():
                    self._stamina_quit("爬塔")
                    break
                # 结算后游戏会重置阵容锁。
                if not self.Lock_team(self.LOCK_BOX, lock=True, confirm=3):
                    self.log_warning("未能确认阵容已锁定，使用当前阵容挑战")
                if not self._start_challenge():
                    if self._stamina_recent():
                        self._stamina_quit("爬塔")
                        break
                    return bool(self.ocr(match=_TITLE_RE, box=self.box_of_screen(*self.TITLE_BOX))
                                and self._read_remaining() == 0)

                self.prepare_battle(first_battle=first_battle)
                first_battle = False
                res = self.Find_finish(self.BattleTime)
                if res == 3:
                    if self._stamina_recent():
                        self._stamina_quit("爬塔")
                        break
                    self.log_warning(f"等待战斗结算超时（{self.BattleTime:g} 秒）")
                    return False
                if res == 2:
                    lose_streak += 1
                    self.log_info(f"战斗失败，已连续失败 {lose_streak} 场")
                else:
                    cleared += 1
                    lose_streak = 0
                    self.log_info(f"第 {cleared} 场战斗胜利，本次上限 {limit} 场")
                if not self._dismiss_continue_screens(what="罪狱试炼奖励弹窗", probe_time_out=0.7):
                    return False
                if cleared < limit and lose_streak < self.MAX_LOSE_STREAK:
                    self._grind_rest("爬塔")
            if lose_streak >= self.MAX_LOSE_STREAK:
                self.log_warning(f"连续失败 {lose_streak} 场，结束爬塔。本次已胜 {cleared} 场。", screenshot=True)
                return False
            return True
        finally:
            self._back_home_after_task()

    def _select_trial_team(self):
        team_name = self._preset_swap_team()
        if not team_name:
            return True
        self.info_set("步骤", "队伍预设")
        # 试炼页点卡片即应用。OCR 有时将「队」读成「人」。
        return self.switch_team_by_page_panel(
            team_name, str(self.config.get("Group Name") or "").strip(),
            entry_box=self.PRESET_ENTRY_BOX, entry_point=self.PRESET_ENTRY_POINT,
            group_box=self.PRESET_GROUP_BOX, name_box=self.PRESET_NAME_BOX,
            go_box=None, open_re=re.compile("才能出战"), open_box=self.PRESET_NOTE_BOX,
            entry_text="队?伍预设",
        )

    def _start_challenge(self):
        box = self.box_of_screen(*self.CHALLENGE_BOX)

        def click_button(time_out):
            return self.wait_click_ocr(match=_CHALLENGE_RE, box=box, time_out=time_out, after_sleep=1)

        def button_gone():
            return self.wait_until(
                lambda: not self.ocr(match=_CHALLENGE_RE, box=box),
                time_out=3, settle_time=0, raise_if_not_found=False,
                post_action=lambda: self.sleep(0.3),
            )

        if not click_button(6):
            self.log_warning("找不到「挑战」按钮", screenshot=True)
            return False
        if not button_gone():
            self.log_info("「挑战」按钮仍在，重试一次")
            if click_button(1) and not button_gone():
                self.log_warning("重试后仍未开始挑战", screenshot=True)
                return False
        return True

    def _read_remaining(self):
        """优先读取奖励预览，再看顶部票数。两处均读不到时返回 -1。"""
        line = self.wait_ocr(match=_REMAIN_RE, box=self.box_of_screen(*self.REMAIN_BOX),
                             raise_if_not_found=False, time_out=3)
        if line:
            m = _REMAIN_RE.search(line[0].name)
            if m:
                return int(m.group(1))
        hits = self.ocr(match=_TICKET_RE, box=self.box_of_screen(*self.TICKET_PILL_BOX))
        if hits:
            return int(hits[0].name)
        self.log_warning("未读到剩余挑战次数", screenshot=True)
        return -1
