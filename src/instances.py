"""多开实例：编号、名字、运行锁与启动（纯逻辑，无 Qt 依赖；界面在 src/ui/MyTab.py）。

一实例一进程：以 --instance N 启动，配置落 configs（1 号）或 configs/instance_N（N≥2），
日志落 logs/N，彼此天然隔离。编号只是目录名与进程参数，给人看、让人记的是名字——名字
存在各实例自己配置目录的 instance.json 里，与数据同进退：改名不动数据目录，删目录即
连名字一起删。1 号缺省叫「默认」，没起过名的旧实例按编号显示（如「9」），改名即可。

运行状态以命名互斥量为唯一事实：进程启动即持有、退出（含崩溃）由系统回收，不落盘、
无残留。列表页据此显示「运行中/未启动」并拦住重复启动——同一配置目录跑两个进程会
互相覆盖配置、抢同一个游戏窗口。启动方在子进程拿到自己的锁之前替它占住「启动位」，
别的窗口在这段时间里同样不会重复启动。
"""
import ctypes
import hashlib
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass

from ok.util.file import get_relative_path, read_json_file
from src.config_store import write_json_atomic
from src.task_profiles import valid_display_name

# 应用显示名只出现在窗口标题等对外可见处；用中性名，避免窗口枚举按已知工具名
# 识别。改名只动这一个常量，窗口标题、多开助手改名、诊断包名全部跟随。
APP_NAME = '工具箱'
_DISGUISED_EXE_NAME = '工具箱.exe'     # 进程伪装：pythonw.exe 的中性名副本（见 ensure_disguised_exe）
CONFIGS_DIR = 'configs'                # 实例目录的根：与框架配置目录同根（当前工作目录相对）
INSTANCE_META = 'instance.json'        # 实例名文件，落在各实例自己的配置目录里
DEFAULT_NAME = '默认'                  # 1 号实例的缺省名，主窗口专用
MAX_NAME_LEN = 16
_INSTANCE_DIR_RE = re.compile(r'instance_(\d+)$')

STARTING_SUFFIX = '.starting'          # 「启动位」互斥量后缀
_ERROR_ALREADY_EXISTS = 183

_kernel32 = None
_instance_lock = None       # 本进程持有的实例锁句柄：进程存活期间不放，退出由系统回收
_own_lock_id = None         # _instance_lock 属于哪个实例：本进程只可能持自己那把，改名放行就认它
_starting_locks = {}        # 本进程替「正在启动的实例」占的启动位 {编号: 句柄}


@dataclass(frozen=True)
class Instance:
    id: int          # 编号：目录名与进程参数
    name: str        # 名字：窗口标题与列表显示
    path: str        # 配置目录


def window_title(name):
    """窗口标题（gui_title）：应用名 · 实例名。窗口标题栏与标题栏文字显示它；启动条按钮、
    诊断包名每秒/每次导出实时重读；通知、关于页在启动时读一次，改名后到下次启动才跟上。"""
    return f'{APP_NAME} · {name}'


def default_name(instance_id):
    """没起过名时的显示名：1 号「默认」，其余用编号。"""
    return DEFAULT_NAME if instance_id == 1 else str(instance_id)


def instances_root(configs_dir=None):
    """实例目录的根 configs/：不传按当前工作目录解析，与框架 Config 同一口径。"""
    return get_relative_path(configs_dir or CONFIGS_DIR)


def _dir_name(instance_id):
    """实例在 configs/ 下的目录名：1 号是根本身（空串），N≥2 是 instance_N。"""
    if type(instance_id) is not int or instance_id < 1:
        raise ValueError('窗口编号必须是正整数')
    return '' if instance_id == 1 else f'instance_{instance_id}'


def config_folder(instance_id):
    """实例配置目录相对应用根（框架 Config.config_folder 的取值）：1 号 configs，
    N≥2 configs/instance_N。"""
    return CONFIGS_DIR if instance_id == 1 else f'{CONFIGS_DIR}/{_dir_name(instance_id)}'


