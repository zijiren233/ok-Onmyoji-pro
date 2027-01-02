"""实例窗口被总控窗收编时的自适配，以及总控窗崩溃后的自愈。

收编是「受控弹窗」：总控窗给实例窗口挂 WS_EX_TOOLWINDOW（离开任务栏/Alt-Tab）、按它
Tab 区的几何摆放窗口；不挂 WS_CHILD 也不设 owner——跨进程 WS_CHILD 键盘到不了子进程
（实测），owner 死亡还会连带销毁 owned 窗口（壳崩溃 = 实例窗口陪葬）。为此实例侧装
一个秒级轮询，按「扩展样式 × 总控窗存活互斥量」判定三态：

- managed（样式在、壳活着）：隐藏自绘标题栏——Tab 里不需要双重标题条，标题条的 ✕
  还会整个关掉实例；位置与显隐都归壳管。
- orphan（样式在、壳死了）：壳没走正常退出（崩溃/被杀）——摘掉样式弹回普通独立窗口，
  标题栏恢复，实例进程与数据毫发无伤。
- free（样式不在）：自由态，确保标题栏可见（壳正常释放后回到这里）。

状态判定是纯函数（embed_state），Win32 探测只有「读自己样式」与「探壳互斥量」两步。
"""
import ctypes
import logging
import sys

from ctypes import wintypes

from src.instances import is_shell_running

logger = logging.getLogger("ok")

GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x80

FREE, MANAGED, ORPHAN = 'free', 'managed', 'orphan'


def embed_state(managed_style, shell_alive):
    """三态判定（纯函数）：managed_style=自己的扩展样式带 toolwindow；shell_alive=壳的
    存活互斥量被持有。"""
    if not managed_style:
        return FREE
    return MANAGED if shell_alive else ORPHAN


_user32 = ctypes.windll.user32
_user32.GetWindowLongPtrW.restype = ctypes.c_longlong
_user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.SetWindowLongPtrW.restype = ctypes.c_longlong
_user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_longlong]


def _self_heal(hwnd):
    """摘掉 toolwindow 样式（壳死了，弹回独立窗口）。"""
    ex = _user32.GetWindowLongPtrW(wintypes.HWND(hwnd), GWL_EXSTYLE)
    _user32.SetWindowLongPtrW(wintypes.HWND(hwnd), GWL_EXSTYLE, ex & ~WS_EX_TOOLWINDOW)


def install_embed_awareness():
    """挂在 App._create_main_window 尾部（OK 的组合成员 og.app 是 App 实例）：主窗口建好
    （含语言切换重建）就在 GUI 线程起一个秒级轮询。轮询只需要读样式与探互斥量，标题栏
    显隐直接在窗口上做。"""
    if sys.platform != 'win32':
        return
    import ok

    original = ok.App._create_main_window

    def patched(self):
        window = original(self)
        try:
            # original 本身没有 return（返回 None）：窗口从 self.main_window 拿
            _start_polling(self.main_window)
        except Exception as e:
            logger.warning(f"总控窗收编自适配轮询启动失败: {e}")
        return window

    ok.App._create_main_window = patched


def _start_polling(window):
    from PySide6.QtCore import QTimer

    logger.info("总控窗收编自适配轮询已启动")
    seen = [FREE]

    def tick():
        state = _tick(window)
        if state != seen[0]:
            seen[0] = state
            logger.info(f"收编自适配状态切换：{state}")

    timer = QTimer(window)
    timer.timeout.connect(tick)
    timer.start(1000)


def _tick(window):
    """跑一轮判定并应用，返回当轮状态（供轮询记日志）。"""
    try:
        from ok import og
        current = getattr(og, 'app', None)
        current = getattr(current, 'main_window', None) if current is not None else None
        if current is None or current is not window:
            return FREE                 # 语言切换刚重建了窗口，旧窗口的轮询不再插手
        hwnd = int(window.winId().__int__())
        ex = _user32.GetWindowLongPtrW(wintypes.HWND(hwnd), GWL_EXSTYLE)
        state = embed_state(bool(ex & WS_EX_TOOLWINDOW), is_shell_running())
        title_bar = getattr(window, 'title_bar', None)
        if state == ORPHAN:
            _self_heal(hwnd)
            logger.info("总控窗异常退出，窗口已恢复独立模式")
        if title_bar is not None:
            visible = state == FREE
            if title_bar.isVisible() != visible:
                title_bar.setVisible(visible)
        return state
    except Exception as e:
        logger.warning(f"总控窗收编自适配轮询异常: {e}")
        return FREE
