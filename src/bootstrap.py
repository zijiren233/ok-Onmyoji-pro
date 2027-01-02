"""应用启动装配：框架补丁、UI 补丁与多开支持。

ok-script 是外部框架，本应用对它的少量定制都以运行时补丁形式在这里集中安装。
main.py（正常启动）与 main_debug.py（调试模式）共用这份装配逻辑。

补丁分两层，安装顺序固定：
- 框架层：日志过滤、窗口闪烁容差、adb 截屏/输入的多显示器适配（告警前缀 +
  游戏屏定位）、MuMu Ipc 快速捕获（游戏屏 + BGR 色彩）、输入拟人化（二维落点
  抖动、按压时长、滑动节拍）、后台模式守卫（require_bg 校验 + 最小化指引）、
  多开日志分目录、多窗口设备枚举；
- UI 层：src/ui 下各 *_patch 模块（数字框行编辑区 → 配置档案 → 收藏 → 流程图 →
  日志 → 诊断页复制路径 → 截图保留），顺序敏感：flow_patch 会在「流程」页签短路
  profile_patch 的页签钩子，调整顺序前先阅读 src/ui/flow_patch.py 与
  src/ui/profile_patch.py 中的说明。

装配之前先过单实例守卫（guard_single_instance）：同一个多开实例只允许一个进程。
"""
import ctypes
import logging
import os
import subprocess
import sys
import time

import ok
from ok import get_path_relative_to_exe
from src.config import config

logger = logging.getLogger("ok")

# 单实例守卫弹框的看门狗秒数：非交互会话（计划任务/断开的 RDP）里 MessageBoxW 没人能点，
# 进程会挂着不放——超时强制退出，把场景交还给「下次启动重试」
STARTUP_MESSAGE_TIMEOUT = 180
# 单实例守卫等上一进程退出的秒数：更新后的「重启生效」是先起新进程再退旧进程，
# 新进程启动时旧的还在收尾，得给它放锁的时间
INSTANCE_LOCK_WAIT = 30


def install_log_filter():
    """过滤框架日志中两条已知的无害刷屏消息。"""

    class LogNoiseFilter(logging.Filter):
        def filter(self, record):
            msg = record.getMessage()
            return ("player id check failed" not in msg
                    and "get_exe_by_hwnd" not in msg)

    logger.addFilter(LogNoiseFilter())


def install_window_flicker_fix():
    """窗口消失/尺寸变化时先等 0.3 秒确认稳定，避免游戏窗口瞬间重绘被误判为关闭。"""
    import ok.device.capture_methods.hwnd_window as hwnd_mod
    original_do_update = hwnd_mod.HwndWindow.do_update_window_size

    def stable_do_update(self):
        was_visible = self.visible
        old_size = (self.width, self.height)
        original_do_update(self)
        if was_visible and (not self.visible or
                            (self.width, self.height) != old_size):
            time.sleep(0.3)
            original_do_update(self)
            if self.visible and self.device_manager and self.device_manager.executor:
                try:
                    self.device_manager.executor.resume()
                except Exception as e:
                    logger.debug(f"窗口尺寸稳定化：executor resume 失败（忽略）: {e}")

    hwnd_mod.HwndWindow.do_update_window_size = stable_do_update


# serial -> {'logical': 逻辑屏 ID（input -d 用）, 'sf': 物理屏 ID（screencap -d 用）}
# 只有成功定位才缓存
_game_display_cache = {}


def _resolve_game_display(manager, device):
    """按配置的游戏包定位游戏所在屏（结果按设备序列号缓存）。

    从 dumpsys activity 找到游戏包所在逻辑屏，经 dumpsys display 的 viewports
    映射成 screencap -d 的物理屏 ID。返回 {'logical': 逻辑屏, 'sf': 物理屏}；
    单屏设备、未配置游戏包或查不到游戏包（游戏没启动）时返回 None，不缓存。
    """
    if device is None:
        return None
    key = device.serial
    if key in _game_display_cache:
        return _game_display_cache[key]
    packages = getattr(manager, 'packages', None) or []
    if not packages:
        return None
    import re

    from ok.device import DeviceManager as dm_mod
    try:
        acts = manager.shell_device(device, "dumpsys activity activities",
                                    encoding='utf-8', timeout=30)
        disps = manager.shell_device(device, "dumpsys display", encoding='utf-8', timeout=30)
    except Exception as e:
        dm_mod.logger.debug(f'游戏屏定位 dumpsys 失败，稍后重试: {e}')
        return None
    game_logical = None
    sections = re.split(r'Display #(\d+)', acts)
    for i in range(1, len(sections) - 1, 2):
        if any(p in sections[i + 1] for p in packages):
            game_logical = int(sections[i])
            break
    if game_logical is None:
        return None
    m = re.search(rf"displayId={game_logical}, uniqueId='local:(\d+)'", disps)
    if not m:
        return None
    info = {'logical': game_logical, 'sf': int(m.group(1))}
    _game_display_cache[key] = info
    dm_mod.logger.info(f"adb 定位游戏所在虚拟屏: 逻辑屏 {info['logical']}"
                       f"（screencap 物理屏 {info['sf']}）")
    return info