def instance_dir(instance_id, configs_dir=None):
    """实例配置目录：1 号直接用 configs/ 根，N≥2 用 configs/instance_N。"""
    return os.path.normpath(os.path.join(instances_root(configs_dir), _dir_name(instance_id)))


def load_instance_name(instance_id, configs_dir=None):
    """实例名：instance.json 的 name；缺失、损坏、手改坏（空白/过长/带控制字符/字符集
    不合法）都用缺省名。写入侧 name_error 已拦住坏名字，读侧再按 valid_display_name
    白名单滤一道防手改文件：标题栏不能出现双向控制符这类显示层危险字符，列表里也
    不能有看不见名字的行（纯零宽字符）。"""
    try:
        data = read_json_file(os.path.join(instance_dir(instance_id, configs_dir), INSTANCE_META))
    except (OSError, ValueError):      # 被占用、非文本等读不了的情况同按缺失处理
        data = None
    name = data.get('name') if isinstance(data, dict) else None
    name = name.strip() if isinstance(name, str) else ''
    if (len(name) > MAX_NAME_LEN or any(ord(ch) < 32 for ch in name)
            or not valid_display_name(name)):
        name = ''
    return name or default_name(instance_id)


def list_instances(configs_dir=None):
    """全部实例，按编号：1 号恒在（主窗口），其余按 configs/instance_N 目录计。"""
    root = instances_root(configs_dir)
    ids = [1]
    if os.path.isdir(root):
        for entry in os.listdir(root):
            m = _INSTANCE_DIR_RE.match(entry)
            if (m and int(m.group(1)) >= 2 and str(int(m.group(1))) == m.group(1)
                    and os.path.isdir(os.path.join(root, entry))):
                ids.append(int(m.group(1)))
    return [Instance(i, load_instance_name(i, configs_dir), instance_dir(i, configs_dir))
            for i in sorted(set(ids))]


def name_error(name, taken=(), instance_id=None):
    """起名校验：合法返回 None，否则返回给使用者看的原因。

    taken=其他实例已占用的名字；instance_id=正在起名的实例（「默认」只许 1 号用）。
    """
    name = str(name or '').strip()
    if not name:
        return '名字不能为空'
    if len(name) > MAX_NAME_LEN:
        return f'名字最多 {MAX_NAME_LEN} 个字'
    if not valid_display_name(name):
        return '名字只能用中文、字母、数字、空格和 _ - ( )'
    if name.isdigit():
        return '名字不能是纯数字，免得和编号混淆'
    if name == DEFAULT_NAME and instance_id != 1:
        return f'「{DEFAULT_NAME}」是主窗口专用的名字'
    if name.casefold() in {str(t).casefold() for t in taken}:
        return f'已经有叫「{name}」的窗口了'
    return None


def _claim_instance_dir(configs_dir):
    """原子占位：建目录成功的编号归本次新建（两个窗口同时新建也不会撞号）。"""
    n = 2
    while True:
        path = instance_dir(n, configs_dir)
        try:
            os.makedirs(path)
            return n
        except FileExistsError:
            n += 1


def _set_name(instance_id, name, configs_dir, instances):
    """校验并落盘：instances=现存全部实例（新建时不含本实例，改名时含）。"""
    name = str(name).strip()
    error = name_error(name, [i.name for i in instances if i.id != instance_id], instance_id)
    if error:
        raise ValueError(error)
    path = instance_dir(instance_id, configs_dir)
    # 落盘前按最新列表再查一次重名：调用方拿到的快照可能已过期（两个窗口同时给各自的
    # 新窗口起同一个名字）。残余竞态窗口缩到毫秒级；彻底封死需要跨窗口串行化，不值得
    fresh = [i.name for i in list_instances(configs_dir) if i.id != instance_id]
    if name.casefold() in {n.casefold() for n in fresh}:
        raise ValueError(f'已经有叫「{name}」的窗口了')
    write_json_atomic(os.path.join(path, INSTANCE_META), {'name': name})
    return Instance(instance_id, name, path)


