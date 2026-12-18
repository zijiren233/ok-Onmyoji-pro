"""后台消息滑动：通过窗口消息拖动游戏画面（不占鼠标、不抢焦点），二次贝塞尔缓动轨迹拟人；
异常时自动回退 pynput 真实鼠标拖动，再失败回退框架实现。"""
import math
import random
import time


def _ease_in_out_quad(t):
    """慢-快-慢（人手拖动最常见的速度曲线；峰值速度为平均的 2 倍）"""
    return 2 * t ** 2 if t < 0.5 else 1 - (-2 * t + 2) ** 2 / 2


def _ease_out_quad(t):
    """先快后慢（抬手前已经减速）"""
    return 1 - (1 - t) ** 2


class SwipeBackendMixin:
    """后台消息滑动能力：相对坐标滑动入口、窗口消息拖动（异常回退真实鼠标）。

    依赖（混入方须同时提供）：HomeNavMixin 的 _coop_gate（滑动前协战弹窗门禁），
    框架原语 executor/frame/sleep/log_info/log_warning。
    """

    # 滑动缓动曲线与权重：保留收尾减速曲线，避免抬手惯性滑过头
    _EASES = (_ease_in_out_quad, _ease_out_quad)
    _EASE_WEIGHTS = (0.7, 0.3)

    _MK_LBUTTON = 0x0001            # win32con.MK_LBUTTON
    _WM_CAPTURECHANGED = 0x0215     # win32con.WM_CAPTURECHANGED

    def _swipe(self, x: float, y: float, to_x: float, to_y: float, duration: float):
        h, w = self.frame.shape[:2]

        def clamp(v):
            return min(max(v, 0.0), 0.999)

        # 起终点加入随机偏差并钳位到 [0, 1)，避免边界坐标算出负像素或越界
        jx, jy = 0.015, 0.02
        x = clamp(x + random.uniform(-jx, jx))
        y = clamp(y + random.uniform(-jy, jy))
        to_x = clamp(to_x + random.uniform(-jx, jx))
        to_y = clamp(to_y + random.uniform(-jy, jy))
        self.swipe(
            int(x * w), int(y * h),  # 起点像素
            int(to_x * w), int(to_y * h),  # 终点像素
            duration=duration + random.uniform(-0.04, 0.08),
        )

        self.log_info('滑动完成')

    def swipe(self, from_x, from_y, to_x, to_y, duration=0.5, after_sleep=0.1, settle_time=0):
        """窗口消息后端使用缓动拖动，ADB 等其他后端使用各自的滑动方法。"""
        self._coop_gate()
        if not callable(getattr(self.executor.interaction, 'post', None)):
            return super().swipe(from_x, from_y, to_x, to_y, duration=duration,
                                 after_sleep=after_sleep, settle_time=settle_time)
        self.executor.reset_scene()
        try:
            self._swipe_via_messages(from_x, from_y, to_x, to_y, duration, settle_time)
        except Exception as e:
            self.log_warning(f"后台消息滑动失败，回退真实鼠标: {e}")
            self._swipe_real_mouse(from_x, from_y, to_x, to_y, duration=duration, after_sleep=0,
                                   settle_time=settle_time)
        if after_sleep > 0:
            self.sleep(after_sleep)

    def _swipe_via_messages(self, from_x, from_y, to_x, to_y, duration, settle_time):
        """通过窗口消息后台滑动：悬停起按 → 按贝塞尔缓动轨迹密集投递（约 12ms/点）→ 末尾减速落位并补发 WM_CAPTURECHANGED。"""
        interaction = self.executor.interaction
        # 预检交互后端是否支持后台消息，避免按下后抛错导致左键卡住
        if not (hasattr(interaction, 'post') and hasattr(interaction, 'mouse_down')):
            raise RuntimeError(f"当前交互后端 {type(interaction).__name__} 不支持后台消息滑动")
        # 此处必须使用客户区相对像素：post_message 内部会自行执行 ClientToScreen 换算，
        # 不可传入屏幕绝对坐标（真实鼠标路径 _swipe_real_mouse 使用屏幕坐标，二者不同）
        ax1, ay1 = int(from_x), int(from_y)
        ax2, ay2 = int(to_x), int(to_y)
        length = math.hypot(ax2 - ax1, ay2 - ay1)
        ease = random.choices(self._EASES, weights=self._EASE_WEIGHTS, k=1)[0]
        bow = length * random.uniform(0.02, 0.08) * random.choice((-1, 1))
        nx, ny = (-(ay2 - ay1) / length, (ax2 - ax1) / length) if length > 1 else (0.0, 0.0)
        cx, cy = (ax1 + ax2) / 2 + nx * bow, (ay1 + ay2) / 2 + ny * bow
        steps = max(12, int(duration / 0.012))
        pts = []
        for i in range(1, steps + 1):
            u = ease(i / steps)
            pts.append(((1 - u) ** 2 * ax1 + 2 * (1 - u) * u * cx + u * u * ax2,
                        (1 - u) ** 2 * ay1 + 2 * (1 - u) * u * cy + u * u * ay2))
        pts[-1] = (ax2, ay2)
        interaction.move(ax1, ay1)
        time.sleep(random.uniform(0.05, 0.09))
        interaction.mouse_down(ax1, ay1)
        try:
            time.sleep(random.uniform(0.04, 0.08))
            total = len(pts)
            for i, (px, py) in enumerate(pts):
                interaction.move(int(px), int(py), down_btn=self._MK_LBUTTON)
                time.sleep(0.06 if i >= total - 3 else random.uniform(0.010, 0.014))
            time.sleep(random.uniform(0.04, 0.07))
        finally:
            interaction.mouse_up()  # 中途抛错也必须抬起左键
        interaction.post(self._WM_CAPTURECHANGED, 0, 0)
        if settle_time > 0:
            time.sleep(settle_time)

    def _swipe_real_mouse(self, from_x, from_y, to_x, to_y, duration=0.5, after_sleep=0.1, settle_time=0):
        """异常兜底：pynput 真实鼠标按约 60fps 贝塞尔缓动插值滑动，失败时再回退框架实现。"""
        self._coop_gate()
        self.executor.reset_scene()
        try:
            from pynput import mouse
            interaction = self.executor.interaction
            capture = interaction.capture
            ax1, ay1 = capture.get_abs_cords(from_x, from_y)
            ax2, ay2 = capture.get_abs_cords(to_x, to_y)
            controller = mouse.Controller()
            controller.position = (ax1, ay1)
            time.sleep(0.08)
            controller.press(mouse.Button.left)
            try:
                time.sleep(random.uniform(0.03, 0.06))
                steps = max(8, int(duration / 0.016))
                # 二次贝塞尔弧线 + 收尾减速缓动，控制点垂直偏移拖动长度的 2%~8%
                ease = random.choices(self._EASES, weights=self._EASE_WEIGHTS, k=1)[0]
                length = math.hypot(ax2 - ax1, ay2 - ay1)
                bow = length * random.uniform(0.02, 0.08) * random.choice((-1, 1))
                nx, ny = (-(ay2 - ay1) / length, (ax2 - ax1) / length) if length > 1 else (0.0, 0.0)
                cx, cy = (ax1 + ax2) / 2 + nx * bow, (ay1 + ay2) / 2 + ny * bow
                for i in range(1, steps + 1):
                    u = ease(i / steps)
                    px = (1 - u) ** 2 * ax1 + 2 * (1 - u) * u * cx + u * u * ax2
                    py = (1 - u) ** 2 * ay1 + 2 * (1 - u) * u * cy + u * u * ay2
                    controller.position = (int(px), int(py))
                    time.sleep(0.016 * random.uniform(0.75, 1.3))  # 步间隔抖动
                time.sleep(random.uniform(0.03, 0.06))
            finally:
                controller.release(mouse.Button.left)
            if settle_time > 0:
                time.sleep(settle_time)
        except Exception as e:
            self.log_warning(f"自定义滑动失败，回退框架实现: {e}")
            super().swipe(from_x, from_y, to_x, to_y, duration=duration, after_sleep=0, settle_time=settle_time)
        if after_sleep > 0:
            self.sleep(after_sleep)
