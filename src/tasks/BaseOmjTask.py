"""阴阳师任务公共基类：组合主页导航/门禁、拟人化/留证、后台消息滑动、统计小结、每日上限记账与
按日状态文件，提供安全执行与通用工具；任务的收尾回主页也在这里统一保证。"""
import random
import re
import time
from functools import wraps

from ok import BaseTask, TaskDisabledException, TriggerTask

from src.tasks.mixins import (
    DailyCapMixin,
    DailyStateMixin,
    HomeNavMixin,
    HumanizeMixin,
    StatsMixin,
    SwipeBackendMixin,
)


def _finish_at_home(run):
    """包住任务的 run()：每轮开头清掉「保留现场」标记，返回或抛错之后走一遍收尾回主页。"""
    @wraps(run)
    def wrapper(self, *args, **kwargs):
        self._keep_scene = False
        try:
            return run(self, *args, **kwargs)
        finally:
            self._finish_at_home()
    wrapper._returns_home = True
    return wrapper


class BaseOmjTask(HomeNavMixin, StatsMixin, DailyCapMixin, DailyStateMixin, HumanizeMixin, SwipeBackendMixin,
                  BaseTask):
    """阴阳师所有业务任务的统一基类。

    能力构成见 mixins/：导航与门禁 HomeNavMixin、运行统计 StatsMixin（_bump/超时记账/
    log_summary）、每日上限记账 DailyCapMixin、按日状态文件 DailyStateMixin、拟人化与留证
    HumanizeMixin、后台消息滑动 SwipeBackendMixin；本类只保留安全执行包装、全局对象代理与
    通用工具。

    收尾回主页由基类统一保证：自己写了 run() 的任务一经定义就被包上 _finish_at_home，打完、
    中途 return False、抛错，结束时人不在主页就回主页（_back_home_if_away，已在主页不动作），
    流程里不必再各写一遍 try/finally。要留在当前画面的收尾在流程里把 _keep_scene 置 True。"""

    # 任务结束后不在主页就回主页。结束时不该回主页的任务（重启游戏）设 False，校验类另有自己的收尾
    RETURN_HOME_AFTER: bool = True
    # 这一轮的收尾要留在当前画面（转场/结算待下次核对、战斗中失去画面）：收尾不回主页
    _keep_scene = False

    def __init_subclass__(cls, **kwargs):
        """给每个自己写 run() 的任务包上收尾回主页；后台触发任务一轮一轮地跑，不包。"""
        super().__init_subclass__(**kwargs)
        run = cls.__dict__.get('run')
        if run is not None and not issubclass(cls, TriggerTask) and not getattr(run, '_returns_home', False):
            cls.run = _finish_at_home(run)

    def _finish_at_home(self):
        if self.RETURN_HOME_AFTER and not self._keep_scene:
            self._back_home_if_away()

    @staticmethod
    def _first_int(text, default=None):
        """从 OCR 文本里取第一个整数；读不到返回 default（调用方按保守策略传 0/None）。
        千分位逗号（半角/全角）先剥掉再取：大数 OCR 成 '3,083,419' 时不剥只抓到 '3'。"""
        nums = re.findall(r'\d+', (text or '').replace(',', '').replace('，', ''))
        return int(nums[0]) if nums else default

    def find_best_feature(self, names, **kwargs):
        """掩膜/非常规匹配方法的统一入口：find_feature 不截断（强制 limit=0），
        全局取最高置信框。

        find_one 的默认 limit=1 只对 CCOEFF 走 minMaxLoc 全局最大；其余方法
        （掩膜 CCORR 等）走 NMS 后按空间序截断——丢弃最高分命中、留下最靠左上
        的过阈点。掩膜 CCORR 的地板分高（实测搜索区内最低 0.69），阈给低时必然
        踩中框角落。需要掩膜或非默认 match_method 时一律走本方法，不要直接
        find_one（AST 契约 tests/test_framework_match_semantics.py ③）。"""
        kwargs['limit'] = 0
        return max(self.find_feature(names, **kwargs),
                   key=lambda box: box.confidence, default=None)

    def _drop_config_keys(self, *keys):
        """裁剪本任务用不到的继承配置键（默认值/描述/类型三处同步移除）。

        配置项只应在界面出现于真正使用它的任务；子类对继承来但无意义的键
        统一用这里裁掉，避免界面残留无效参数。
        """
        for key in keys:
            self.default_config.pop(key, None)
            self.config_description.pop(key, None)
            self.config_type.pop(key, None)

    def info_set(self, key, value):
        # 「步骤」值加时刻前缀：信息页里 Log/Warning/Error 的滚动历史已由
        # src/ui/log_patch.py 打 [HH:MM:SS]，自定义键的当前值原本无时间信息，
        # 出问题时对不上日志时间线
        if key == '步骤' and isinstance(value, str) and value:
            value = f"[{time.strftime('%H:%M:%S')}] {value}"
        super().info_set(key, value)

    # 「点击屏幕继续」追加屏（奖励碗/三连胜聚宝盆/副本结算等）的统一判据与动作区。
    # 门控必须用全词匹配——点击区落在突破盘面上是「刷新」钮，模糊备选词会抬误开门风险。
    # 放基类单源：除战斗收尾外，登录/场景门（_settle_gate_nudge）与 Back_Home 循环也要
    # 用它把崩溃残留的结算停靠页点掉（该页主页/返回/关闭模板与 OCR 全不命中，会卡死门）
    CONTINUE_TIP_RE = re.compile('点击屏幕继续')
    CONTINUE_TIP_BOX = (0.34, 0.87, 0.67, 1)       # 底部 tip 条带（与 Find_finish 的 tip_box 同框）
    CONTINUE_TAP_RECT = (0.72, 0.82, 0.88, 0.92)   # tip 在场时的盲点区（弹窗层全屏吃点击）

    # 「获得奖励」通用弹窗（领取类动作后弹出）的统一判据与动作区，放基类单源：礼包屋/邮件/
    # 悬赏/探索清扫/契灵购盘/活动首进领票/狭间红蛋此前各写一份，框与正则各不相同。弹窗是
    # 压暗遮罩的全屏模态，面板外任意空白点击都只关弹窗（到不了底下的页面）。标题有两种
    # 竖直位置——高卷轴型靠上（邮件/狭间）、矮面板型居中（悬赏/地域鬼王）——框取并集：
    # 真实帧 OCR 五张正样本全命中（多数任务原框只认自己那一页）。门控用四字短语
    # 「获得奖励」（re.search）：宽松的「奖励」会误中奖励页表头、领取确认弹窗等宿主文字
    REWARD_SCROLL_RE = re.compile('获得奖励')
    REWARD_SCROLL_BOX = (0.30, 0.17, 0.72, 0.42)
    REWARD_SCROLL_TAP_RECT = (0.15, 0.18, 0.25, 0.28)  # 面板外左上空白
    # 点「开启」被别的寮集体活动挡住时弹的系统提示（画面中部横条）：狭间、宴会等代开共用。
    # 提示压在确认弹窗的首行上，弹窗留着不关，读到它就该点「取消」收场。
    # 「开」后面的「启」「一个」时有时无（实帧读作「同一时间只能开启个阴阳寮集体活动」），
    # 所以从「开」到「阴阳寮」之间放开头三个字
    GUILD_BUSY_RE = re.compile('同一时间只能开.{0,3}阴阳寮集体活动')
    GUILD_BUSY_BOX = (0.25, 0.28, 0.75, 0.39)

    # ---------- 全局对象属性代理 ----------
    # 状态挂在所属实例的 App（self._app.my_app）上：同进程多实例时各实例状态互不串扰；
    # 单测以 app=None 构造时退回任务实例本地兜底值，保持隔离语义。
    def _state_owner(self):
        app = getattr(self, '_app', None)
        my_app = getattr(app, 'my_app', None) if app is not None else None
        return my_app if my_app is not None else self

    @property
    def home_ui(self):
        owner = self._state_owner()
        if owner is self:
            return getattr(self, '_home_ui_local', 2)
        return owner.home_ui

    @home_ui.setter
    def home_ui(self, value):
        owner = self._state_owner()
        if owner is self:
            self._home_ui_local = value
        else:
            owner.home_ui = value

    @property
    def logged_in(self):
        owner = self._state_owner()
        if owner is self:
            return getattr(self, '_logged_in_local', False)
        return owner.logged_in

    @logged_in.setter
    def logged_in(self, value):
        owner = self._state_owner()
        if owner is self:
            self._logged_in_local = value
        else:
            owner.logged_in = value

    @property
    def onetime_failed(self):
        owner = self._state_owner()
        if owner is self:
            return getattr(self, '_onetime_failed_local', False)
        return owner.onetime_failed

    @onetime_failed.setter
    def onetime_failed(self, value):
        owner = self._state_owner()
        if owner is self:
            self._onetime_failed_local = value
        else:
            owner.onetime_failed = value

    @property
    def schedule_failed(self):
        owner = self._state_owner()
        if owner is self:
            return getattr(self, '_schedule_failed_local', False)
        return owner.schedule_failed

    @schedule_failed.setter
    def schedule_failed(self, value):
        owner = self._state_owner()
        if owner is self:
            self._schedule_failed_local = value
        else:
            owner.schedule_failed = value

    @property
    def failed_task(self):
        owner = self._state_owner()
        if owner is self:
            return getattr(self, '_failed_task_local', '')
        return owner.failed_task

    @failed_task.setter
    def failed_task(self, value):
        owner = self._state_owner()
        if owner is self:
            self._failed_task_local = value
        else:
            owner.failed_task = value

    @property
    def fail_count(self):
        """连续失败计数字典 {任务名: 次数}；只就地增改，不提供 setter。"""
        owner = self._state_owner()
        if owner is self:
            counts = getattr(self, '_fail_count_local', None)
            if counts is None:
                counts = self._fail_count_local = {}
            return counts
        return owner.fail_count

    @property
    def pending_tasks(self):
        owner = self._state_owner()
        if owner is self:
            tasks = getattr(self, '_pending_tasks_local', None)
            if tasks is None:
                tasks = self._pending_tasks_local = []
            return tasks
        return owner.pending_tasks

    @pending_tasks.setter
    def pending_tasks(self, value):
        owner = self._state_owner()
        if owner is self:
            self._pending_tasks_local = value
        else:
            owner.pending_tasks = value

    def _clear_flags(self):
        self.onetime_failed = False
        self.schedule_failed = False
        self.failed_task = ""

    # ---------- 任务安全执行包装 ----------
    def run_safe(self):
        """包装 run()：统计当日活跃时长，并维护 fail_count、onetime_failed 与 failed_task。"""
        # 供自带活跃计时的任务识别当前处于 run_safe 内，避免重复累计
        previous_in_run_safe = getattr(self, "_in_run_safe", False)
        self._in_run_safe = True
        t0 = time.time()
        try:
            return self._run_safe_body()
        finally:
            try:
                self._record_active(time.time() - t0)
            finally:
                self._in_run_safe = previous_in_run_safe

    def _run_safe_body(self):
        # 调度器路径每轮启动前重置人类行为与统计时钟（界面直接启动的任务在各自 run() 入口重置）
        self._humanize_reset()
        if self.logged_in:
            self.unexpected_error()
            if self.logged_in and (btns := self.find_feature('Daily_New_Cancel', box=self.B('Cancel_Box'), threshold=0.7)):
                self.click(btns[0], after_sleep=0.2)
                self.log_info('关闭日常弹窗')
        if not self.logged_in:
            if not self.executor.device_manager.device_connected():
                self.log_info("游戏未启动，尝试启动...")
                if not self.start_game():
                    self.log_warning("请手动启动游戏")
                    return False
            elif not self._wait_for_login():
                self.log_warning("未确认进入游戏场景")
                return False

        try:
            result = self.run()
            if result is False:
                if self.logged_in:
                    self.fail_count[self.name] = self.fail_count.get(self.name, 0) + 1
                self.onetime_failed = True
                self.failed_task = self.name
                self.log_error(f"[{self.name}] 返回 False，fail_count={self.fail_count.get(self.name, 0)}",
                               notify=True)
                return False
            self.fail_count[self.name] = 0  # 成功归零
            return True
        except TaskDisabledException:
            self.log_info(f"[{self.name}] 已停止")
            raise
        except Exception as e:
            self.fail_count[self.name] = self.fail_count.get(self.name, 0) + 1
            self.onetime_failed = True
            self.failed_task = self.name
            self.log_error(f"[{self.name}] 异常: {e}，fail_count={self.fail_count.get(self.name, 0)}",
                           notify=True)
            return False

    # ---------- 玩法每日上限与运行统计 ----------
    # 已拆分至 Mixin：每日上限记账（_game_day/_daily_capped/_mark_daily_capped/_cap_hit…）
    # 见 mixins/daily_cap.DailyCapMixin；运行统计与小结（_stat_dict/_bump/wait_until 超时
    # 记账/log_summary）见 mixins/stats.StatsMixin。

    # ---------- 通用定位与点击工具 ----------
    def ocr_and_click(self, match, sleep: float = 0.5, time_out: float = 6, box=None,
                      random_click: bool = True, raise_if_not_found=False,
                      post_action=None, *, after_sleep: float | None = None) -> bool:
        """读取匹配文字并点击。after_sleep 指定点击后的等待时间，旧调用可用第二个位置参数。"""
        delay = sleep if after_sleep is None else after_sleep
        if isinstance(match, re.Pattern):
            pattern = match
        else:
            if isinstance(match, str):
                match = [match]
            pattern = re.compile('|'.join(match))
        results = self.wait_ocr(match=pattern, box=box, threshold=0.7,
                                time_out=time_out, raise_if_not_found=raise_if_not_found,
                                post_action=post_action)
        if results:
            r = results[0]
            if random_click:
                rx = random.uniform(0.15, 0.85)
                ry = random.uniform(0.15, 0.85)
                self.click_box(r, relative_x=rx, relative_y=ry, after_sleep=delay)
            else:
                self.click_box(r, after_sleep=delay)
            self.log_info(f"OCR 命中 '{r.name}' 并点击")
            return True
        return False

    def B(self, name: str):
        """快捷获取特征搜索 Box：self.B('Home_Sign') -> Box 对象。"""
        from src.feature_boxes import BOX
        coords = BOX.get(name, BOX["full"])
        return self.box_of_screen(*coords)

    # ---------- 通用弹窗收口 ----------
    def dismiss_reward_scroll(self, time_out=0.0, tap_rect=None, attempts=2, what="获得奖励卷轴"):
        """「获得奖励」弹窗在场则点面板外空白关掉，点到标题消失为止（最多 attempts 次）。

        time_out>0 先等它弹出（领取动作到弹窗渲染有延迟）；=0 单帧探测（调用方已知状态）。
        tap_rect 缺省点左上空白；调用方想固定点本场景的空白位时自带动作区。
        返回 True=已关；None=不在场；False=点了 attempts 次仍在（已告警留证）。"""
        box = self.box_of_screen(*self.REWARD_SCROLL_BOX)
        hit = (self.wait_ocr(match=self.REWARD_SCROLL_RE, box=box, raise_if_not_found=False,
                             time_out=time_out) if time_out > 0
               else self.ocr(match=self.REWARD_SCROLL_RE, box=box))
        if not hit:
            return None
        rect = tap_rect or self.REWARD_SCROLL_TAP_RECT
        closed = self.click_entry_confirm(
            lambda: self.click_rect_random(rect, after_sleep=1),
            lambda: not self.ocr(match=self.REWARD_SCROLL_RE, box=box),
            window=2, attempts=attempts, poll_range=(0.4, 0.5), signal='disappear',
            pre_check=False)
        if not closed:
            self.log_warning(f"{what}点了 {attempts} 次仍未关闭", screenshot=True)
            self.snapshot(f"{what}-未关")
        return closed

    def guild_activity_busy(self):
        """「同一时间只能开启一个阴阳寮集体活动」提示此刻是否在画面上。"""
        return bool(self.ocr(match=self.GUILD_BUSY_RE, box=self.box_of_screen(*self.GUILD_BUSY_BOX)))