def create_instance(name, configs_dir=None):
    """新建实例：校验名字 → 占编号 → 建目录落名字，返回 Instance；名字不合法抛 ValueError。"""
    instances = list_instances(configs_dir)
    error = name_error(name, [i.name for i in instances])
    if error:
        raise ValueError(error)
    instance_id = _claim_instance_dir(configs_dir)
    try:
        return _set_name(instance_id, name, configs_dir, instances)
    except BaseException:
        # 刚占的目录是空的才回收（名字没写进去），不留一个空壳实例
        path = instance_dir(instance_id, configs_dir)
        if os.path.isdir(path) and not os.listdir(path):
            os.rmdir(path)
        raise


def rename_instance(instance_id, name, configs_dir=None):
    """实例改名：只改显示的名字，配置目录与数据不动；名字不合法抛 ValueError。

    正在运行（或正在启动）的实例不许改名——运行中的窗口标题在启动时读定，只改盘上的
    名字会让标题与列表对不上；本窗口自己例外（持着自己的运行锁，改名即时生效）。
    """
    if is_instance_live(instance_id):
        if _own_lock_id != instance_id:
            raise ValueError('这个窗口正在运行，先关掉它再改名')
    elif _held(lock_name(instance_id, STARTING_SUFFIX)):
        raise ValueError('这个窗口正在启动，稍后再试')
    return _set_name(instance_id, name, configs_dir, list_instances(configs_dir))


def remove_instance(instance_id, configs_dir=None):
    """删除实例：整个配置目录送进回收站，返回是否已删除。

    1 号是主窗口不许删；正在运行（含正在启动）的实例不许删——它的进程还在读写
    这份配置。不满足抛 ValueError。
    检查通过后先替它占住「启动位」再动手：占住后别的窗口在这段时间拉不起它，而
    「首查时还没人动、占位前刚被别的窗口拉起」的交错也会在占位后的复核里被拦下——
    目录不会在子进程正要起来时被送进回收站（否则它会把目录当缺省重建，名字丢失）。
    """
    if instance_id == 1:
        raise ValueError('主窗口不能删除')
    if is_instance_running(instance_id):
        raise ValueError('这个窗口正在运行，先关掉它再删除')
    path = instance_dir(instance_id, configs_dir)
    if not os.path.isdir(path):
        return True
    slot = _mutex(lock_name(instance_id, STARTING_SUFFIX))
    if slot is None and sys.platform == 'win32':
        raise ValueError('这个窗口正在启动，稍后再试')
    try:
        if is_instance_live(instance_id):       # 首查之后、占位之前刚被拉起的进程
            raise ValueError('这个窗口正在运行，先关掉它再删除')
        _to_recycle_bin(path)
    finally:
        if slot is not None:
            _kernel32.CloseHandle(slot)
    return not os.path.exists(path)


def _to_recycle_bin(path):
    """目录送进回收站（可找回）。回收站被禁用/不可用时，Windows 会先征询「永久删除」
    （FOF_WANTNUKEWARNING），确认才会永久删、取消则保留目录；操作失败直接报错，
    绝不静默退化成永久删除。"""
    if sys.platform != 'win32':
        shutil.rmtree(path)
        return
    from win32com.shell import shell, shellcon
    flags = (shellcon.FOF_ALLOWUNDO | shellcon.FOF_NOCONFIRMATION | shellcon.FOF_SILENT
             | shellcon.FOF_WANTNUKEWARNING)
    code, aborted = shell.SHFileOperation(
        (0, shellcon.FO_DELETE, path, None, flags, None, None))
    if code or aborted:
        raise OSError(f'送进回收站失败（错误码 {code}{"，已取消" if aborted else ""}）')


# ---- 运行锁（命名互斥量） ----