def install_adb_screencap_fix():
    """适配多显示器镜像（MuMu 安卓 15 等）的截屏，分辨率探测与运行期
    「ADB command line」捕获共用本实现：

    1. 设备端 screencap 在 PNG 数据前打印「Multiple displays」告警行，框架整段
       按 PNG 解码必然失败（adb 捕获恒为 0x0、任务卡在启动校验）——解码前把
       PNG 魔数之前的字节全部丢弃；
    2. 默认抓的是第一块屏（MuMu 主页），游戏跑在另一块虚拟屏——按游戏所在屏
       的物理屏 ID 用 screencap -d 指定抓取（定位见 _resolve_game_display），
       解码失败时丢弃缓存下帧重定位；单屏设备保持框架原行为（抓默认屏）。"""
    import cv2
    import numpy as np
    from ok.device import DeviceManager as dm_mod

    png_magic = b'\x89PNG\r\n\x1a\n'

    def do_screencap(self, device):
        if device is None:
            return None
        try:
            cmd = "screencap -p"
            info = _resolve_game_display(self, device)
            if info:
                cmd = f"screencap -d {info['sf']} -p"
            png_bytes = self.shell_device(device, cmd, encoding=None, timeout=10)
            if png_bytes is not None and len(png_bytes) > 0:
                head = png_bytes.find(png_magic)
                if head > 0:  # PNG 魔数前是设备端告警文本，丢弃
                    png_bytes = png_bytes[head:]
                image = cv2.imdecode(np.frombuffer(png_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
                if image is not None:
                    return image
                _game_display_cache.pop(device.serial, None)  # 解码失败：下帧重新定位屏幕
                dm_mod.logger.error("Screencap image decode error, probably disconnected")
        except Exception as e:
            dm_mod.logger.error('screencap', e)

    dm_mod.DeviceManager.do_screencap = do_screencap


def install_adb_input_fix():
    """适配多显示器镜像（MuMu 安卓 15 等）的输入路由：游戏跑在另一块虚拟屏上时，
    adb 的 input tap/swipe/keyevent/text 不带屏幕参数默认落在第一块屏（模拟器
    主页），点击看似执行了实际全落空。按 _resolve_game_display 定位的逻辑屏给
    各类 input 命令加 -d 参数；uiautomator2 的低层触摸注入不支持指定屏幕，
    定位到游戏屏时 swipe 改走 shell input 路径；nemu 触摸注入按请求时长摊分
    触点延迟（框架原本固定 10ms/点，慢滑请求实际快滑，列表惯性飞滚）。
    未定位到游戏屏（单屏设备）时保持框架原行为。"""
    from ok.device.interaction_methods.adb import (
        ADBInteraction,
        ADB_KEY_MAP,
        BaseInteraction,
        NemuIpcCaptureMethod,
    )
    from ok.device.interaction_methods.swipe import insert_swipe
    import random as _random

    def with_display(info, base):
        """拼 input 子命令；定位到游戏屏时带 -d 指定屏幕。"""
        return f"input -d {info['logical']} {base}" if info else f"input {base}"

    def input_cmd(self, base):
        return with_display(_resolve_game_display(self.device_manager,
                                                  self.device_manager.device), base)

    def send_key(self, key, down_time=0.02):
        key = ADB_KEY_MAP.get(str(key).lower(), key)
        self.device_manager.device.shell(input_cmd(self, f"keyevent {key}"))

    def input_text(self, text):
        self.device_manager.shell(input_cmd(self, f"text {text}"))

    def click(self, x=-1, y=-1, move_back=False, name=None, down_time=0.01, move=True, key=None):
        BaseInteraction.click(self, x, y, name=name)
        x, y = round(x), round(y)
        if isinstance(self.capture, NemuIpcCaptureMethod):
            # 共享内存注入有按压时长概念：按压用调用方显式值（长按语义），否则
            # 真人口径 60~160ms
            self.capture.nemu_impl.down(x, y)
            time.sleep(down_time if down_time > 0.04 else _random.uniform(0.06, 0.16))
            self.capture.nemu_impl.up()
            time.sleep(_random.uniform(0.04, 0.10))
            return
        # input tap 没有时长参数（按下即抬起，零按压时长是强指纹）：
        # 用同行程 swipe 带出按压时长（调用方显式值优先，否则真人口径 60~160ms），
        # 并带 0~2px 落指漂移
        press_ms = int(down_time * 1000) if down_time > 0.04 else _random.randint(60, 160)
        jx = _random.randint(0, 2) * (1 if _random.random() < 0.5 else -1)
        jy = _random.randint(0, 2) * (1 if _random.random() < 0.5 else -1)
        self.device_manager.shell(input_cmd(
            self, f"swipe {x} {y} {x + jx} {y + jy} {press_ms}"))

    def swipe(self, from_x, from_y, to_x, to_y, duration, settle_time=0):
        if isinstance(self.capture, NemuIpcCaptureMethod):
            # 框架传来的 duration 是毫秒。nemu 触摸注入原本每点固定 10ms（约
            # 1500px/s），请求 0.8~1.0 秒的慢滑实际 0.3 秒就松手，列表会惯性
            # 飞滚——按请求时长把时间摊到每个触点（4~30ms 基准），每点再乘
            # 0.7~1.4 的随机抖动打破节拍；松手前后的收尾也随机化
            points = insert_swipe(p0=(from_x, from_y), p3=(to_x, to_y))
            per_point = duration / 1000.0 / max(len(points), 1)
            per_point = min(max(per_point, 0.004), 0.030)
            for point in points:
                self.capture.nemu_impl.down(*point)
                time.sleep(per_point * _random.uniform(0.7, 1.4))
            self.capture.nemu_impl.up()
            if settle_time and settle_time > 0:
                time.sleep(settle_time)
            time.sleep(_random.uniform(0.05, 0.18))
            return
        info = _resolve_game_display(self.device_manager, self.device_manager.device)
        if info is None and self.use_u2:
            self.swipe_u2(from_x, from_y, to_x, to_y, duration, settle_time)
            return
        duration = int(duration * _random.uniform(0.85, 1.2))  # 时长 ±15% 打破整数节拍
        self.device_manager.device.shell(with_display(
            info, f"swipe {round(from_x)} {round(from_y)} {round(to_x)} {round(to_y)} {duration}"))

    ADBInteraction.send_key = send_key
    ADBInteraction.input_text = input_text
    ADBInteraction.click = click
    ADBInteraction.swipe = swipe


def install_humanize_input_fix():
    """输入层拟人化补丁，覆盖三类恒定指纹：

    1. 框架 Box.relative_with_variance 的「抖动」把同一个 uniform(0, 0.1) 同时加
       到 x 和 y——偏移不足 1 像素（取整后几乎恒为 0）且 x/y 完全相关，等于所有
       click_box 都点在目标框的同一像素。改为以框尺寸定标的独立二维高斯抖动
       （σ = 短边 × 0.12，钳位盒内），每次落点自然散布；
    2. nemu 共享内存包装层的 click_nemu_ipc 固定 10~20ms 按压 + 50ms 定长回位
       （真人点击按压约 60~160ms）——按压与收尾都随机化；
    3. PostMessage（桌面版窗口消息）点击/按键的 down_time 固定 0.01~0.02s——
       按压改为 50~130ms，移动到按下之间加入 20~60ms 反应停顿。"""
    import random

    from ok.device.interaction_methods.base import BaseInteraction
    from ok.device.interaction_methods.post_message import PostMessageInteraction
    from ok.feature.Box import Box

    def relative_with_variance(self, relative_x=0.5, relative_y=0.5):
        """以 (relative_x, relative_y) 为中心的独立二维高斯抖动：σ 按框短边定标，
        钳位到盒内（各留 1px 边距），x/y 互不相关。"""
        center_x = self.x + self.width * relative_x
        center_y = self.y + self.height * relative_y
        sigma = max(1.0, min(self.width, self.height) * 0.12)
        jx = min(max(random.gauss(0, sigma), -self.width / 2 + 1), self.width / 2 - 1)
        jy = min(max(random.gauss(0, sigma), -self.height / 2 + 1), self.height / 2 - 1)
        return int(round(center_x + jx)), int(round(center_y + jy))

    Box.relative_with_variance = relative_with_variance

    def click_nemu_ipc(self, x, y):
        """真人点击节奏：按压 60~160ms，抬起后 40~100ms 回位。"""
        self.nemu_ipc.down(x, y)
        time.sleep(random.uniform(0.06, 0.16))
        self.nemu_ipc.up()
        time.sleep(random.uniform(0.04, 0.10))

    from ok.capture.adb.nemu_ipc import NemuIpc
    NemuIpc.click_nemu_ipc = click_nemu_ipc

    def _human_press():
        return random.uniform(0.05, 0.13)

    def pm_click(self, x=-1, y=-1, move_back=False, name=None, down_time=0.01, move=True, key="left"):
        import win32con
        BaseInteraction.click(self, x, y, name=name)
        press = down_time if down_time > 0.04 else _human_press()
        if move:
            long_position = self.move(x, y)
            time.sleep(random.uniform(0.02, 0.06))  # 移动到按下之间的反应停顿
        else:
            long_position = self.update_mouse_pos(x, y, activate=True)
        if key == "left":
            btn_down, btn_mk, btn_up = (win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON,
                                        win32con.WM_LBUTTONUP)
        elif key == "middle":
            btn_down, btn_mk, btn_up = (win32con.WM_MBUTTONDOWN, win32con.MK_MBUTTON,
                                        win32con.WM_MBUTTONUP)
        else:
            btn_down, btn_mk, btn_up = (win32con.WM_RBUTTONDOWN, win32con.MK_RBUTTON,
                                        win32con.WM_RBUTTONUP)
        self.post(btn_down, btn_mk, long_position)
        time.sleep(press)
        self.post(btn_up, 0, long_position)

    PostMessageInteraction.click = pm_click

    def pm_send_key(self, key, down_time=0.01):
        BaseInteraction.send_key(self, key, down_time)
        self.send_key_down(key)
        time.sleep(_human_press())
        self.send_key_up(key)

    PostMessageInteraction.send_key = pm_send_key

    # pynput（真实鼠标/键盘，消息滑动的异常兜底）：按键按压与滑动步间隔同口径
    from ok.device.interaction_methods.pynput import PynputInteraction

    def pynput_send_key(self, key, down_time=0.01):
        from ok.device.interaction_methods import pynput as pynput_mod
        if not self.clickable():
            pynput_mod.logger.error(f"can't click on {key}, because capture is not clickable")
            return
        controller, parsed_key = self._key_controller(key)
        controller.press(parsed_key)
        time.sleep(down_time if down_time > 0.04 else _human_press())
        controller.release(parsed_key)

    PynputInteraction.send_key = pynput_send_key

    def pynput_swipe(self, x1, y1, x2, y2, duration, settle_time=0):
        from pynput import mouse
        x1, y1 = self.capture.get_abs_cords(x1, y1)
        x2, y2 = self.capture.get_abs_cords(x2, y2)

        controller = mouse.Controller()
        controller.position = (x1, y1)
        time.sleep(random.uniform(0.06, 0.15))

        controller.press(mouse.Button.left)

        dx = x2 - x1
        dy = y2 - y1

        steps = int(duration / 100)
        if steps <= 0:
            steps = 1

        step_dx = dx / steps
        step_dy = dy / steps

        for i in range(steps):
            controller.position = (x1 + int(i * step_dx), y1 + int(i * step_dy))
            time.sleep(0.01 * random.uniform(0.7, 1.4))
        controller.position = (x2, y2)

        controller.release(mouse.Button.left)

    PynputInteraction.swipe = pynput_swipe


def _mumu_ipc_dll_paths(emulator):
    """MuMu 实例的 external_renderer_ipc.dll 候选路径（与框架 NemuIpc 一致）。"""
    import os
    import re
    folder = os.path.dirname(os.path.dirname(emulator.path))
    m = re.search(r'-(\d+(?:\.\d+)+)-\d+$', getattr(emulator, 'name', '') or '')
    runtime = m.group(1) if m else '12.0'
    return [os.path.join(folder, 'shell', 'sdk', 'external_renderer_ipc.dll'),
            os.path.join(folder, 'nx_device', runtime, 'shell', 'sdk',
                         'external_renderer_ipc.dll')]


def _mumu_new_renderer_layout(emulator):
    """dll 在 nx_device/<版本>/ 布局下（MuMu 新渲染架构，多屏+后台保活下
    共享内存帧仍实时更新，实测捕获正常；旧 12.0 布局保活会黑帧）。"""
    import os
    import re
    folder = os.path.dirname(os.path.dirname(emulator.path))
    m = re.search(r'-(\d+(?:\.\d+)+)-\d+$', getattr(emulator, 'name', '') or '')
    runtime = m.group(1) if m else '12.0'
    return os.path.exists(os.path.join(folder, 'nx_device', runtime, 'shell', 'sdk',
                                       'external_renderer_ipc.dll'))


def _normalize_mumu_ipc_capture(dm):
    """MuMu adb 设备遗留的非 adb 截图配置归一为 Ipc（连接面板显示的口径）。

    设备配置里的 capture 落在 adb 设备上时框架只认 'ipc'，其余值（如旧版窗口
    捕获写的 BitBlt_RenderFull）都会按 adb 截屏跑，而连接面板却显示 Ipc——
    运行后端与显示不一致。仅当首选设备是 MuMu adb 设备且 ipc dll 存在时改写；
    'adb'/'windows'/'ipc' 三个合法值原样保留。
    """
    value = dm.config.get('capture')
    if value in ('adb', 'windows', 'ipc'):
        return
    from ok.device import DeviceManager as dm_mod
    preferred = dm.get_preferred_device() or {}
    if preferred.get('device') != 'adb':
        return
    emulator = preferred.get('emulator')
    if not emulator:
        return
    from ok.alas.emulator_windows import Emulator
    if emulator.type != Emulator.MuMuPlayer12 or 'MuMuPlayerGlobal' in emulator.path:
        return
    if not any(os.path.exists(p) for p in _mumu_ipc_dll_paths(emulator)):
        dm_mod.logger.warning(f'MuMu Ipc dll 不存在，保持 adb 截屏: {emulator.path}')
        return
    dm.config['capture'] = 'ipc'
    dm_mod.logger.info(f'MuMu adb 设备的截图方式归一为 Ipc（原值 {value}）')


def install_mumu_ipc_capture_fix():
    """MuMu 多显示器镜像下启用 Ipc 共享内存捕获（实测约 17ms/帧，adb 截屏约
    0.9s/帧，识别速度差距主要在此）：

    1. 框架的 Ipc 捕获把 display_id 写死为 0（MuMu 主页屏），游戏在另一块虚拟屏
       ——复用 adb 补丁的游戏屏定位，nemu 的屏号与 Android 逻辑屏号一致，把定位
       到的逻辑屏号设为捕获屏；每帧重查定位（缓存命中无开销），游戏启动后自动
       切屏，定位不到时回落 0 号屏；
    2. Nemu 帧的颜色口径：包装层虽标注 RGB，但 dll 给的是 RGBA 而它按 BGRA2RGB
       转换，通道恰好落成 BGR（与 adb 解码帧一致，实测 ch0 对 adb B 相关性 0.96）
       ——与应用的 BGR 颜色逻辑吻合，保持原样直传，不要"纠正"成 RGB；
    3. 旧 12.0 布局的「后台保活黑帧」拦截保留；新渲染架构（nx_device 布局，15.0
       等）下保活开启时共享内存帧仍实时更新（实测），跳过该拦截；
    4. 捕获异常（游戏屏消失/模拟器重启）时丢弃定位缓存并返回 None，下帧重定位，
       避免死循环报错。"""
    from ok.device import DeviceManager as dm_mod
    from ok.device.capture_methods.nemu_ipc import NemuIpcCaptureMethod

    def do_get_frame(self):
        if self.exit_event.is_set():
            return None
        self.init_nemu()
        if not self.nemu_impl:
            return None
        impl = self.nemu_impl.nemu_ipc
        info = _resolve_game_display(self.device_manager, self.device_manager.device)
        if info:
            if impl.display_id != info['logical']:
                impl.display_id = info['logical']
                dm_mod.logger.info(f'Ipc 捕获切换到游戏屏 {info["logical"]}')
        elif impl.display_id != 0:
            impl.display_id = 0
        try:
            frame = self.nemu_impl.screenshot(timeout=0.5)
        except Exception as e:
            _game_display_cache.pop(self.device_manager.device.serial, None)
            dm_mod.logger.error(f'Ipc 捕获失败，下帧重定位游戏屏: {e}')
            return None
        # 包装层输出已是 BGR（dll RGBA 经 BGRA2RGB 恰好落成 BGR），直传勿转换
        return frame

    def init_nemu(self):
        if not self.nemu_impl:
            if _mumu_new_renderer_layout(self.emulator):
                # 新渲染架构（nx_device 布局）：后台保活开启时共享内存帧仍实时更新，
                # 框架针对旧 12.0 布局的「保活黑帧」拦截不适用，跳过
                dm_mod.logger.info('MuMu 新渲染架构，跳过后台保活黑帧检查'
                                   '（旧 12.0 布局仍按框架口径拦截）')
            else:
                self.check_mumu_app_keep_alive_400()
            from ok.capture.adb.nemu_ipc import NemuIpc
            self.nemu_impl = NemuIpc(
                nemu_folder=self.base_folder(),
                instance_id=self.emulator.player_id,
                display_id=self._game_display_id(),
                runtime_version=self.runtime_version()
            )

    def _game_display_id(self):
        info = _resolve_game_display(self.device_manager, self.device_manager.device)
        return info['logical'] if info else 0

    NemuIpcCaptureMethod.do_get_frame = do_get_frame
    NemuIpcCaptureMethod.init_nemu = init_nemu
    NemuIpcCaptureMethod._game_display_id = _game_display_id

    orig_do_start = dm_mod.DeviceManager.do_start

    def do_start(self, notify=True):
        try:
            _normalize_mumu_ipc_capture(self)
        except Exception as e:
            dm_mod.logger.warning(f'MuMu 截图方式归一失败: {e}')
        return orig_do_start(self, notify=notify)

    dm_mod.DeviceManager.do_start = do_start


def install_ui_patches():
    """按固定顺序安装 src/ui 下的界面补丁，单个失败不影响启动。"""
    installers = [
        ("src.ui.spinbox_patch", "install_spinbox_patch", "数字框行编辑区"),
        ("src.ui.task_settings_patch", "install_task_settings_patch", "任务设置显隐"),
        ("src.ui.profile_patch", "install_profile_patch", "配置档案"),
        ("src.ui.favorite_patch", "install_favorite_patch", "任务收藏"),
        ("src.ui.search_patch", "install_search_patch", "任务搜索"),
        ("src.ui.flow_patch", "install_flow_patch", "任务流程图"),
        ("src.ui.log_patch", "install_log_patches", "日志显示"),
        ("src.ui.diagnosis_patch", "install_diagnosis_patch", "诊断页复制路径"),
        ("src.ui.screenshot_patch", "install_screenshot_retention_patch", "截图保留策略"),
    ]
    for module_name, func_name, label in installers:
        try:
            module = __import__(module_name, fromlist=[func_name])
            getattr(module, func_name)()
        except Exception as e:
            logger.warning(f"{label}补丁安装失败: {e}")


def install_per_instance_log():
    """多开时日志按实例分目录：logs/{instance_id}/ok-script.log。"""
    import os
    original_config_logger = ok.config_logger

    def config_logger_for_instance(cfg=None, name='ok-script'):
        instance_id = cfg.get('instance_id', 1) if cfg else 1
        # 日志文件名沿用调用方传入的 name，统一落到实例子目录 logs/{instance_id}/ 下
        return original_config_logger(cfg, os.path.join(str(instance_id), name))

    ok.config_logger = config_logger_for_instance


def install_multi_window_devices():
    """同一游戏进程开多个窗口时，把每个窗口都作为独立设备列出供用户选择。

    框架默认按 exe 只识别一个 PC 设备；这里按 hwnd 逐一枚举（pc_{hwnd}），
    用户选中后框架会把 hwnd 写入 config['selected_hwnd']，截图与点击据此锁定窗口。
    """
    from ok.device.DeviceManager import DeviceManager
    from ok.util.window import find_all_visible_windows, get_window_bounds
    import win32gui

    original_update_pc_device = DeviceManager.update_pc_device

    def update_pc_device_per_window(self):
        capture_config = getattr(self, 'windows_capture_config', None)
        exe_list = capture_config.get('exe') if capture_config else None
        if not exe_list:
            return original_update_pc_device(self)
        if isinstance(exe_list, str):
            exe_list = [exe_list]
        exe_list = [e.lower() for e in exe_list]
        hwnd_class = capture_config.get('hwnd_class')
        selected_hwnd = self.config.get('selected_hwnd')

        devices = {}
        selected_imei = None
        for hwnd, title, exe_name, full_path in find_all_visible_windows():
            try:
                if not exe_name or exe_name.lower() not in exe_list:
                    continue
                if hwnd_class and win32gui.GetClassName(hwnd) != hwnd_class:
                    continue
                x, y, _, _, width, height, _ = get_window_bounds(hwnd)
                if width <= 10 or height <= 10:
                    continue
                imei = f"pc_{hwnd}"
                devices[imei] = {
                    "address": "", "imei": imei, "device": "windows",
                    "model": "", "nick": f"{title} #{hwnd}", "width": width,
                    "height": height, "hwnd": f"{title} #{hwnd}", "capture": "windows",
                    "connected": True, "full_path": full_path,
                    "real_hwnd": hwnd, "exe": exe_list,
                    "resolution": f"{width}x{height}",
                }
                if selected_hwnd and hwnd == selected_hwnd:
                    selected_imei = imei
            except Exception:
                continue

        if devices:
            self._replace_pc_devices(devices)
            return selected_imei
        return original_update_pc_device(self)

    DeviceManager.update_pc_device = update_pc_device_per_window


def _show_startup_message(title, text):
    """启动早期还没有窗口可当父窗口：直接弹系统消息框（警告图标 + 置顶 + 抢前台）。

    非交互会话（计划任务/断开的 RDP）里没人能点掉弹框、进程会一直挂着——看门狗到点
    强制退出，超时前正常关掉则照常返回。"""
    import threading
    if sys.platform != 'win32':
        print(text, file=sys.stderr)
        return
    watchdog = threading.Timer(STARTUP_MESSAGE_TIMEOUT, os._exit, [2])
    watchdog.daemon = True
    watchdog.start()
    try:
        ctypes.windll.user32.MessageBoxW(None, text, title, 0x30 | 0x1000 | 0x10000)
    finally:
        watchdog.cancel()


def guard_single_instance():
    """同一个多开实例只跑一个进程：配置目录和游戏窗口都不能两个进程共用
    （框架的单实例互斥在本应用里是关着的，多开全靠这里按实例各锁各的）。

    锁被占着时先等上一进程退出（重启生效是先起新进程再退旧进程）；等不到说明这个
    实例的窗口还开着——提示后退出，不带着同一份配置再开一个。"""
    from src.instances import hold_instance_lock, load_instance_name, window_title
    instance_id = config['instance_id']
    if hold_instance_lock(instance_id, wait=INSTANCE_LOCK_WAIT):
        return
    name = load_instance_name(instance_id)
    _show_startup_message(window_title(name), (
        f'窗口「{name}」已经在运行了。\n\n'
        '要多开，请到已打开窗口的「多开助手」里新建或打开别的窗口。\n'
        '如果它其实已经关了，多半是进程没退干净：在任务管理器里结束残留的 '
        'python / pythonw 进程后再试。'))
    raise SystemExit(2)


def install_config_migration():
    """启动早期迁移任务配置文件里的旧版打包字符串键、清理已下线的全局配置（详见 src/globals）。"""
    from src.globals import migrate_packed_task_configs, remove_retired_global_configs
    # OK 初始化前框架的 Config.config_folder 仍为主窗口的默认目录。
    configs_dir = get_path_relative_to_exe(config["config_folder"])
    migrate_packed_task_configs(configs_dir, include_instances=False)
    remove_retired_global_configs(configs_dir, include_instances=False)


# require_bg 校验灰名单（框架 capture_methods/interaction_methods 的类名，随框架升级需复核）：
# 截图侧吃不掉遮挡、交互侧会占用真实键鼠或抢前台的，都不满足「边用电脑边挂机」
BACKGROUND_UNSAFE_CAPTURES = {
    'ForegroundBitBltCaptureMethod': '仅前台截屏，窗口不在前台就取不到帧',
    'BitBltCaptureMethod': 'GetWindowDC 直拷，被遮挡时取到旧帧',
}
BACKGROUND_UNSAFE_INTERACTIONS = {
    'PynputInteraction': '占用真实鼠标键盘',
    'PyDirectInteraction': '占用真实鼠标键盘',
    'ForegroundPostMessageInteraction': '强制窗口到前台才能点击',
    'GenshinInteraction': '短暂屏蔽输入并移动真实光标',
}


def background_support_warnings(capture_name, interaction_name):
    """按后端类名产出 require_bg 告警 (kind, name, message) 列表；达标返回空。"""
    out = []
    reason = BACKGROUND_UNSAFE_CAPTURES.get(capture_name or '')
    if reason:
        out.append(('capture', capture_name,
                    f'截图方式 {capture_name} 不满足后台运行（{reason}），'
                    f'建议在连接设置改回「Windows Graphics Capture」'))
    reason = BACKGROUND_UNSAFE_INTERACTIONS.get(interaction_name or '')
    if reason:
        out.append(('interaction', interaction_name,
                    f'交互方式 {interaction_name} 不满足后台运行（{reason}），'
                    f'建议在连接设置改回「PostMessage」'))
    return out


def _warn_require_bg(dm, warned=None):
    """对已连接的设备管理器做 require_bg 校验，每实例每 (kind, name) 只告警一次。"""
    if not getattr(dm, 'windows_capture_config', None) or \
            not dm.windows_capture_config.get('require_bg', True):
        return
    if warned is None:
        warned = getattr(dm, '_bg_warned', None)
        if warned is None:
            warned = set()
            dm._bg_warned = warned
    for kind, name, msg in background_support_warnings(
            type(getattr(dm, 'capture_method', None)).__name__,
            type(getattr(dm, 'interaction', None)).__name__):
        if (kind, name) not in warned:
            warned.add((kind, name))
            logger.warning(msg)


_MINIMIZED_EN = 'Paused because game window is minimized or out of screen!'
_MINIMIZED_ZH = ('已暂停：游戏窗口被最小化或移出屏幕。遮挡窗口不影响挂机（WGC 后台截图），'
                 '只有最小化会停帧——把游戏窗口摆在屏幕内（可以被其他窗口盖住）即自动恢复')


def _wrap_notification_signal(signal):
    """把单条 notification 信号的 emit 包一层最小化文案本地化（幂等）。"""
    if getattr(signal, '_bg_localized', False):
        return
    original_emit = signal.emit

    def emit_localized(message, *args, **kwargs):
        if message == _MINIMIZED_EN:
            message = _MINIMIZED_ZH
        return original_emit(message, *args, **kwargs)

    signal.emit = emit_localized
    signal._bg_localized = True


def install_background_guard():
    """把 require_bg 声明（config['windows']）落成真校验，并本地化「最小化暂停」通知。

    连接/重连完成后检查当前截图与交互后端的后台能力，不达标只告警不阻断（可能是有意
    选择；ADB/Nemu IPC/浏览器等设备的后端类不在 PC 灰名单内，不会误报）；框架
    「最小化即暂停」的英文通知换成本地化指引——遮挡不影响挂机（WGC 后台截图），
    只有最小化会停帧。require_bg 配为 False 可整体跳过校验。
    同进程多实例下每个嵌入实例各建一条 EventBus：包装 EventBus.__init__ 让所有总线
    一并生效。"""
    from ok.core.events import EventBus, communicate
    from ok.device.DeviceManager import DeviceManager

    original_do_start = DeviceManager.do_start

    def do_start_check_bg(self, notify=True):
        result = original_do_start(self, notify)
        try:
            _warn_require_bg(self)
        except Exception as e:
            logger.debug(f"require_bg 校验失败（忽略）: {e}")
        return result

    DeviceManager.do_start = do_start_check_bg

    _wrap_notification_signal(communicate.notification)
    if not getattr(EventBus, '_bg_localized_init', False):
        original_bus_init = EventBus.__init__

        def bus_init_localized(self, *args, **kwargs):
            original_bus_init(self, *args, **kwargs)
            _wrap_notification_signal(self.notification)

        EventBus.__init__ = bus_init_localized
        EventBus._bg_localized_init = True


def maybe_relaunch_disguised():
    """进程伪装换壳：正常入口仍跑在 pythonw.exe 进程名下时，改用中性名解释器
    副本（工具箱.exe，见 instances.ensure_disguised_exe）重新拉起自身并以相对
    入口 main.py 传参——进程枚举与命令行不再暴露 python 解释器名与应用安装
    路径。换壳发生在单实例守卫之前：旧进程未持锁即退出，无锁竞争。调试入口、
    控制台解释器与换壳失败的场合就地继续（旧进程名运行，只少一层伪装）。"""
    if os.path.basename(sys.executable or '').lower() != 'pythonw.exe':
        return
    entry = sys.argv[0] if sys.argv else ''
    if not entry.lower().endswith('main.py'):
        return
    from src.instances import ensure_disguised_exe
    target = ensure_disguised_exe()
    if not target:
        return
    args = [target, 'main.py'] + [str(a) for a in sys.argv[1:]]
    try:
        subprocess.Popen(args, cwd=os.path.dirname(os.path.abspath(entry)))
    except OSError:
        logger.warning("进程伪装换壳失败，以原解释器名继续运行")
        return
    sys.exit(0)


_process_patched = False


def assemble_process_patches():
    """进程级一次性装配：类/模块级补丁与界面补丁只打一份（总控窗与 headless 共用）。

    嵌入模式（总控窗进程）与单实例 headless 模式都从这里过；重复调用是幂等的。
    """
    global _process_patched
    if _process_patched:
        return
    _process_patched = True
    install_log_filter()
    try:
        install_window_flicker_fix()
    except Exception as e:
        logger.warning(f"窗口闪烁容差补丁安装失败: {e}")
    try:
        install_adb_screencap_fix()
    except Exception as e:
        logger.warning(f"adb 截屏多显示器适配补丁安装失败: {e}")
    try:
        install_adb_input_fix()
    except Exception as e:
        logger.warning(f"adb 输入多显示器适配补丁安装失败: {e}")
    try:
        install_humanize_input_fix()
    except Exception as e:
        logger.warning(f"输入拟人化补丁安装失败: {e}")
    try:
        install_mumu_ipc_capture_fix()
    except Exception as e:
        logger.warning(f"MuMu Ipc 快速捕获补丁安装失败: {e}")
    try:
        install_background_guard()
    except Exception as e:
        logger.warning(f"后台模式守卫补丁安装失败: {e}")
    install_ui_patches()
    try:
        install_multi_window_devices()
    except Exception as e:
        logger.warning(f"多窗口设备枚举补丁安装失败: {e}")


def _migrate_instance_configs(configs_dir):
    """按实例目录迁移任务配置的旧版打包键、清理下线全局配置。"""
    from src.globals import migrate_packed_task_configs, remove_retired_global_configs
    migrate_packed_task_configs(configs_dir, include_instances=False)
    remove_retired_global_configs(configs_dir, include_instances=False)


def create_instance_runtime(instance_id, host):
    """同进程嵌入实例工厂（总控窗用）：装配一份实例运行时并挂进宿主容器。

    返回 ok.embedded.InstanceRuntime；框架异常向上抛，由壳决定占位页怎么报错。
    """
    from src.config import make_config
    from ok.embedded import InstanceRuntime

    assemble_process_patches()
    cfg = make_config(instance_id, config_logger=False)
    try:
        _migrate_instance_configs(get_path_relative_to_exe(cfg['config_folder']))
    except Exception as e:
        logger.warning(f"实例 #{instance_id} 配置迁移失败: {e}")
    return InstanceRuntime(instance_id, cfg, host).boot()


class _BootCancelled(Exception):
    """宿主在分阶段装配中途取消（停止/关壳），静默收尾。"""


_STAGE_ORDER = ('prepare', 'framework', 'app', 'mount')
_STAGE_TEXT = {
    'prepare': '正在准备配置…',
    'framework': '正在装配框架…',
    'app': '正在创建应用…',
    'mount': '正在加载界面…',
}


def create_instance_runtime_async(instance_id, host, on_stage, on_done, on_error, should_cancel=None):
    """分阶段装配（GUI 线程）：每个阶段一次事件循环往返，宿主界面保持可交互。

    阶段 prepare → framework → app → mount，每阶段先报 on_stage(文案) 再执行；
    任一阶段抛错（含 should_cancel() 为真的取消）都会收尾已建部分并回调 on_error，
    取消以 _BootCancelled 传达，宿主按静默处理。
    """
    from PySide6.QtCore import QTimer
    from src.config import make_config
    from ok.embedded import InstanceRuntime

    state = {'runtime': None}

    def run(stage_id):
        try:
            if should_cancel is not None and should_cancel():
                raise _BootCancelled()
            on_stage(_STAGE_TEXT[stage_id])
            runtime = state['runtime']
            if stage_id == 'prepare':
                assemble_process_patches()
                cfg = make_config(instance_id, config_logger=False)
                try:
                    _migrate_instance_configs(get_path_relative_to_exe(cfg['config_folder']))
                except Exception as e:
                    logger.warning(f"实例 #{instance_id} 配置迁移失败: {e}")
                runtime = InstanceRuntime(instance_id, cfg, host)
                runtime.prepare()
                state['runtime'] = runtime
            elif stage_id == 'framework':
                runtime.init_framework()
            elif stage_id == 'app':
                runtime.init_app()
            else:
                runtime.mount_ui()
                on_done(runtime)
                return
            QTimer.singleShot(0, lambda: run(_STAGE_ORDER[_STAGE_ORDER.index(stage_id) + 1]))
        except Exception as e:
            runtime = state.get('runtime')
            if runtime is not None:
                try:
                    runtime.shutdown()
                except Exception as se:
                    logger.warning(f"实例 #{instance_id} 装配失败收尾出错: {se}")
            if not isinstance(e, _BootCancelled):
                logger.error(f"窗口 #{instance_id} 装配失败: {e}")
            on_error(e)

    QTimer.singleShot(0, lambda: run('prepare'))


def main(debug=False):
    """headless / 单实例入口：装配进程补丁后启动一个独立实例进程。"""
    if not debug:
        maybe_relaunch_disguised()
    guard_single_instance()
    try:
        install_config_migration()
    except Exception as e:
        logger.warning(f"任务配置迁移失败: {e}")
    assemble_process_patches()
    try:
        install_per_instance_log()
    except Exception as e:
        logger.warning(f"多开日志分目录补丁安装失败: {e}")

    if debug:
        config['debug'] = True

    app = ok.OK(config)
    app.start()
