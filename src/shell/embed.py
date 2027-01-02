"""总控窗对实例窗口的收编/摆放（纯 Win32，无 Qt 依赖；Qt 侧在 shell_app）。

受控弹窗方案：实例窗口保持独立顶层进程与输入队列（键盘天然工作），总控窗只做三件事——
挂 WS_EX_TOOLWINDOW 让它从任务栏/Alt-Tab 消失、按占位区几何 SetWindowPos、切 Tab 时
显示/隐藏。特意不挂 WS_CHILD 也不设 owner：跨进程 WS_CHILD 键盘到不了子进程（实测），
而 owner 死亡会连带销毁 owned 窗口（壳崩溃 = 全部实例窗口陪葬）。代价是 z 序要自己
抬——每轮同步把弹窗显式插到它占位区所在顶层窗口之上。

实例侧的配对逻辑（toolwindow 自检测、壳死自愈）见 src/embed_awareness.py。
"""
import ctypes
from ctypes import wintypes

GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x80
SWP_NOACTIVATE = 0x10
HWND_TOP = 0
SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
GA_ROOT = 2
GW_HWNDPREV = 3      # z 序里更高一层的窗口

_user32 = ctypes.windll.user32
_user32.GetWindowLongPtrW.restype = ctypes.c_longlong
_user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.SetWindowLongPtrW.restype = ctypes.c_longlong
_user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_longlong]
_user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                 ctypes.c_int, ctypes.c_int, ctypes.c_uint]
_user32.GetWindow.argtypes = [wintypes.HWND, ctypes.c_uint]
_user32.GetWindow.restype = ctypes.c_longlong
_user32.GetAncestor.restype = ctypes.c_longlong
_user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
_user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.IsWindow.argtypes = [wintypes.HWND]
_user32.IsWindow.restype = wintypes.BOOL
_user32.IsIconic.argtypes = [wintypes.HWND]
_user32.IsIconic.restype = wintypes.BOOL
_user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]


def managed_exstyle(exstyle):
    """收编态的扩展样式：加 toolwindow（离开任务栏与 Alt-Tab）。纯函数可测。"""
    return exstyle | WS_EX_TOOLWINDOW


def free_exstyle(exstyle):
    """释放态的扩展样式：摘掉 toolwindow。纯函数可测。"""
    return exstyle & ~WS_EX_TOOLWINDOW


def is_managed(hwnd):
    """该窗口是否处于收编态（带 toolwindow 样式）。"""
    return bool(_user32.GetWindowLongPtrW(wintypes.HWND(hwnd), GWL_EXSTYLE) & WS_EX_TOOLWINDOW)


def is_window(hwnd):
    """句柄还指着一个活窗口吗（实例进程可能已退出）。"""
    return bool(hwnd) and bool(_user32.IsWindow(wintypes.HWND(hwnd)))


def take_over(hwnd):
    """收编：挂 toolwindow 样式。返回是否成功（样式位写没写进去）。"""
    ex = _user32.GetWindowLongPtrW(wintypes.HWND(hwnd), GWL_EXSTYLE)
    return _user32.SetWindowLongPtrW(wintypes.HWND(hwnd), GWL_EXSTYLE,
                                     managed_exstyle(ex)) is not None


def release(hwnd):
    """释放：摘 toolwindow，恢复成普通顶层窗口。"""
    ex = _user32.GetWindowLongPtrW(wintypes.HWND(hwnd), GWL_EXSTYLE)
    _user32.SetWindowLongPtrW(wintypes.HWND(hwnd), GWL_EXSTYLE, free_exstyle(ex))


def show(hwnd, on):
    """显示/隐藏弹窗，都不抢前台（前台由使用者点击决定）。"""
    _user32.ShowWindow(wintypes.HWND(hwnd), SW_SHOWNOACTIVATE if on else SW_HIDE)


def place_above(hwnd, ancestor_hwnd, x, y, w, h):
    """把弹窗摆到 ancestor（占位区所在顶层窗口）正上方，几何用物理像素。

    SetWindowPos 的 hWndInsertAfter 语义是「插到该窗之下」（实测：插完弹窗的
    GW_HWNDNEXT 正是 ancestor）——要弹窗在 ancestor 之上，得插到 ancestor 的
    上邻窗口之下；ancestor 已是最顶层时上邻为空，即 HWND_TOP。SWP_NOACTIVATE：
    摆放不抢前台，使用者点击时由系统自然激活弹窗。"""
    above = int(_user32.GetWindow(wintypes.HWND(ancestor_hwnd), GW_HWNDPREV) or 0)
    _user32.SetWindowPos(wintypes.HWND(hwnd), wintypes.HWND(above),
                         int(x), int(y), int(w), int(h), SWP_NOACTIVATE)


def root_of(hwnd):
    """窗口链的顶层 HWND（占位 widget 的 winId → 所在顶层窗口）。"""
    return int(_user32.GetAncestor(wintypes.HWND(hwnd), GA_ROOT))


def window_rect(hwnd):
    """屏幕物理坐标 (left, top, right, bottom)；窗口没了返回 None。"""
    rect = wintypes.RECT()
    if not _user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
        return None
    return rect.left, rect.top, rect.right, rect.bottom


def is_minimized(hwnd):
    return bool(_user32.IsIconic(wintypes.HWND(hwnd)))