def _mutex(name):
    """新建命名互斥量：名字没人占则建成的句柄归调用方（用完 CloseHandle）；已被别的
    进程或本进程持有返回 None。非 Windows 平台没有多开，恒返回 None。"""
    global _kernel32
    if sys.platform != 'win32':
        return None
    if _kernel32 is None:
        # use_last_error：紧随调用读错误码才可靠，否则会被 ctypes 自身的系统调用冲掉
        k32 = ctypes.WinDLL('kernel32', use_last_error=True)
        k32.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
        k32.CreateMutexW.restype = ctypes.c_void_p
        k32.CloseHandle.argtypes = (ctypes.c_void_p,)
        _kernel32 = k32
    handle = _kernel32.CreateMutexW(None, False, name)
    existed = ctypes.get_last_error() == _ERROR_ALREADY_EXISTS
    if handle and not existed:
        return handle
    if handle:
        _kernel32.CloseHandle(handle)
    return None


def _dir_tag():
    """按安装目录区分互斥量的 tag：装在不同目录的两份程序互不干扰。"""
    return hashlib.md5(os.path.normcase(os.getcwd()).encode('utf-8')).hexdigest()[:16]


def lock_name(instance_id, suffix=''):
    """实例的运行锁互斥量名。"""
    return f'Local\\{APP_NAME}-instance-{_dir_tag()}-{instance_id}{suffix}'


def shell_lock_name():
    """总控窗（单窗口多 Tab 管理全部实例，见 src/shell）的存活互斥量名：实例侧的
    收编自适配（src/embed_awareness）靠它判断壳是否还活着，壳崩溃时弹回独立窗口。"""
    return f'Local\\{APP_NAME}-shell-{_dir_tag()}'


def is_shell_running():
    """总控窗是否在跑。"""
    return _held(shell_lock_name())


def hold_shell_lock():
    """总控窗进程启动时持有自己的存活锁：实例侧的自适配轮询（src/embed_awareness）
    据此判断壳还活着；锁由进程退出（含崩溃）时系统回收。已被别的总控窗持有返回 False。"""
    global _shell_lock
    if _shell_lock is not None or sys.platform != 'win32':
        return True
    _shell_lock = _mutex(shell_lock_name())
    return _shell_lock is not None


_shell_lock = None


def hold_instance_lock(instance_id, wait=0):
    """持有本实例的锁（进程启动时调一次，存活期间不放）。

    锁被占着时最多等 wait 秒——更新后的「重启生效」是先起新进程再退旧进程，上一进程
    还在退出时新进程要等它放锁；等不到返回 False（同实例已有进程在跑）。
    """
    global _instance_lock, _own_lock_id
    if _instance_lock is not None or sys.platform != 'win32':
        return True
    deadline = time.monotonic() + max(0.0, wait)
    while True:
        _instance_lock = _mutex(lock_name(instance_id))
        if _instance_lock is not None:
            _own_lock_id = instance_id    # 这把锁是谁的记下来：改名只放行持锁的本窗口
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.25)


def _held(name):
    """名为 name 的互斥量是否已被持有（别的进程，或本进程此前占的）。"""
    handle = _mutex(name)
    if handle is None:                    # 被占用（非 Windows 平台没有这机制，恒视为没被占）
        return sys.platform == 'win32'
    _kernel32.CloseHandle(handle)         # 没人占：探针用完即放，不留到自己手里
    return False


def is_instance_live(instance_id):
    """该实例的进程是否已起来（持有自己的锁）。"""
    return _held(lock_name(instance_id))


def begin_starting(instance_id):
    """替将要启动的实例占住「启动位」：子进程拿到自己的锁之前，别的窗口据此不重复启动。
    已有人占着返回 False。"""
    handle = _mutex(lock_name(instance_id, STARTING_SUFFIX))
    if handle is None:
        return sys.platform != 'win32'
    _starting_locks[instance_id] = handle
    return True


