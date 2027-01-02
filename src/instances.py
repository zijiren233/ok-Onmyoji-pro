"""多开实例：编号、名字、运行锁与进程伪装（纯逻辑，无 Qt 依赖；界面在 src/ui/MyTab.py）。

多开走总控窗同进程嵌入（src/shell/shell_app.py + ok/embedded.py），命令行 headless
路径仍维持一实例一进程。配置落 configs（1 号）或 configs/instance_N（N≥2），日志落
logs/N，彼此隔离。编号只是目录名与锁后缀，给人看、让人记的是名字——名字存在各实例
自己配置目录的 instance.json 里，与数据同进退：改名不动数据目录，删目录即连名字一
起删。1 号缺省叫「默认」，没起过名的旧实例按编号显示（如「9」），改名即可。

运行状态以命名互斥量为唯一事实：实例启动时持有、停止或进程退出（含崩溃）时由系统
回收，不落盘、无残留。列表页据此显示「当前窗口/运行中/未启动」并拦住重复启动——
同一配置目录跑两份会互相覆盖配置、抢同一个游戏窗口。
"""
import ctypes
import hashlib
import os
import re
import shutil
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


_ERROR_ALREADY_EXISTS = 183   # CreateMutexW：名字已存在（互斥量被持）时的错误码
_kernel32 = None
_shell_lock = None       # 壳进程存活锁（hold_shell_lock）
_embedded_locks = {}     # 总控窗进程内各嵌入运行时持有的实例锁 {编号: 句柄}
_shell_hooks = None      # 壳注入的钩子（_renamed_by_shell 用），见 bind_shell_hooks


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

    独立进程运行中（headless）的实例不许改名——窗口标题在启动时读定；总控窗内嵌运行
    的实例经壳内钩子放行，由壳即时同步 Tab 与窗口标题。
    """
    if is_instance_live(instance_id):
        # 嵌入运行中的实例由总控窗的「多开助手」改名（运行时即时换标题），独立进程
        # 路径（headless）依旧拒绝——总控窗外的进程拿不到实时标题
        if not _renamed_by_shell(instance_id):
            raise ValueError('这个窗口正在运行，请到总控窗的「多开助手」里改名')
    return _set_name(instance_id, name, configs_dir, list_instances(configs_dir))


def remove_instance(instance_id, configs_dir=None):
    """删除实例：整个配置目录送进回收站，返回是否已删除。

    1 号是主窗口不许删；正在运行（持有互斥量）的实例不许删——运行时仍在读写这份配置。
    不满足抛 ValueError。
    """
    if instance_id == 1:
        raise ValueError('主窗口不能删除')
    if is_instance_live(instance_id):
        raise ValueError('这个窗口正在运行，先停掉它再删除')
    path = instance_dir(instance_id, configs_dir)
    if not os.path.isdir(path):
        return True
    _to_recycle_bin(path)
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
    双开拦截靠它：第二个总控窗拿不到锁就激活既有窗口后退出。"""
    return f'Local\\{APP_NAME}-shell-{_dir_tag()}'


def is_shell_running():
    """总控窗是否在跑。"""
    return _held(shell_lock_name())


def hold_shell_lock():
    """总控窗进程启动时持有自己的存活锁：防止双开总控窗，锁由进程退出（含崩溃）时
    系统回收。已被别的总控窗持有返回 False。"""
    global _shell_lock
    if _shell_lock is not None or sys.platform != 'win32':
        return True
    _shell_lock = _mutex(shell_lock_name())
    return _shell_lock is not None


def release_shell_lock():
    """总控窗有序重启时主动释放壳锁，让即将拉起的新壳立即接管。"""
    global _shell_lock
    handle = _shell_lock
    _shell_lock = None
    if handle is not None and _kernel32 is not None:
        _kernel32.CloseHandle(handle)


def bind_shell_hooks(rename_checker):
    """总控窗注入钩子：判断「这次改名是不是壳内多开助手发起的」（运行时即时改名放行）。"""
    global _shell_hooks
    _shell_hooks = rename_checker


def _renamed_by_shell(instance_id):
    return _shell_hooks is not None and _shell_hooks(instance_id)


_instance_lock = None      # headless 单实例进程持有的实例锁（存活期间不放）


def hold_instance_lock(instance_id, wait=0):
    """headless 单实例进程启动时持有本实例的锁（存活期间不放，退出由系统回收）。

    总控窗内的嵌入运行时走 hold_embedded_instance_lock（按实例各持各的）。锁被占时
    最多等 wait 秒（「重启生效」先起新进程再退旧进程）；等不到返回 False。
    """
    global _instance_lock
    if _instance_lock is not None or sys.platform != 'win32':
        return True
    deadline = time.monotonic() + max(0.0, wait)
    while True:
        _instance_lock = _mutex(lock_name(instance_id))
        if _instance_lock is not None:
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.25)


def hold_embedded_instance_lock(instance_id, wait=0):
    """总控窗进程内的嵌入运行时持有本实例的锁：headless 进程（以及双开的总控窗）
    据此被拦住。持有表按实例分开，成功返回 True。"""
    if sys.platform != 'win32':
        return True
    if instance_id in _embedded_locks:
        return True
    deadline = time.monotonic() + max(0.0, wait)
    while True:
        handle = _mutex(lock_name(instance_id))
        if handle is not None:
            _embedded_locks[instance_id] = handle
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.25)


def release_embedded_instance_lock(instance_id):
    """嵌入运行时停止时放掉自己的锁（不依赖进程退出）。"""
    handle = _embedded_locks.pop(instance_id, None)
    if handle is not None and _kernel32 is not None:
        _kernel32.CloseHandle(handle)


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


# ---- 壳进程伪装（反检测：pythonw.exe → 中性名副本） ----

_ENTRY_NAMES = ('main.py', 'main_debug.py')   # 程序入口（正常启动 / 调试模式）


def _entry_script():
    """程序入口 main.py 的绝对路径：与本文件同仓的根目录（src 的上一级）下。"""
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), _ENTRY_NAMES[0])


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



