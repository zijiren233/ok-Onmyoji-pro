import re
import time

import cv2

from ok import TaskDisabledException

from src.task_settings import configure_preset_settings
from src.tasks.BaseBattleTask import BaseBattleTask
from src.tasks.stop_navigation import default_return_action, queue_return_home

_CARD_LABEL = '战斗'
_REMAIN_RE = re.compile(r'剩余\s*(\d+)\s*次')
_CHALLENGE_RE = re.compile('挑战')
_PRESET_ENTRY_RE = re.compile('[队人]?伍预设')     # OCR 有时把「队」读成「人」、有时把它丢了
_PRESET_HINT_RE = re.compile('才能出战')
_CANCEL_X_NAMES = ('Daily_New_Cancel', 'Cancel_Old')  # 每日奖励面板右上角的叉叉：新旧两枚红叉模板


def _squash(text):
    return re.sub(r'\s', '', text or '')


def _same_spot(a, b):
    """两块搜索区的重叠处读到的同一段文字。"""
    if _squash(a.name) != _squash(b.name):
        return False
    return (abs((a.x + a.width / 2) - (b.x + b.width / 2)) < max(a.width, b.width)
            and abs((a.y + a.height / 2) - (b.y + b.height / 2)) < max(a.height, b.height))


class GameEventsBattleTask(BaseBattleTask):
    """当期爬塔。各期活动的流程相同：从庭院进活动 → 领每日首次进入的奖励 → 进活动里带
    「战斗」标签的爬塔玩法 → 按剩余次数连战。换活动改 EVENT_NAME；没改时也按标签找卡片、
    按卡片上读到的名字认玩法页，尽力而为。"""
    COUNT_DRIVEN = False
    # 当期爬塔玩法的名字：活动首页的卡片上、玩法页左上角的标题里都是它。说明、流程图和识别
    # 都从它来；首页的入口卡片按旁边的「战斗」标签找，名字用来复核，对不上时以卡片上读到的
    # 那一列大字为准。
    EVENT_NAME = "安可合战"
    # 卡片上、玩法页标题上读到、却不是 EVENT_NAME 的玩法名：换活动没来得及改代码时认出来的，
    # 每次 run 开头清掉重认
    _card_name = None
    README = f"""## 当期爬塔
从庭院的活动入口进入当期活动（现在是「{EVENT_NAME}」），每日首次进入时弹出的奖励会自动领取，
然后连战活动里带「战斗」标签的爬塔玩法。
## 设置
- 《挑战次数》限制本次胜场数。填 0 会打完剩余次数。如果读不到剩余次数，只有设置了正数才会开始挑战。
- 开启《预设换队》并填写《队伍名》，即可从玩法页的「队伍预设」选择阵容。《分组名》留空时使用面板当前选中的分组。
- 保留当前阵容时，《队伍名》留空即可。单场经常超时时，可调高《战斗耗时》。
## 停止条件
胜利会扣除一次挑战次数。战败后会重试，连续失败三场、体力不足或达到本次胜场上限时结束。"""
    FLOW_CHART = [
        ("start", "从庭院右上角「活动」进活动总览，经「版本活动」进入当期活动"),
        ("step", "领取每日首次进入的奖励", "当天不是首次进入时没有这一步"),
        ("step", f"进入活动里带「战斗」标签的「{EVENT_NAME}」"),
        ("step", "读取剩余次数，按设置选队"),
        ("loop", "按剩余次数和挑战次数连战", [
            ("step", "锁定阵容并挑战"),
            ("step", "结算后记录胜场，连续失败三场或体力不足时停止"),
        ]),
        ("end", "返回庭院"),
    ]

    # 进活动的路：庭院右上角的「活动」灯笼 → 活动总览 → 左列最上面的「版本活动」→ 右下
    # 「前往活动」。灯笼的位置不随皮肤和镜头变，先拿灯笼圆盘（人像和「活动」二字）的裁片
    # 在宽范围里做模板匹配（搜索范围宽，灯笼挪一点也认得出；裁片取自圆盘右半，圆盘中心
    # 在匹配点左下这一固定步长处，九帧实测），匹配不到再 OCR 圆盘下缘的「活动」小字带
    # 兜底（带子窄，字挪出带子就读不到，裁下来放大三倍再认，小字中心走同样一步落在圆盘
    # 中下部）。总览页以左上角「活动总览」标题确认，「版本活动」这一项各期都排在
    # 左列最上面，读不到就整列往上滑一屏再找。「前往活动」在右下角，点完落在活动首页
    # （卷轴、面板先收掉）。
    SIGN_TEMPLATES = ('Home_Event_Lantern_1920x1080_1770_203',)
    SIGN_MIN_SCORE = 0.7
    SIGN_BOX = (0.85, 0.12, 0.99, 0.34)          # 灯笼（含字条）实际出现的范围
    SIGN_CLICK_OFFSET = (-0.015, 0.007)     # 匹配点 → 圆盘中心；小字在圆盘下半，同一步落在圆盘中下部
    SIGN_CAPTION_BOX = (0.90, 0.215, 0.985, 0.29)   # 圆盘下缘「活动」小字带（OCR 兜底用）
    SIGN_SCALE = 3                                  # 小字带放大倍数（不随分辨率变）
    OVERVIEW_TITLE_BOX = (0.075, 0.015, 0.30, 0.075)
    VERSION_ROW_BOX = (0.0, 0.12, 0.19, 0.32)    # 左列第一项（版本活动）的文字行
    GO_BOX = (0.80, 0.85, 1.0, 0.99)             # 右下「前往活动」键
    ENTRY_CLICK_SECONDS = 6               # 点一下入口等下一页出来；没出来补点一次
    ENTRY_SETTLE_SECONDS = 10
    POPUP_SETTLE_SECONDS = 8
    # 每日奖励面板右上角的叉叉：悬赏封印关闭钮和更旧的归席补给 X 的模板都在这一带命中
    CANCEL_X_BOX = (0.80, 0.05, 1.0, 0.28)

    # 活动首页各玩法的卡片：竖排的大字名字旁边带一个小字标签，爬塔是「战斗」。卡片放在
    # 哪一列各期不同，整屏都找：分左右两块、中间重叠一截，压在分界线上的字不会被切开。
    CARD_SEARCH_BOXES = ((0.0, 0.0, 0.6, 1.0), (0.4, 0.0, 1.0, 1.0))
    TITLE_BOX = (0.10, 0.01, 0.24, 0.09)
    REMAIN_BOX = (0.0, 0.83, 0.60, 0.90)
    CHALLENGE_BOX = (0.85, 0.81, 0.97, 0.95)
    LOCK_BOX = (0.60, 0.88, 0.66, 0.99)
    # 玩法页底部一排按钮（加成、协战、队伍预设、式神录）：各期的先后和间距都会变，文字又常被
    # 连读成一行，入口按「队伍预设」四个字在行里的位置定位，点它上方的图标。
    PRESET_LABEL_ROW_BOX = (0.54, 0.78, 0.84, 0.88)
    PRESET_ENTRY_ICON_Y = 0.797
    # 两框按 401 本期实测（用户圈定）：分组列 x 0.442-0.527（默认分组文字 0.455-0.508，本期
    # 只配了一组）；卡片列 x 0.540-0.833（队名文字 0.549-0.763）。名字列左界留到 0.534，
    # 兼顾 337 罪狱改版面板（其队名文字 0.534 起）。分组列左界 2027-01 复测 337 帧后从
    # 0.442 放宽到 0.408（337 默认分组文字 0.4156 起，旧左界切掉前两个字、那一期换不了
    # 默认分组；401 期该侧是面板空白，不受影响）
    PRESET_GROUP_BOX = (0.408, 0.216, 0.527, 0.722)
    PRESET_NAME_BOX = (0.534, 0.214, 0.833, 0.653)
    PRESET_GO_BOX = (0.585, 0.66, 0.75, 0.75)
    PRESET_HINT_BOX = (0.54, 0.64, 0.86, 0.77)   # 选中的队伍不满员时「出战」让位给一行提示
    # 队伍列右缘的滑块条和它的行程（两端是滑块中心在顶、底时的位置），面板挪了位置就重测
    PRESET_SCROLLBAR = (0.846, 0.854, 0.258, 0.607)
    MAX_LOSE_STREAK = 3

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "活动-战斗-当期爬塔"
        # 说明不带活动名：换活动时 gettext 目录不用跟着改（活动名只出现在 README 和流程图里）
        self.description = "领取活动每日奖励并连续挑战当期爬塔玩法。"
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

    @property
    def _title_re(self):
        # 字与字之间容得下 OCR 插进来的空白；卡片上读到过别的玩法名时两个名字都认
        names = [self.EVENT_NAME]
        if self._card_name and self._card_name != self.EVENT_NAME:
            names.append(self._card_name)
        return re.compile('|'.join(r'\s*'.join(re.escape(ch) for ch in name) for name in names))

    @property
    def _game_name(self):
        """对用户说的玩法名：卡片上读到的优先，没读到用 EVENT_NAME。"""
        return self._card_name or self.EVENT_NAME

    def run(self):
        self._humanize_reset()
        self._card_name = None
        t0 = time.time()
        entered_battle = False
        owner = getattr(self.executor, 'current_task', None)
        try:
            self.in_home_and_back()
            if not self.event_page():
                return False
            if not self.tower_page():
                return False
            entered_battle = True
            return self.battle()
        except TaskDisabledException:
            queue_return_home(self, owner, default_return_action, self.name)
            raise
        finally:
            # battle() 自身返回庭院。
            if not entered_battle:
                self._back_home_after_task()
            self.log_summary(t0, "活动小结")

    # ---------- 庭院 → 活动 ----------

    def event_page(self):
        """从庭院进入活动：点右上角的「活动」灯笼进活动总览，在左列最上面点「版本活动」、
        再点右下的「前往活动」，以活动首页出现为准（卷轴、每日面板先收掉）。灯笼认不出、
        总览没开或「版本活动」找不到都按失败收尾——不再从庭院里认图标、按皮肤点位置。"""
        self.info_set("步骤", "进活动入口")
        if not self._open_event_overview():
            self.log_warning("未能打开活动总览", screenshot=True)
            return False
        if not self._go_version_event():
            self.log_warning("活动总览里没能进入版本活动", screenshot=True)
            return False
        return self._wait_for_event_home()

    def _sign_rect(self):
        """右上角的「活动」灯笼：先在宽范围里做模板匹配，匹配不到再 OCR 圆盘下缘的
        「活动」小字带兜底。认不出返回 None。"""
        score, center = self._find_template(self.SIGN_TEMPLATES, self.SIGN_BOX)
        if center is not None and score >= self.SIGN_MIN_SCORE:
            self.log_info(f"模板认出了右上角的「活动」灯笼（{score:.2f}），点它")
            cx = center[0] + self.SIGN_CLICK_OFFSET[0]
            cy = center[1] + self.SIGN_CLICK_OFFSET[1]
            return cx - 0.02, cy - 0.02, cx + 0.02, cy + 0.02
        rect = self._sign_rect_by_ocr()
        if rect is not None:
            self.log_info(f"模板没认出灯笼（最像 {score:.2f}），小字带读到了「活动」，点它")
        return rect

    def _sign_rect_by_ocr(self):
        """圆盘下缘的「活动」小字是描边艺术字，原尺寸 OCR 读不出，小字带裁下来放大三倍
        （帧多大都按归一化坐标裁）再认；读到了返回往圆盘中心偏一点的一小块点击区，
        读不到返回 None。"""
        frame = self.executor.frame
        if frame is None:
            return None
        height, width = frame.shape[:2]
        x1, y1, x2, y2 = self.SIGN_CAPTION_BOX
        px1, py1 = max(0, round(x1 * width)), max(0, round(y1 * height))
        px2, py2 = min(width, round(x2 * width)), min(height, round(y2 * height))
        if px2 <= px1 or py2 <= py1:
            return None
        crop = frame[py1:py2, px1:px2]
        big = cv2.resize(crop, (crop.shape[1] * self.SIGN_SCALE, crop.shape[0] * self.SIGN_SCALE),
                         interpolation=cv2.INTER_CUBIC)
        hits = self.ocr(frame=big, match=re.compile('活动'))
        if not hits:
            return None
        hit = hits[0]        # 小字带里最靠上的一处：灯笼上的「活动」总在这一带的顶部
        cx = (px1 + (hit.x + hit.width / 2) / self.SIGN_SCALE) / width + self.SIGN_CLICK_OFFSET[0]
        cy = (py1 + (hit.y + hit.height / 2) / self.SIGN_SCALE) / height + self.SIGN_CLICK_OFFSET[1]
        return cx - 0.02, cy - 0.02, cx + 0.02, cy + 0.02

    def _open_event_overview(self):
        """点灯笼进活动总览，以左上角「活动总览」标题为准；没出来补点一次。"""
        rect = self._sign_rect()
        if rect is None:
            self.log_info("右上角没认出「活动」灯笼，不点")
            return False
        for attempt in range(2):
            self.click_rect_random(rect, after_sleep=1.5)
            if self.wait_until(lambda: bool(self.ocr(match=re.compile('活动总览'),
                                                     box=self.box_of_screen(*self.OVERVIEW_TITLE_BOX))),
                               time_out=self.ENTRY_CLICK_SECONDS, settle_time=0, raise_if_not_found=False):
                self.log_info("进入活动总览")
                return True
            if attempt == 0:
                self.log_info("「活动」灯笼首点未生效，补点一次")
        return False

    def _go_version_event(self):
        """总览页左列最上面点「版本活动」再点右下「前往活动」。这一项各期都在列顶，读不到
        整列往上滑一屏再找一次。"""
        for _attempt in range(2):
            row = self.ocr(match=re.compile('版本活动'), box=self.box_of_screen(*self.VERSION_ROW_BOX))
            if row:
                self.click_box(row[0], after_sleep=1)
                break
            self.log_info("左列顶上没读到「版本活动」，往上滑一屏再找")
            self._swipe(0.1, 0.7, 0.1, 0.2, 0.6)
            self.sleep(1)
        else:
            return False
        go = self.wait_ocr(match=re.compile('前往活动'), box=self.box_of_screen(*self.GO_BOX),
                           raise_if_not_found=False, time_out=4)
        if not go:
            return False
        self.click_box(go[0], after_sleep=2)
        return True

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
                    self.log_warning("每日奖励面板未能关闭", screenshot=True)
                    return False
                start = time.monotonic()
                if page == "reward":
                    # 卷轴一律点它外面的空白才关（纸面上怎么点都不动），用共享的卷轴外空白区
                    closed = self.dismiss_reward_scroll(attempts=1, what="活动每日奖励")
                    if closed is True:
                        self.log_info("已领取每日奖励")
                    elif closed is None:
                        self.sleep(1)
                else:
                    close = self._daily_cancel_x()
                    if close is not None:
                        self.click_box(close, after_sleep=1)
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

    def _daily_cancel_x(self, frame=None):
        """每日奖励面板右上角的叉叉（卷轴压在上面时也在），没有返回 None。两枚红叉模板在同
        一帧上都会过阈，一枚一枚地问，免得每次都报「命中太多」。"""
        for name in _CANCEL_X_NAMES:
            hit = self.find_one(name, threshold=0.7, box=self.box_of_screen(*self.CANCEL_X_BOX), frame=frame)
            if hit is not None:
                return hit
        return None

    def _event_entry_state(self):
        """进活动后落在哪一页：'reward' 奖励卷轴 / 'panel' 每日奖励面板盖着首页 /
        'home' 活动首页（爬塔卡片可见）/ None 都不是。透明面板上可能同时读到背景的卡片，
        前景优先。"""
        frame = self.frame
        if frame is None:
            return None
        if self.ocr(match=self.REWARD_SCROLL_RE, box=self.box_of_screen(*self.REWARD_SCROLL_BOX), frame=frame):
            return 'reward'
        if self._daily_cancel_x(frame) is not None:
            return 'panel'
        return 'home' if self._tower_card(frame) is not None else None

    # ---------- 活动首页 → 爬塔玩法 ----------

    def tower_page(self):
        """从活动首页进爬塔玩法：点带「战斗」标签的卡片，以左上角标题换成玩法名为准；标题靠
        活动名，认不出时点过卡片之后页面上读得到「剩余 N 次」也算进了（那一行各期都在）。"""
        self.info_set("步骤", f"进{self.EVENT_NAME}")
        # 首页文字会先于按钮完成加载。
        self.sleep(1)
        # 奖励卷轴、每日奖励面板可能比首页晚一拍才弹出来，压着卡片：先收掉再找
        if self._event_entry_state() in ('reward', 'panel') and not self._wait_for_event_home():
            return False
        title_box = self.box_of_screen(*self.TITLE_BOX)
        remain_box = self.box_of_screen(*self.REMAIN_BOX)
        # 首页上本来就写着「剩余 N 次」（别的玩法的次数）时，这一行不能当进了玩法页的证据
        home_has_remain = bool(self.ocr(match=_REMAIN_RE, box=remain_box))
        clicked = []

        def click_card():
            card = self._tower_card()
            if card is None:
                return
            clicked.append(1)
            name = _squash(card.name)
            if name != _CARD_LABEL:           # 点的是卡片上的大字：它就是玩法名
                self._card_name = name
                self.info_set("步骤", f"进{name}")
            self.click_box(card, after_sleep=1.5)

        def entered():
            if self.ocr(match=self._title_re, box=title_box):
                return True
            # 点过卡片之后才出现的「剩余 N 次」才算数
            return bool(clicked) and not home_has_remain and bool(self.ocr(match=_REMAIN_RE, box=remain_box))

        if not self.click_entry_confirm(click_card, entered, window=6):
            self.log_warning(f"未进入{self._game_name}", screenshot=True)
            return False
        if not self.ocr(match=self._title_re, box=title_box):
            # 活动名没改、卡片上的大字也没读到，按剩余次数进来的：把这一页的标题记下来当玩法名
            hit = next(iter(self.ocr(box=title_box) or ()), None)
            if hit is not None:
                self._card_name = _squash(hit.name)
                self.log_info(f"玩法页的标题读作「{self._card_name}」，后面按它认")
        self.log_info(f"进入{self._game_name}")
        return True

    def _card_hits(self, frame):
        """活动首页整屏的文字命中；两块重叠区里的同一段文字只留一份。"""
        hits = []
        for box in self.CARD_SEARCH_BOXES:
            for hit in self.ocr(box=self.box_of_screen(*box), frame=frame) or []:
                if not any(_same_spot(other, hit) for other in hits):
                    hits.append(hit)
        return hits

    def _tower_card(self, frame=None):
        """活动首页上爬塔玩法的卡片，返回点击框；找不到返回 None。卡片是竖排的大字名字，
        旁边带小字标签「战斗」：标签和活动名一起读到就点名字；「战斗」标签只有一张时点它
        旁边那一列大字（活动名对不上时的玩法名），没有大字就点标签；只读到一列竖排的活动名
        也点它（横排的不是卡片，是别的页面上的字）；「战斗」标签不止一张又对不上活动名的
        不猜。"""
        frame = self.frame if frame is None else frame
        if frame is None:
            return None
        hits = self._card_hits(frame)
        labels = [hit for hit in hits if _CARD_LABEL == _squash(hit.name)]
        names = [hit for hit in hits if self.EVENT_NAME == _squash(hit.name) and self._is_column(hit)]
        height, width = frame.shape[:2]
        for label in labels:
            name = next((hit for hit in names if self._side_by_side(hit, label, width, height)), None)
            if name is not None:
                return name
        if len(labels) == 1:
            columns = [hit for hit in hits if self._tall_column(hit, labels[0])
                       and self._side_by_side(hit, labels[0], width, height)]
            return min(columns, key=lambda hit: self._column_gap(hit, labels[0])) if columns else labels[0]
        return names[0] if names and not labels else None

    @staticmethod
    def _side_by_side(name, label, width, height):
        """两个文字框纵向有重叠、横向挨着（标签贴在名字的任意一侧）。"""
        return (min((label.y + label.height) / height, (name.y + name.height) / height)
                > max(label.y / height, name.y / height)
                and GameEventsBattleTask._column_gap(name, label) / width < 0.06)

    @staticmethod
    def _column_gap(name, label):
        """两个文字框之间的横向空隙，贴着或叠着记 0。"""
        return max(label.x - name.x - name.width, name.x - label.x - label.width, 0)

    @staticmethod
    def _is_column(hit):
        """竖排的一列字（比宽高）。"""
        return hit.height > hit.width

    @staticmethod
    def _tall_column(hit, label):
        """比标签高出一大截的竖排文字：卡片上的大字名字。"""
        return GameEventsBattleTask._is_column(hit) and hit.height > 1.5 * label.height

    # ---------- 连战 ----------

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

            self.info_set("步骤", f"{self._game_name}准备")
            if not self._select_tower_team():
                self.log_warning("未能选中队伍预设")
                return False

            cleared = 0
            lose_streak = 0
            first_battle = True
            while cleared < limit and lose_streak < self.MAX_LOSE_STREAK and self.enabled:
                if self._stamina_recent():
                    self._stamina_quit("爬塔")
                    break
                # 首场自动战斗确认成功后续场沿用已锁阵容（任意一场确认生效，不限首场）；
                # 未确认或不确定时逐场复检，失败仅告警按当前阵容挑战
                if not self.lock_lineup_while_auto_pending(self.LOCK_BOX, confirm=3):
                    self.log_warning("未能确认阵容已锁定，使用当前阵容挑战")
                if not self._start_challenge():
                    if self._stamina_recent():
                        self._stamina_quit("爬塔")
                        break
                    return bool(self.ocr(match=self._title_re, box=self.box_of_screen(*self.TITLE_BOX))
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
                if not self._dismiss_continue_screens(what=f"{self._game_name}奖励弹窗", probe_time_out=0.7):
                    return False
                if cleared < limit and lose_streak < self.MAX_LOSE_STREAK:
                    self._grind_rest("爬塔")
            if lose_streak >= self.MAX_LOSE_STREAK:
                self.log_warning(f"连续失败 {lose_streak} 场，结束爬塔。本次已胜 {cleared} 场。", screenshot=True)
                return False
            return True
        finally:
            self._back_home_after_task()

    def _select_tower_team(self):
        team_name = self._preset_swap_team()
        if not team_name:
            return True
        self.info_set("步骤", "队伍预设")
        entry = self._preset_entry()
        if entry is None:
            self.log_warning("玩法页上没找到「队伍预设」入口", screenshot=True)
            return False
        entry_box, entry_point = entry
        return self.switch_team_by_page_panel(
            team_name, str(self.config.get("Group Name") or "").strip(),
            entry_box=entry_box, entry_point=entry_point,
            group_box=self.PRESET_GROUP_BOX, name_box=self.PRESET_NAME_BOX,
            go_box=self.PRESET_GO_BOX, open_re=_PRESET_HINT_RE, open_box=self.PRESET_HINT_BOX,
            entry_text=_PRESET_ENTRY_RE.pattern, scrollbar=self.PRESET_SCROLLBAR,
        )

    def _preset_entry(self):
        """玩法页「队伍预设」入口的 (文字框, 图标点击点)。整排按钮的文字被连读成一行时，
        按字数把「队伍预设」在行里占的一段切出来：图标在这一段的正上方。找不到返回 None。"""
        row = self.ocr(match=_PRESET_ENTRY_RE, box=self.box_of_screen(*self.PRESET_LABEL_ROW_BOX)) or []
        hit = next((hit for hit in row if _PRESET_ENTRY_RE.search(_squash(hit.name))), None)
        if hit is None:
            return None
        height, width = self.frame.shape[:2]
        text = _squash(hit.name)
        span = _PRESET_ENTRY_RE.search(text)
        left, right = hit.x / width, (hit.x + hit.width) / width
        label_left = left + (right - left) * span.start() / len(text)
        label_right = left + (right - left) * span.end() / len(text)
        top, bottom = self.PRESET_LABEL_ROW_BOX[1], self.PRESET_LABEL_ROW_BOX[3]
        return ((label_left, top, label_right, bottom),
                ((label_left + label_right) / 2, self.PRESET_ENTRY_ICON_Y))

    def _start_challenge(self):
        box = self.box_of_screen(*self.CHALLENGE_BOX)

        clicked = False

        def click_button():
            nonlocal clicked
            if not self._stamina_recent() and self.wait_click_ocr(
                    match=_CHALLENGE_RE, box=box, time_out=1 if clicked else 2,
                    raise_if_not_found=False, after_sleep=1):
                clicked = True

        started = self.click_entry_confirm(
            click_button, lambda: self._stamina_recent() or (clicked and not self.ocr(match=_CHALLENGE_RE, box=box)),
            window=3, signal='disappear', pre_check=False)
        if not started:
            self.log_warning(f"未确认{self._game_name}已开始挑战", screenshot=True)
        return started and not self._stamina_recent()

    def _read_remaining(self):
        """读奖励预览那一行的「剩余 N 次」，读不到返回 -1。顶栏的计数器各期的位置和含义
        都不同（别的货币也在那里），不当剩余次数用。"""
        line = self.wait_ocr(match=_REMAIN_RE, box=self.box_of_screen(*self.REMAIN_BOX),
                             raise_if_not_found=False, time_out=3)
        match = _REMAIN_RE.search(line[0].name) if line else None
        if match:
            return int(match.group(1))
        self.log_warning("未读到剩余挑战次数", screenshot=True)
        return -1