def end_starting(instance_id):
    """放掉本进程替该实例占的启动位（没占过则无操作）。"""
    handle = _starting_locks.pop(instance_id, None)
    if handle is not None:
        _kernel32.CloseHandle(handle)


def is_instance_running(instance_id):
    """该实例是否已有进程在跑，或正被某个窗口启动（启动位被占，哪个窗口占的都算）。"""
    return _held(lock_name(instance_id)) or _held(lock_name(instance_id, STARTING_SUFFIX))


# ---- 拉起进程与切窗口 ----

_ENTRY_NAMES = ('main.py', 'main_debug.py')   # 程序入口（正常启动 / 调试模式）


def _entry_script():
    """程序入口 main.py 的绝对路径：与本文件同仓的根目录（src 的上一级）下。"""
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), _ENTRY_NAMES[0])


def _entry_scripts():
    """两个程序入口（正常启动 / 调试）在应用根下的绝对路径：认进程时的对照表。"""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return {os.path.normcase(os.path.join(root, name)) for name in _ENTRY_NAMES}


def ensure_disguised_exe():
    """中性进程名解释器副本：把 pythonw.exe 复制为 工具箱.exe，进程枚举看到的
    不再是 python。副本落后于源（python 更新过）时重拷；运行中占用导致拷贝失败
    时沿用旧副本。非 GUI 解释器（控制台 python）不伪装——它们是一次性短命进程。
    失败返回 None，调用方退回 sys.executable。"""
    src = sys.executable or ''
    if os.path.basename(src).lower() != 'pythonw.exe':
        return None
    dst = os.path.join(os.path.dirname(src), _DISGUISED_EXE_NAME)
    try:
        if os.path.isfile(dst) and os.path.getmtime(src) <= os.path.getmtime(dst):
            return dst
        shutil.copyfile(src, dst)
        return dst
    except OSError:
        return dst if os.path.isfile(dst) else None


def launch_instance(instance_id):
    """以 --instance N 另起一个进程，返回 Popen；找不到程序入口，或实例配置目录已经
    不在（行上的状态最多是一秒前的旧账），抛 OSError——不带目录硬拉，进程会把目录
    当缺省重建，列表里冒出一个没有名字的空实例。"""
    main_py = _entry_script()
    if not os.path.isfile(main_py):
        raise OSError(f'未找到程序入口 {main_py}')
    if not os.path.isdir(instance_dir(instance_id)):
        raise OSError(f'窗口 #{instance_id} 的配置目录不存在，可能刚被删除')
    exe = ensure_disguised_exe() or sys.executable
    return subprocess.Popen(
        [exe, main_py, '--instance', str(instance_id)],
        cwd=os.path.dirname(main_py),
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0)


def launch_shell():
    """另起总控窗进程（main.py --shell，见 src/shell）；已在跑时它会激活既有窗口后退出。
    返回 Popen。找不到程序入口抛 OSError。"""
    main_py = _entry_script()
    if not os.path.isfile(main_py):
        raise OSError(f'未找到程序入口 {main_py}')
    exe = ensure_disguised_exe() or sys.executable
    return subprocess.Popen(
        [exe, main_py, '--shell'],
        cwd=os.path.dirname(main_py),
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0)


