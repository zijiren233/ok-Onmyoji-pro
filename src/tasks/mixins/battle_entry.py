"""识别准备和战斗状态，处理准备鼓、自动战斗和绿标。"""
import re
import time
from weakref import ref

import cv2
import numpy as np


class _ReadyDrumCheck:
    """在限定的新帧数和时间内，等到两次可点击的亮鼓。"""

    def __init__(self, task, rect):
        self.task = task
        self.rect = rect
        self.previous = None
        self.button = None
        self.regions = ()
        self.frames = 0
        self.started_at = None
        self.first_button = None
        self.quick = False

    def _regions(self, frame):
        for rect in (self.rect or self.task.PREP_READY_BOX, self.task.PREP_PANEL_GO_BOX):
            box = self.task.box_of_screen(*rect)
            yield frame[box.y:box.y + box.height, box.x:box.x + box.width]

    def _clear_window(self):
        self.frames = 0
        self.first_button = None

    def __call__(self):
        frame = self.task.frame
        if frame is not None and self.previous is frame:
            return None
        if frame is None or getattr(self.previous, 'shape', None) != getattr(frame, 'shape', None):
            self._clear_window()
            self.button = None
            self.regions = ()
        self.previous = frame
        if frame is None:
            return None
        now = time.monotonic()
        if self.frames and (self.frames >= self.task.READY_DRUM_CONFIRM_MAX_FRAMES
                            or now - self.started_at > self.task.READY_DRUM_CONFIRM_SECONDS):
            self._clear_window()
        regions = tuple(self._regions(frame)) if isinstance(frame, np.ndarray) else ()
        # 已排除同一张缓存帧。新采集帧的鼓面和预设按钮区域均未改变时可复用识别结果。
        if self.regions and all(np.array_equal(a, b) for a, b in zip(regions, self.regions, strict=True)):
            self.task._coop_gate()
            missed = False
        else:
            self.button, missed = self.task._read_ready_drum(self.rect, previous_button=self.first_button)
            self.regions = tuple(area.copy() for area in regions) if self.button is not None else ()

        if self.task.frame is not frame:
            self.regions = ()
            self.button = None
            self._clear_window()
        elif self.button is not None:
            if self.quick or self.frames:
                self._clear_window()
                return self.button
            self.first_button = self.button
            self.started_at = now
            self.frames = 1
        elif missed and self.frames:
            self.frames += 1
        else:
            self._clear_window()
        return None


