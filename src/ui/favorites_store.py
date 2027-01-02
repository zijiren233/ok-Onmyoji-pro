"""按实例保存和读取任务收藏。"""
import os

from ok import Logger
from ok.util.file import read_json_file
from src.config_store import write_json_atomic

logger = Logger.get_logger(__name__)

FAVORITE_KEY = 'favorite'
try:
    from src.tasks.VerifyTasks import VERIFY_GROUP   # 验证分组名与后端同源
except Exception:                                     # 框架环境未就绪时兜底
    VERIFY_GROUP = '验证'

# 按文件路径索引的读缓存：同进程多实例各自维护自己的收藏缓存，互不挤兑
_fav_cache = {}  # normpath -> {'mtime': mtime_ns, 'set': frozenset}


def _favorites_path(config_folder=None):
    """收藏文件按实例配置目录分放（多开 configs/instance_N 不串）。"""
    if config_folder:
        folder = config_folder
    else:
        try:
            from ok.util.config import Config
            folder = Config.config_folder or 'configs'
        except Exception:
            folder = 'configs'
    return os.path.join(folder, 'task_favorites.json')


def _task_config_folder(task):
    """从任务所属实例的 executor 取配置目录；未挂载 executor 时回退默认目录。"""
    executor = getattr(task, 'executor', None)
    return getattr(executor, 'config_folder', None) if executor is not None else None


def load_favorites(config_folder=None):
    """读取收藏集合（按文件 mtime 缓存——过滤每行都会调用，避免反复读磁盘）。"""
    path = _favorites_path(config_folder)
    cache_key = os.path.normpath(path)
    try:
        mtime = os.stat(path).st_mtime_ns
    except OSError:
        mtime = None
    cached = _fav_cache.get(cache_key)
    if cached is not None and cached['mtime'] == mtime:
        return cached['set']
    try:
        data = read_json_file(path) if mtime is not None else None
    except UnicodeDecodeError:
        data = None
    names = data.get('favorites') if isinstance(data, dict) else None
    if not isinstance(names, list):
        names = []
    favorites = frozenset(name for name in names if isinstance(name, str) and name)
    _fav_cache[cache_key] = {'mtime': mtime, 'set': favorites}
    return favorites


def save_favorites(favorites, config_folder=None):
    path = _favorites_path(config_folder)
    write_json_atomic(path, {'favorites': sorted(favorites)})
    _fav_cache.pop(os.path.normpath(path), None)


def is_favorite(task, config_folder=None):
    folder = config_folder or _task_config_folder(task)
    return bool(task is not None and getattr(task, 'name', None) in load_favorites(folder))


def toggle_favorite(task, config_folder=None):
    if task is None:
        return False
    name = getattr(task, 'name', None)
    if not name:
        return False
    folder = config_folder or _task_config_folder(task)
    favorites = set(load_favorites(folder))
    if name in favorites:
        favorites.discard(name)
        added = False
    else:
        favorites.add(name)
        added = True
    save_favorites(favorites, folder)
    logger.info(f'任务收藏已{"添加" if added else "移除"}：{name}（共 {len(favorites)} 个）')
    return added


def _countable(task, favorites=None, config_folder=None):
    """该任务是否参与收藏 tab / 置顶排序（验证任务只在「验证」tab，永不进收藏）。"""
    if getattr(task, 'group_name', None) == VERIFY_GROUP:
        return False
    if favorites is None:
        folder = config_folder or _task_config_folder(task)
        favorites = load_favorites(folder)
    return getattr(task, 'name', None) in favorites