def _instance_pids(instance_id):
    """正在跑的该实例的进程号：命令行是「本目录的程序入口 [--instance N]」。

    认进程而不认窗口标题——标题只差一个后缀的两个名字（「大号」与「大号 2」）按前缀
    会认错窗口，标题的排版也随框架版本变。--instance 可带可不带：桌面快捷方式与
    「重启生效」的原样传参链路都不带，不带视为 1 号；带则必须等于要找的编号。
    （用 OK_INSTANCE 环境变量启动的实例匹配不到，当前没有入口这么启动，切窗口
    会对它退到「请从任务栏切换过去」的提示。）"""
    import psutil
    entries = _entry_scripts()
    pids = set()
    for proc in psutil.process_iter(['pid', 'cmdline']):
        cmd = proc.info.get('cmdline')
        if not isinstance(cmd, list) or len(cmd) < 2:
            continue
        if os.path.basename(str(cmd[1])).lower() not in _ENTRY_NAMES:
            continue
        if '--shell' in cmd[2:]:
            continue        # 总控窗（--shell）不是任何实例的进程，别把它认成 1 号
        try:
            script = cmd[1] if os.path.isabs(cmd[1]) else os.path.join(proc.cwd(), cmd[1])
        except Exception:              # 进程已退出 / 无权读它的工作目录
            continue
        if os.path.normcase(os.path.normpath(script)) not in entries:
            continue
        rest = cmd[2:]
        if '--instance' in rest:
            i = rest.index('--instance')
            if i + 1 >= len(rest) or rest[i + 1] != str(instance_id):
                continue
        elif instance_id != 1:         # 不带参数的启动只可能是主窗口
            continue
        pids.add(proc.info['pid'])
    return pids


def find_instance_window(instance_id):
    """运行中的实例的主窗口句柄：按进程找窗口，无所有者里先取标题以应用名开头的最大
    者（主窗口的原生标题=「应用名 · 名字 版本」），没有标题命中再退回全无主窗里取最大
    （对话框带所有者，辅助窗口是零尺寸）。找不到返回 0。总控窗收编用——必须认准 Qt
    主窗口，进程里另有更大的无主覆盖窗，按大小挑会认错。activate_instance 是它的
    兄弟——同样口径，多一步切前台。"""
    if sys.platform != 'win32':
        return 0
    import win32con
    import win32gui
    import win32process
    pids = _instance_pids(instance_id)
    if not pids:
        return 0
    prefix = window_title('')
    found = []

    def visit(hwnd, _):
        try:
            if win32process.GetWindowThreadProcessId(hwnd)[1] not in pids:
                return
            if win32gui.GetWindow(hwnd, win32con.GW_OWNER):
                return                  # 对话框带所有者；要找的是主窗口
            if not win32gui.IsWindowVisible(hwnd):
                return                  # 隐藏的覆盖/采集窗也可能带同前缀标题，绝不能收
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
            title = win32gui.GetWindowText(hwnd)
        except Exception:
            return                      # 枚举途中窗口没了
        found.append((title.startswith(prefix), (right - left) * (bottom - top), hwnd))

    win32gui.EnumWindows(visit, None)
    if not found:
        return 0
    titled = [entry for entry in found if entry[0]]
    return max(titled or found, key=lambda entry: entry[1])[2]


def activate_instance(instance_id):
    """把运行中的实例窗口切到前台：按进程找到它的窗口，取其中无所有者的最大那个
    （主窗口；对话框带所有者，辅助窗口是零尺寸）。返回是否找到并切过去。"""
    if sys.platform != 'win32':
        return False
    import win32con
    import win32gui
    import win32process
    pids = _instance_pids(instance_id)
    if not pids:
        return False
    found = []

    def visit(hwnd, _):
        try:
            if win32process.GetWindowThreadProcessId(hwnd)[1] not in pids:
                return
            if win32gui.GetWindow(hwnd, win32con.GW_OWNER):
                return                  # 对话框带所有者；要找的是主窗口
            if not win32gui.IsWindowVisible(hwnd):
                return                  # 隐藏的覆盖/采集窗（见 find_instance_window）
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        except Exception:
            return                      # 枚举途中窗口没了
        found.append(((right - left) * (bottom - top), hwnd))

    win32gui.EnumWindows(visit, None)
    if not found:
        return False
    hwnd = max(found)[1]
    if win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    else:
        win32gui.ShowWindow(hwnd, win32con.SW_SHOW)
    try:
        win32gui.SetForegroundWindow(hwnd)
    except Exception:
        return False        # 系统前台锁：窗口已还原到屏幕上，只是没抢到焦点
    return True
