"""拟人行为与留证 Mixin：包含随机点击与延时、时间制休息/摸鱼、宏观作息状态机及异常留证截图。"""
import math
import os
import random
import re
import sys
import time
from collections import deque
from datetime import datetime, timedelta


class HumanizeMixin:
    """拟人化输入、作息控制、主页摸鱼与异常现场留证能力。

    依赖（混入方须同时提供）：HomeNavMixin 的 _home_visible/in_home_and_back、
    SwipeBackendMixin 的 _swipe、StatsMixin 的 _bump/_stat_dict（本 mixin 的
    _humanize_reset 每轮清零），框架原语 wait_ocr/screenshot/B/box_of_screen/
    get_box_by_name/log_*/logger 与任务侧的战斗预算属性（_attack_budget 等）。
    """

    # 拟人输入参数：点击采用截断正态落点与随机按压时长
    _CLICK_SIGMA = 0.15      # 落点标准差（占目标框尺寸的比例）
    _CLICK_RANGE = (0.15, 0.85)
    _PRESS_RANGE = (0.05, 0.12)
    _last_click_rel = (0.5, 0.5)   # 最近一次 click_box 实际使用的相对落点

    # ---------- 伪装人类（时间制摸鱼与休息） ----------
    # 单人会话开启后，按独立时钟（_idle_next_at / _rest_next_at）分别触发主页摸鱼与战斗间隙短休；
    # 摸鱼的触发点 = 主页锚点（in_home_and_back 落位后顺路判断，见 idle_at_home_anchor）+
    # 少数循环任务的显式调用点；队长、队员及多人玩法（TEAM_SESSION）通过 humanize_allowed 统一禁用。
    # 多人会话里只保留等待的节拍抖动（±8%）和走神停顿（见 sleep，仿人类行为不分单多人）：
    # 摸鱼、休息一律不做，任何新的调用点（含强制模式的摸鱼）都要先过 humanize_allowed。
    _IDLE_CLOCK = '_idle_next_at'
    _REST_CLOCK = '_rest_next_at'
    TEAM_SESSION = False    # 多人玩法任务类置 True：与身份无关，摸鱼、休息一律不做

    # 伪装人类的三个独立配置项（取代旧的 "1,10,25" 打包字符串）：
    # 开关单独一个 bool，间隔下/上限各自一个整数，关闭时通过 sub_configs 隐藏数值行。
    # 留证截图与拟人行为同属本 mixin 的"留证"能力，一并在这里声明。
    HUMANIZE_DEFAULTS = {'Humanize Enable': True, 'Humanize Min': 10, 'Humanize Max': 25,
                         'Evidence Shots': True}
    HUMANIZE_DESCRIPTION = {
        'Humanize Enable': '伪装人类总开关：单人模式下按下方间隔随机休息、庭院摸鱼；'
                           '队长、队员、自动匹配、公开组队等多人玩法不做休息和摸鱼。'
                           '等待时长的抖动和偶尔的走神停顿不受本开关影响，单人多人都做',
        'Humanize Min': '两次休息/摸鱼之间的最小间隔（分钟）',
        'Humanize Max': '两次休息/摸鱼之间的最大间隔（分钟）',
        'Evidence Shots': '留证截图：在说不清画面长什么样的异常节点（识别失败、点击没反应、被弹窗打断等）'
                          '自动把当前画面存到 screenshots/evidence/，方便事后排查',
    }
    HUMANIZE_TYPE = {
        'Humanize Enable': {'sub_configs': {True: ['Humanize Min', 'Humanize Max']}},
        'Humanize Min': {'min': 1, 'max': 720},
        'Humanize Max': {'min': 1, 'max': 720},
    }

    def _init_humanize_config(self):
        """把伪装人类的独立配置项并入任务配置；战斗/探索/突破类任务在 __init__ 末尾调用。"""
        self.default_config.update(self.HUMANIZE_DEFAULTS)
        self.config_description.update(self.HUMANIZE_DESCRIPTION)
        self.config_type.update(self.HUMANIZE_TYPE)

    # ---------- 宏观作息 ----------
    # Rest Window：夜间休息窗（如 "2:00-8:00"，支持跨夜）；Daily Active Hours：每日活跃时长上限（小时，0=不限），
    # 达上限后休息 Long Rest Minutes 分钟并清零累计；状态挂在所属实例 App 上跨任务共享（多开互不串扰）。

    def _schedule_state(self):
        """作息共享状态：首次访问时在所属实例 App 上初始化完整结构；
        无 App 构造（测试/工具场景）退回任务实例属性，保持原容忍语义。"""
        initial = {'date': None, 'active': 0.0, 'rest_until': None, 'rest_why': ''}
        owner = getattr(self, '_app', None)
        if owner is None:
            owner = self
        state = getattr(owner, '_humanize_schedule_state', None)
        if state is None:
            state = owner._humanize_schedule_state = dict(initial)
        return state

    # 庭院闲逛（空地随机点击让角色走动）已删除：主页乱点会导致位移、还可能误触
    # 附近入口；摸鱼只保留不动地面的动作
    IDLE_ACTIONS = ('chat', 'shikigami', 'stare')
    IDLE_LABELS = {'chat': '开聊天围观',
                   'shikigami': '瞄一眼式神录', 'stare': '原地发呆'}

    # 聊天面板为左半屏非模态浮层：最左列为频道标签，中部为消息区，右缘中部为「◀」收起按钮
    _CHAT_TABS = re.compile('系统|世界|阴阳寮|附近|守护|回归|密友|应援寮')
    _CHAT_BUBBLE = (0.943, 0.045)      # 右上角聊天气泡中心
    _CHAT_COLLAPSE = (0.516, 0.551)    # 面板右缘「◀」收起按钮

    # ---------- 留证截图 ----------
    # 通过 snapshot / remember_frame / dump_evidence 保存异常现场至 screenshots/evidence/，
    # 配置 Evidence Shots=0 可关闭；文件总数受 _EVIDENCE_CAP 上限约束，避免触发框架整目录清理。
    _EVIDENCE_CAP = 150
    _EVIDENCE_FRAMES = 3

    @staticmethod
    def _gauss_rel(center, sigma=0.15, lo=0.15, hi=0.85):
        """截断正态分布：围绕 center 采样，越界重抽，失败回退至夹紧后的 center。"""
        for _ in range(8):
            v = random.gauss(center, sigma)
            if lo <= v <= hi:
                return v
        return min(max(center, lo), hi)

    @staticmethod
    def _gauss_offset(sigma, cap):
        """生成均值 0、标准差 sigma 且截断在 ±cap 内的正态偏移；越界重抽以避免端点堆积。"""
        for _ in range(8):
            v = random.gauss(0, sigma)
            if abs(v) <= cap:
                return v
        return random.uniform(-cap, cap)

    def _rect_random_point(self, rect, margin=0.1):
        """在矩形内取随机点（默认中间 80% 区域）。支持相对坐标元组 (x1,y1,x2,y2) 或 Box 对象。"""
        if hasattr(rect, 'x'):  # Box 对象，转相对坐标
            h, w = self.frame.shape[:2]
            rect = (rect.x / w, rect.y / h, (rect.x + rect.width) / w, (rect.y + rect.height) / h)
        x1, y1, x2, y2 = rect
        x = random.uniform(x1 + (x2 - x1) * margin, x2 - (x2 - x1) * margin)
        y = random.uniform(y1 + (y2 - y1) * margin, y2 - (y2 - y1) * margin)
        return x, y

    def click_rect_random(self, rect, margin=0.1, after_sleep=1):
        """在矩形内随机取点并点击。"""
        x, y = self._rect_random_point(rect, margin)
        self.click_relative(x, y, after_sleep=after_sleep)

    def wait_click_feature(self, feature, *args, relative_x=None, relative_y=None, **kwargs):
        """重写框架方法：通过 click_box 在匹配框内按截断正态分布落点点击。
        未指定相对位置时以框中心为散布中心。"""
        if relative_x is None:
            relative_x = 0.5
        if relative_y is None:
            relative_y = 0.5
        result = super().wait_click_feature(feature, *args,
                                            relative_x=relative_x,
                                            relative_y=relative_y, **kwargs)
        if result:
            self.log_info(f"随机点击相对位置: {self._last_click_rel[0]:.3f}, {self._last_click_rel[1]:.3f}")
        return result

    def wait_click_ocr(self, *args, after_sleep=0, recheck_time=0, **kwargs):
        """重写框架方法：OCR 识别后随机点击匹配框内位置，而非中心。
        recheck_time 仅为兼容框架签名保留，本实现不使用。"""
        result = super().wait_ocr(*args, **kwargs)
        if result is not None:
            rx = random.uniform(0.15, 0.85)
            ry = random.uniform(0.15, 0.85)
            self.log_info(f"随机点击相对位置: {rx:.3f}, {ry:.3f}")
            self.click_box(result, relative_x=rx, relative_y=ry, after_sleep=after_sleep)
            return result
        return None

    def click(self, *args, **kwargs):
        # 未显式指定按压时长（或为框架默认极短按压）时替换为随机按压时长
        dt = kwargs.get('down_time')
        if dt is None or dt <= 0.03:
            kwargs['down_time'] = random.uniform(*self._PRESS_RANGE)
        return super().click(*args, **kwargs)

    def click_relative(self, x, y, *args, **kwargs):
        # 固定相对坐标加入截断正态随机偏移（约 x±0.35%、y±0.5%），避免落点恒定
        x = min(max(x + self._gauss_offset(0.0015, 0.0035), 0.0), 0.999)
        y = min(max(y + self._gauss_offset(0.0021, 0.005), 0.0), 0.999)
        # 仅写入日志文件，避免高频点击刷屏任务状态面板
        self.logger.info(f"点击相对位置: {x:.3f}, {y:.3f}")
        return super().click_relative(x, y, *args, **kwargs)

    def click_box(self, box=None, relative_x=0.5, relative_y=0.5, raise_if_not_found=False,
                  move_back=False, move=True, down_time=0.01, after_sleep=1):
        # 在目标框内 15%~85% 范围按截断正态分布随机取点点击
        if isinstance(box, list):
            if len(box) > 0:
                box = box[0]
        if isinstance(box, str):
            box = self.get_box_by_name(box)
        if not box:
            self.logger.error("click_box box is None")
            if raise_if_not_found:
                raise Exception("click_box box is None")
            return
        rx = self._gauss_rel(relative_x, self._CLICK_SIGMA, *self._CLICK_RANGE)
        ry = self._gauss_rel(relative_y, self._CLICK_SIGMA, *self._CLICK_RANGE)
        self._last_click_rel = (rx, ry)
        x, y = int(box.x + box.width * rx), int(box.y + box.height * ry)
        return self.click(x, y, name=box.name, move_back=move_back, move=move,
                          down_time=down_time, after_sleep=after_sleep)

    def _humanize_gap_minutes(self):
        """读取伪装人类的间隔配置，返回 (下限, 上限) 分钟；未开启或数值非法返回 None。"""
        if not self.config.get("Humanize Enable"):
            return None
        lo = self._num_config("Humanize Min", 10)
        hi = self._num_config("Humanize Max", 25)
        if lo <= 0 or hi <= 0:
            return None
        return (min(lo, hi), max(lo, hi))

    def _humanize_reset(self):
        """每轮运行入口重置人类行为时钟、统计计数、留证配额缓存及挑战时限状态。"""
        self._idle_next_at = None
        self._rest_next_at = None
        self._idle_in_progress = False
        self._stat_dict = {}
        self._evidence_left = None
        self._time_limit_start = None
        self._attack_budget = None
        self._rest_skip_logged = False
        # _kicked_offline 不在此处清零，由 _coop_gate 确认弹窗消失后清除

    def humanize_allowed(self):
        """单人/多人闸门：仅非多人玩法且 UserStatus 为单人时返回 True，允许休息与摸鱼。
        多人会话（取反）里等待仍有节拍抖动和走神停顿，见 sleep。"""
        if self.TEAM_SESSION:
            return False
        return str(self.config.get("UserStatus") or "单人") == "单人"

    def humanize_due(self, clock=_REST_CLOCK):
        """时间制到期判断：首次调用仅排期随机间隔并返回 False，到期返回 True；多人会话恒返回 False。"""
        gap = self._humanize_gap_minutes()
        if gap is None or not self.humanize_allowed():
            return False
        nxt = getattr(self, clock, None)
        if nxt is None:
            setattr(self, clock, time.time() + random.uniform(*gap) * 60)
            return False
        return time.time() >= nxt

    def humanize_done(self, clock=_REST_CLOCK):
        """消费本次人类行为额度并排期下一次随机间隔。"""
        gap = self._humanize_gap_minutes()
        if gap is not None and self.humanize_allowed():
            setattr(self, clock, time.time() + random.uniform(*gap) * 60)
            self._bump('rest' if clock == self._REST_CLOCK else 'idle')

    def sleep(self, timeout):
        """对 >=0.05s 的等待加入拟人抖动：对数正态幅度伸缩（单人 ±15%，多人
        玩法/组队状态减半 ±8%——多人同步点更敏感但也不能零抖动地整拍发送）；
        >=30s 的长等待仅向上浮动以保证下限；>=0.8s 的等待小概率额外停顿模拟走神。
        节拍抖动和走神停顿都是仿人类行为：单人和多人会话都做，也不依赖「Humanize Enable」
        ——固定节拍的暴露面与开关无关；多人会话里不做的是休息和摸鱼，见 humanize_allowed。"""
        if timeout >= 0.05:
            status = str(self.config.get("UserStatus") or "单人") if isinstance(self.config, dict) else "单人"
            team = self.TEAM_SESSION or status != "单人"
            amp = 0.08 if team else 0.15
            if timeout >= 30:
                timeout *= random.uniform(1.0, 1.0 + amp)
            else:
                timeout *= math.exp(random.gauss(0, amp))
                if timeout >= 0.8 and random.random() < 0.07:
                    timeout += random.uniform(0.2, 0.6)  # 走神停顿
        return super().sleep(timeout)

    @staticmethod
    def _hm_range(text):
        """解析时间段文本（如 '2:00-8:00'）为 ((h1, m1), (h2, m2))；空或非法返回 None。"""
        m = re.match(r'^\s*(\d{1,2})\s*[:：]\s*(\d{1,2})\s*[-~—至到]\s*(\d{1,2})\s*[:：]\s*(\d{1,2})\s*$',
                     str(text or ''))
        if not m:
            return None
        h1, m1, h2, m2 = map(int, m.groups())
        if h1 > 23 or h2 > 23 or m1 > 59 or m2 > 59 or (h1, m1) == (h2, m2):
            return None
        return (h1, m1), (h2, m2)

    def _record_active(self, seconds):
        """把本次运行时长计入当天活跃累计（本实例 App 上跨任务实例共享）。"""
        state = self._schedule_state()
        today = datetime.now().date()
        if state['date'] != today:
            state['date'] = today
            state['active'] = 0.0
        state['active'] += max(0.0, seconds)

    def _num_config(self, key, default):
        try:
            return float(self.config.get(key, default))
        except (TypeError, ValueError):
            return default

    def _schedule_wake(self, now=None):
        """计算当前是否应进入作息休息，返回 (唤醒时间 datetime 或 None, 原因文本)。
        触发每日活跃上限时会清零当日累计并将长休截止时间与原因写入作息状态，跨午夜不中断。"""
        now = now or datetime.now()
        state = self._schedule_state()
        today = now.date()
        if state['date'] != today:
            state['date'] = today
            state['active'] = 0.0
        wake, why = None, ''
        rng = self._hm_range(self.config.get("Rest Window"))
        if rng:
            (h1, m1), (h2, m2) = rng
            cur, start, end = now.hour * 60 + now.minute, h1 * 60 + m1, h2 * 60 + m2
            in_window = start <= cur < end if start < end else (cur >= start or cur < end)   # 同日窗 / 跨夜窗
            if in_window:
                wake = now.replace(hour=h2, minute=m2, second=0, microsecond=0)
                if wake <= now:
                    wake += timedelta(days=1)
                why = '夜间休息窗'
        rest_until = state.get('rest_until')
        if rest_until is not None and rest_until <= now:
            # 长休已结束：清掉过期截止时间，否则下方防抖条件 rest_until is None 永久失效
            state['rest_until'] = None
            rest_until = None
        if rest_until is not None and rest_until > now and (wake is None or rest_until > wake):
            wake, why = rest_until, state.get('rest_why') or '当日活跃已满，长休息'
        limit = self._num_config("Daily Active Hours", 0)
        if limit > 0 and state['active'] >= limit * 3600:
            minutes = max(0.0, self._num_config("Long Rest Minutes", 120))
            until = now + timedelta(minutes=minutes)
            state['active'] = 0.0
            if minutes and (wake is None or until > wake):
                wake, why = until, f'当日活跃已满 {limit:g} 小时，长休息'
                state['rest_until'] = until
                state['rest_why'] = why
        if wake is not None and (wake - now).total_seconds() < 60 and rest_until is None:
            wake = None  # 剩余不足 1 分钟的夜间窗不进入休息；已触发的长休始终走完
        return wake, why

    def humanize_schedule_blocked(self, now=None):
        """非阻塞作息检查（供调度器轮询）：返回 (是否应休息, 原因文本)。"""
        wake, why = self._schedule_wake(now)
        return (False, '') if wake is None else (True, f'{why}，休息到 {wake:%m-%d %H:%M}')

    def humanize_schedule_pause(self, now=None):
        """阻塞作息休息（供长循环任务在轮边界调用）：按 30 秒步进等待至唤醒或停止，返回实际休息秒数。"""
        wake, why = self._schedule_wake(now)
        if wake is None:
            return 0.0
        total = max(0.0, (wake - (now or datetime.now())).total_seconds())
        self.log_info(f"作息：{why}，休息到 {wake:%m-%d %H:%M}（随时可停止）", notify=True)
        done = 0.0
        while done < total and self.enabled:
            step = min(30.0, total - done)
            super().sleep(step)  # 作息休息按准确时长等待，不叠加抖动
            done += step
        self.log_info(f"作息：休息结束（{done / 60:.0f} 分钟）")
        return done

    def idle_humanize(self, force=None):
        """时间制摸鱼：到期且确认在主页时执行一次随机小动作，不在主页则跳过不消费额度。
        force 为 None 时按时钟触发，True 立即随机执行，字符串则执行指定动作（强制模式不消费时钟）。
        多人会话里哪种都不做，返回 (None, 'team_session')。
        返回 (动作名或 None, 状态说明)。"""
        if not self.humanize_allowed():
            return None, 'team_session'
        if force is None:
            if not self.humanize_due(self._IDLE_CLOCK):
                return None, 'not_due'
            # 临近收尾不开新摸鱼（单次围观/发呆 12~90s），剩余预算留给正经场次
            if getattr(self, '_endgame_near', None) is not None and self._endgame_near():
                return None, 'endgame'
        elif not isinstance(force, str) or force not in self.IDLE_ACTIONS:
            force = ''
        if not self._home_visible():
            self.log_info("摸鱼到期但未确认在主页" + ("，保留额度下个边界再试" if force is None else "，跳过"))
            return None, 'not_home'
        action = force or random.choice(self.IDLE_ACTIONS)
        self.log_info(f"摸鱼：{self.IDLE_LABELS[action]}")
        status = ''
        try:
            status = getattr(self, '_idle_' + action)() or ''
        finally:
            self._idle_recover()
            if force is None:
                self.humanize_done(self._IDLE_CLOCK)
        return action, status

    def idle_at_home_anchor(self):
        """主页锚点：确认回到主页的导航出口（in_home_and_back）落位后顺路判断摸鱼时钟。

        此前摸鱼只挂在探索连打轮边界等少数显式调用点，魂土/斗技/御灵/英杰等单刷任务
        的摸鱼时钟连排期都不会发生；挂在复用的主页导航出口
        后所有任务到点即摸。摸鱼动作自身的收尾也会走主页导航，靠 _idle_in_progress
        防重入；显式调用点与本锚点靠时钟去重天然互斥。"""
        if getattr(self, '_idle_in_progress', False):
            return
        self._idle_in_progress = True
        try:
            self.idle_humanize()
        finally:
            self._idle_in_progress = False

    def _idle_recover(self):
        """摸鱼动作统一收尾：若聊天浮层仍开着则补点收起，再通过 in_home_and_back 确保回到主页。"""
        if self.chat_panel_open(1.0):
            # 聊天面板为左半屏浮层，展开时底栏仍可见，需在此显式兜底关闭
            self.log_warning("摸鱼收尾时聊天面板仍开着，再点一次收起按钮")
            self.click_relative(*self._CHAT_COLLAPSE, after_sleep=1.0)
            if self.chat_panel_open(1.0):  # 收起按钮未生效时再点气泡，避免关上后重复打开
                self.click_relative(*self._CHAT_BUBBLE, after_sleep=1.0)
        self.in_home_and_back()

    def chat_panel_open(self, wait=1.5):
        """通过最左侧频道标签列判断聊天面板是否已打开。"""
        return bool(self.wait_ocr(match=self._CHAT_TABS, box=self.box_of_screen(0.0, 0.08, 0.10, 1.0),
                                  time_out=wait, raise_if_not_found=False))

    def _idle_chat(self):
        """打开右上角聊天面板短暂停留（50% 概率在消息区内滑动），再通过气泡或右缘「◀」收起并复核。
        返回 ok / closed_by_collapse / not_opened / left_open。"""
        self.click_relative(*self._CHAT_BUBBLE, after_sleep=1.2)
        if not self.chat_panel_open(2.5):
            self.log_info("聊天面板未确认打开，跳过本次围观")
            self.snapshot('聊天面板未确认打开')
            return 'not_opened'
        self.snapshot('聊天面板打开')
        self.sleep(random.uniform(2.0, 6.0))
        if random.random() < 0.5:
            # 在聊天消息区内部滑动，经 _swipe 按相对坐标换算像素
            self._swipe(random.uniform(0.20, 0.38), random.uniform(0.62, 0.72),
                        random.uniform(0.20, 0.38), random.uniform(0.30, 0.42),
                        duration=random.uniform(0.3, 0.6))
            self.sleep(random.uniform(1.0, 3.0))
        self.click_relative(*self._CHAT_BUBBLE, after_sleep=1.0)
        if not self.chat_panel_open():
            return 'ok'
        self.log_info("聊天面板未收起，点击右缘收起按钮")
        self.click_relative(*self._CHAT_COLLAPSE, after_sleep=1.0)
        if not self.chat_panel_open():
            return 'closed_by_collapse'
        self.log_warning("聊天面板未能正常关闭，交由收尾流程兜底")
        return 'left_open'

    def _idle_shikigami(self):
        """进入式神录短暂停留后返回主页，返回 entered 或 entry_not_found。"""
        def click_shikigami():
            # 底栏模板优先、OCR 兜底；补点时闭包内重新定位入口，防点击被吞后误在庭院发呆
            if self.wait_click_feature('Home_Shikigami_Chronicles', threshold=0.7,
                                       box=self.B('bottom'), raise_if_not_found=False,
                                       time_out=1.5, after_sleep=0.8):
                return
            self.ocr_and_click(['式神'], 1, box=self.B('Home_Shikigami_Chronicles'))

        # 以「预设」页签确认到达（与应用御魂入口同一锚，庭院同框无该文本）；摸鱼场景
        # 窗口收窄到 3 秒，进不去按 entry_not_found 降级，不告警不阻塞
        if not self.click_entry_confirm(click_shikigami,
                                        lambda: self.ocr(match='预设', box=self.B('Home_Shikigami_Presets')),
                                        window=3):
            return 'entry_not_found'
        self.sleep(random.uniform(1.5, 3.5))
        self.wait_click_feature('Back', threshold=0.7, box=self.B('Back'),
                                raise_if_not_found=False, time_out=3, after_sleep=1.0)
        return 'entered'

    def _idle_stare(self):
        """原地发呆等待 12~40 秒（纯等待无副作用）。"""
        secs = random.uniform(12.0, 40.0)
        self.sleep(secs)
        return f'{secs:.0f}s'

    def _evidence_enabled(self):
        _ev = self.config.get("Evidence Shots", True)
        return _ev if isinstance(_ev, bool) else str(_ev).strip().lower() in ("1", "true")

    def _evidence_take(self):
        """检查并扣减留证配额，有余量返回 True；每轮首次调用统计一次目录文件数。"""
        left = getattr(self, '_evidence_left', None)
        if left is None:
            try:
                base = os.path.dirname(os.path.abspath(sys.argv[0])) or os.getcwd()
                folder = os.path.join(base, 'screenshots', 'evidence')
                left = self._EVIDENCE_CAP - sum(len(fs) for _, _, fs in os.walk(folder))
            except Exception:
                left = self._EVIDENCE_CAP
        self._evidence_left = max(0, left - 1)
        return left > 0

    def snapshot(self, label=""):
        """保存当前画面至留证目录（受 Evidence Shots 与配额控制）；无可用画面时跳过。"""
        if not self._evidence_enabled() or not self._evidence_take():
            return None
        try:
            if getattr(getattr(self, 'executor', None), 'frame', None) is None:
                return None
            # 名称中的 / 会被框架按子目录保存
            self.screenshot(f"evidence/{self.__class__.__name__}/{label or 'shot'}")
        except Exception as e:
            self.log_warning(f"留证截图失败: {e}")

    def remember_frame(self):
        if not self._evidence_enabled():
            return
        ring = getattr(self, '_frame_ring', None)
        if ring is None:
            ring = self._frame_ring = deque(maxlen=self._EVIDENCE_FRAMES)
        try:
            frame = getattr(getattr(self, 'executor', None), 'frame', None)
            if frame is not None:
                ring.append(frame[::2, ::2].copy())  # 半分辨率抽样以节省内存与磁盘
        except Exception:
            pass

    def dump_evidence(self, reason):
        """终止性失败时保存最近缓存帧及当前画面。"""
        if not self._evidence_enabled():
            return
        for i, frame in enumerate(getattr(self, '_frame_ring', None) or ()):
            if not self._evidence_take():
                break
            try:
                self.screenshot(f"evidence/{self.__class__.__name__}/{reason}-最近{i + 1}", frame=frame)
            except Exception as e:
                self.log_warning(f"留证截图失败: {e}")
        self.snapshot(reason)