class BattleEntryMixin:
    PREP_READY_BOX = (0.84, 0.75, 1.0, 0.88)
    BATTLE_MODE_BOX = (0.015, 0.86, 0.085, 0.98)
    BATTLE_SKILL_BOX = (0.50, 0.945, 0.995, 1.0)
    BATTLE_SKILL_RE = re.compile(r'^(?:妖术|普攻)')
    BATTLE_EXIT_PROMPT_BOX = (0.29, 0.33, 0.73, 0.54)
    BATTLE_EXIT_PROMPT_RE = re.compile(r'(?:退出|离开|结束)(?:当前|本[次场]|此次)?(?:战斗|挑战)')
    BATTLE_POLL_INTERVAL = 0.22
    AUTO_SWITCH_RETRY_DELAY = 0.7
    MANUAL_SWITCH_CONFIRM_FRAMES = 3
    READY_DRUM_CONFIRM_MAX_FRAMES = 5
    READY_DRUM_CONFIRM_SECONDS = 1.2
    _auto_check_pending = False
    _confirmed_lineup = None

    def invalidate_lineup_lock(self):
        self._confirmed_lineup = None

    def _humanize_reset(self):
        super()._humanize_reset()
        self._entry_control = None
        self._auto_check_pending = True
        self.invalidate_lineup_lock()

    def ready_drum_button(self, rect=None):
        """只返回当前帧中可点击的亮色「准备」鼓。锁阵过场的暗鼓也能读出同样的字。"""
        button, _ = self._read_ready_drum(rect)
        return button

    def _read_ready_drum(self, rect=None, *, previous_button=None):
        """返回当前帧的鼓按钮，或标记鼓面仍亮但 OCR 与模板均漏检的帧。"""
        frame = self.frame
        if frame is None:
            return None, False
        box = self.box_of_screen(*(rect or self.PREP_READY_BOX))
        area = frame[box.y:box.y + box.height, box.x:box.x + box.width]
        # 暗色过场中连一个浅金色像素都没有时，文字和模板均无需识别。
        if not self._light_drum_pixels(area).any():
            return None, False
        hits = self.ocr(box=box, frame=frame)
        button = next((hit for hit in hits if hit.name.strip() == '准备'), None)
        if button is None:
            if any('准备' in hit.name for hit in hits):  # 已准备、自动准备
                return None, False
            button = self.find_one('Ready_Drum', threshold=0.85, box=box, frame=frame) or self.find_one(
                'Ready_Ocr', threshold=0.7, box=box, frame=frame)
        face_box = button or previous_button
        if face_box is None:
            return None, False
        face = frame[face_box.y:face_box.y + face_box.height, face_box.x:face_box.x + face_box.width]
        # 暗鼓也能读出「准备」。预设面板只盖住左屏，右侧亮鼓在「出战」关闭前也不能点。
        if (not face.size or self._light_drum_pixels(face).mean() < 0.55
                or self.ocr(match='出战', box=self.box_of_screen(*self.PREP_PANEL_GO_BOX), frame=frame)
                or self.frame is not frame):
            return None, False
        return button, button is None

    @staticmethod
    def _light_drum_pixels(area):
        blue, green, red = (area[:, :, i] for i in range(3))
        return (red >= 180) & (green >= 140) & (red >= green) & (green > blue)

    def new_ready_drum_check(self, rect=None, *, quick=False):
        """每个等待窗口独立确认，普通漏检不投票且会计入五帧、1.2 秒窗口。
        quick=True：准备页「预设」面板刚出战收起的等待，单帧亮鼓即可点击——
        面板期间右侧亮鼓持续可见、页面早已落定，连续确认只防护换队后重载的暗鼓过场。"""
        check = _ReadyDrumCheck(self, rect)
        check.quick = quick
        return check

    def wait_battle_start(self, observe=None, *, timeout=8, rect=None, on_unknown=None,
                          return_on_ready=False, quick_drum=False):
        """返回（观察到的状态，是否点过鼓）。组队需要设置自动准备时可在点鼓后返回 ready。
        quick_drum=True：预设面板出战收起后的单帧亮鼓口径（见 new_ready_drum_check）。"""
        observe = observe or self.battle_entry_state
        check_drum = self.new_ready_drum_check(rect, quick=quick_drum)
        stuck = object()
        clicks = 0
        poll_delay = self.BATTLE_POLL_INTERVAL

        def check():
            nonlocal clicks, poll_delay
            poll_delay = self.BATTLE_POLL_INTERVAL
            if state := observe():
                return state
            frame = self.frame
            if button := check_drum():
                if clicks == 3:
                    return stuck
                if not self._click_on_frame(frame, self.click_box, button, after_sleep=0.5 if return_on_ready else 0):
                    return None
                self.invalidate_lineup_lock()
                clicks += 1
                if return_on_ready:
                    return 'ready'
                poll_delay = 0.5
                return None
            if on_unknown and check_drum.button is None:
                return on_unknown(bool(clicks))

        state = self.wait_until(check, time_out=timeout, settle_time=0,
                                post_action=lambda: self.sleep(poll_delay))
        if state is stuck:
            self.log_warning("连续三次点击后准备鼓仍亮")
            state = None
        return state, bool(clicks)

    def prepare_battle(self, *, first_battle, observe=None):
        """点击挑战后等待准备或开战，只在战斗中设置自动和绿标。"""
        state, _ = self.wait_battle_start(observe)
        if state == 'battle':
            self.apply_battle_controls(first_battle=first_battle)
        return state

    def apply_battle_controls(self, *, first_battle):
        """首场确认自动，首场已结算或未读清时留到下一场确认。"""
        if first_battle or self._auto_check_pending:
            return self.change_auto()
        return self.click_green()

    def _read_battle_controls(self, frame):
        """左下模式按钮优先，只有读不到时才查右下式神技能栏。"""
        if frame is None:
            return []
        hits = self.ocr(match=re.compile(r'^(?:自动|手动)$'), box=self.box_of_screen(*self.BATTLE_MODE_BOX), frame=frame)
        if hits:
            if any(hit.name != hits[0].name for hit in hits[1:]):
                return []
            hits = hits[:1]
        else:
            hits = self.ocr(match=self.BATTLE_SKILL_RE, box=self.box_of_screen(*self.BATTLE_SKILL_BOX), frame=frame)
        if hits and not self._exit_prompt_covers_battle(frame) and self.frame is frame:
            return hits
        return []

    def _exit_prompt_covers_battle(self, frame):
        """退出弹窗下仍可读到底栏。确定按钮右侧呈金色时才核对弹窗正文。"""
        if not isinstance(frame, np.ndarray):
            return False
        h, w = frame.shape[:2]
        gold = frame[int(0.615 * h):int(0.622 * h), int(0.605 * w):int(0.615 * w), :3]
        if not gold.size:
            return False
        mask = cv2.inRange(gold, (78, 160, 217), (110, 192, 249))
        if cv2.countNonZero(mask) < 0.7 * mask.size:
            return False
        return bool(self.ocr(match=self.BATTLE_EXIT_PROMPT_RE,
                             box=self.box_of_screen(*self.BATTLE_EXIT_PROMPT_BOX), frame=frame))

    def battle_controls_visible(self):
        frame = self.frame
        controls = self._read_battle_controls(frame)
        if controls and isinstance(frame, np.ndarray) and self.frame is frame:
            self._entry_control = ref(frame), time.monotonic(), controls
        return bool(controls)

    def battle_entry_state(self):
        if self.battle_result_visible():
            return 'settled'
        if self.battle_controls_visible():
            return 'battle'
        return None

    def _take_entry_control(self):
        # 仅消费刚确认开战的同一帧。等待、输入或换帧后重新读取。
        seen = getattr(self, '_entry_control', None)
        self._entry_control = None
        if seen and time.monotonic() - seen[1] <= self.BATTLE_POLL_INTERVAL:
            frame = seen[0]()
            if frame is not None and frame is self.frame:
                return seen[2]
        return None

    def _wait_auto_control(self, *, switch_manual, timeout):
        attempts = 0
        retry_after = 0.0
        manual_streak = 0
        previous_frame = None

        def check(controls=None, *, entry_frame=False):
            nonlocal previous_frame, attempts, retry_after, manual_streak
            frame = self.frame
            if frame is None:
                manual_streak = 0
                return None
            if frame is previous_frame:
                return None
            previous_frame = frame
            if controls is None:
                if self.battle_result_visible():
                    return 'settled'
                controls = self._read_battle_controls(frame)
            if not controls or self.frame is not frame:
                manual_streak = 0
                return None

            def confirm_auto():
                nonlocal manual_streak
                manual_streak = 0
                if target := self.GreenNum:
                    if not self._click_on_frame(frame, self.click_rect_random, self.green_rects[target], after_sleep=1):
                        return None
                return 'auto'

            button = controls[0]
            if button.name == '手动':
                # 三信号并发：模式「自动」单帧、右下「妖术/普攻」队列标签任意一枚单帧，
                # 皆可立即确认自动（321/322 实帧：队列标签仅自动战斗渲染，手动帧没有，
                # 且不会跳变）；模式读「手动」须连续 MANUAL_SWITCH_CONFIRM_FRAMES 张新帧
                # 才点击切换（开战瞬间该文字可能出现一闪即转「自动」的瞬时镜像）。
                if self.ocr(match=self.BATTLE_SKILL_RE, box=self.box_of_screen(*self.BATTLE_SKILL_BOX), frame=frame):
                    return confirm_auto()
                if entry_frame or not switch_manual or attempts >= 2 or time.monotonic() < retry_after:
                    return None
                manual_streak += 1
                if manual_streak < self.MANUAL_SWITCH_CONFIRM_FRAMES:
                    return None
                manual_streak = 0
                if not self._click_on_frame(frame, self.click, button, after_sleep=0):
                    return None
                attempts += 1
                retry_after = time.monotonic() + self.AUTO_SWITCH_RETRY_DELAY
                self.log_info("已点击手动，等待自动战斗生效" if attempts == 1 else "仍为手动，已补点一次")
                return None

            manual_streak = 0
            # 模式按钮读「自动」单帧确认；读不到模式时右下任意一枚队列标签同样单帧确认
            return confirm_auto()

        if (cached := self._take_entry_control()) and (state := check(cached, entry_frame=True)):
            return state
        state = self.wait_until(check, time_out=timeout, settle_time=0,
                                post_action=lambda: self.sleep(self.BATTLE_POLL_INTERVAL))
        if not state and attempts:
            self.log_warning("切换后未能确认自动战斗")
        return state

    def change_auto(self):
        """确认自动或已结算。手动切换后重新确认，绿标只点一次。"""
        state = self._wait_auto_control(switch_manual=True, timeout=5)
        self._auto_check_pending = state != 'auto'
        return bool(state)

    def click_green(self):
        """仅在自动战斗界面点击配置的绿标，战斗结束时直接返回。"""
        return bool(self.GreenNum and self._wait_auto_control(switch_manual=False, timeout=8) == 'auto')

    def _exit_confirmation(self, confirm_box=None, *, button_match=re.compile(r'^(确定|确认)$')):
        """同一张画面必须同时显示退战正文和确认按钮。"""
        frame = self.frame
        if frame is None or not self.ocr(match=self.BATTLE_EXIT_PROMPT_RE,
                                         box=self.box_of_screen(*self.BATTLE_EXIT_PROMPT_BOX), frame=frame):
            return None
        buttons = self.ocr(match=button_match, box=self.box_of_screen(*(confirm_box or self.POPUP_OK_BOX)), frame=frame)
        return buttons[0] if buttons and self.frame is frame else None

    def _exit_via_topleft_confirm(self, confirm_box=None):
        self.click_rect_random(self.BATTLE_EXIT_RECT, after_sleep=1)
        button = self.wait_until(lambda: self._exit_confirmation(confirm_box), time_out=3, settle_time=0,
                                 post_action=lambda: self.sleep(self.BATTLE_POLL_INTERVAL))
        if not button:
            return False

        def click_confirm():
            # 补点时重新定位确认钮（click_entry_confirm 约定）
            hit = self._exit_confirmation(confirm_box)
            if hit:
                self.click_box(hit, after_sleep=1)

        # 通用补点框架：以「确认弹窗消失」为消失类信号，未生效自动补点
        return self.click_entry_confirm(
            click_confirm,
            entered=lambda: self._exit_confirmation(confirm_box) is None,
            window=2, attempts=2, poll_range=(0.4, 0.5), signal='disappear')
