"""任务页、计划任务与备份共用的配置档案。

普通档案保存在 task_profiles/<任务名>/<档案名>.json，应用时逐项写回任务配置。
「一键多任务」直接使用 batch.json 中的批次，应用档案即选择对应批次。
"""

import os
import re
from pathlib import PureWindowsPath

from ok import Logger
from ok.util.file import read_json_file

from src.config_store import BONDLING_TASK_NAME, migrate_bondling_summon, write_json_atomic
from src.tasks import abyss_order

logger = Logger.get_logger(__name__)

# 档案名允许的字符：中文/字母/数字/空格/_-()（防路径穿越，如 "..\\"）
_PROFILE_NAME_RE = re.compile(r'^[\w\-\(\) ]{1,40}$', re.UNICODE)


def valid_display_name(name):
    return isinstance(name, str) and bool(_PROFILE_NAME_RE.fullmatch(name.strip()))


def valid_profile_name(name):
    return valid_display_name(name) and not PureWindowsPath(f'{name.strip()}.json').is_reserved()


def profiles_root(config_folder='configs'):
    return os.path.join(config_folder, 'task_profiles')


def task_profiles_dir(task_name, config_folder='configs'):
    """档案目录名 = 清洗后的任务显示名（统一在此清洗，调用方一律传原始显示名）。

    名字里可能有路径非法字符（个别验证项名带 `/`），清洗防止拼出多级目录；
    所有读写都经过这里，GUI/引擎/备份不会因各自清洗口径不同而互看不到。
    """
    safe = re.sub(r'[\\/:*?"<>|\x00-\x1f]', '_', task_name)
    if not safe or safe.endswith((' ', '.')) or PureWindowsPath(safe).is_reserved():
        raise ValueError('任务档案目录名无效')
    return os.path.join(profiles_root(config_folder), safe)


class ConfigProfiles:
    """一个任务的命名配置档案集合（纯数据层，无 GUI 依赖）。

    ``task_key`` 优先用任务的显示名（self.name，与 configs/<name>.json 一致），
    传类名时调用方自行决定；两套 key 不能混用，否则档案会存到两个目录。
    """

    def __init__(self, task_key, config_folder='configs'):
        self.task_key = task_key
        self.config_folder = config_folder
        self.dir = task_profiles_dir(task_key, config_folder)

    def list(self):
        """返回全部档案名（按修改时间倒序，最近用过的在前）。"""
        if not os.path.isdir(self.dir):
            return []
        names = []
        for fn in os.listdir(self.dir):
            if fn.endswith('.json'):
                path = os.path.join(self.dir, fn)
                try:
                    mtime = os.path.getmtime(path)
                except OSError:
                    mtime = 0
                names.append((mtime, fn[:-5]))
        names.sort(reverse=True)
        return [n for _, n in names]

    def _path(self, name):
        return os.path.join(self.dir, f'{name}.json')

    def existing_name(self, name):
        """返回已有档案的实际拼写，按当前平台的文件名规则比较。"""
        if not isinstance(name, str):
            return None
        key = os.path.normcase(name)
        return next((n for n in self.list() if os.path.normcase(n) == key), None)

    def save(self, name, config, user_keys=None):
        """保存指定用户配置键。默认保存当前配置中的全部用户键。"""
        if not valid_profile_name(name):
            raise ValueError(f'档案名不合法：{name!r}（允许中文/字母/数字/空格/_-()，≤40 字符）')
        keys = user_keys if user_keys is not None else config
        data = {k: config.get(k) for k in keys if not str(k).startswith('_')}
        if self.task_key == BONDLING_TASK_NAME:
            migrate_bondling_summon(data)
        count = len(data)
        if self.task_key == abyss_order.TASK_NAME:
            data[abyss_order.ORDER_VERSION] = 1
        write_json_atomic(self._path(name.strip()), data)
        logger.info(f'配置档案已保存：{self.task_key} / {name.strip()}（{count} 项）')

    def load(self, name):
        """读取一份档案，返回 dict；文件不存在/损坏/不是 JSON 对象返回 None。"""
        if not isinstance(name, str):
            return None
        name = name.strip()
        try:
            data = read_json_file(self._path(name)) if valid_profile_name(name) else None
        except (OSError, UnicodeError):
            data = None
        if data is not None and not isinstance(data, dict):
            logger.warning(f'配置档案内容不是 JSON 对象：{self.task_key} / {name}')
            data = None
        if data is None:
            logger.warning(f'配置档案读取失败：{self.task_key} / {name}')
        elif self.task_key == BONDLING_TASK_NAME:
            migrate_bondling_summon(data)
        elif self.task_key == abyss_order.TASK_NAME:
            abyss_order.migrate_orders(data)
            abyss_order.repair_order_types(data, logger.warning)
        return {k: v for k, v in data.items() if not k.startswith('_')} if data is not None else None

    def delete(self, name):
        if not isinstance(name, str):
            return False
        name = name.strip()
        path = self._path(name)
        if not (valid_profile_name(name) and os.path.exists(path)):
            return False
        try:
            os.remove(path)
        except OSError as e:
            logger.warning(f'配置档案删除失败：{self.task_key} / {name}: {e}')
            return False
        logger.info(f'配置档案已删除：{self.task_key} / {name}')
        return True

    def rename(self, old, new):
        if not (isinstance(old, str) and isinstance(new, str)):
            return False
        old, new = old.strip(), new.strip()
        if not (valid_profile_name(old) and valid_profile_name(new)):
            return False
        old_path, new_path = self._path(old), self._path(new)
        if not os.path.exists(old_path) or os.path.exists(new_path):
            return False
        os.rename(old_path, new_path)
        return True

    def apply(self, name, config, default_config=None):
        """把档案逐键写回 config（走 __setitem__ 校验+自动落盘）。

        返回 (applied_keys, skipped_keys)：档案里的未知键跳过（任务改版后
        旧档案兼容）；validator 拒绝的键框架 ``__setitem__`` 静默不写——
        所以写完要回读比对，真正生效才算 applied。
        """
        data = self.load(name)
        if data is None:
            return [], []
        # 迁移旧档案中的任务名键、列表项与字符串值，防止旧名或已移除任务名写回配置
        from src.globals import migrate_legacy_task_names
        data = migrate_legacy_task_names(data)
        applied, skipped = [], []
        for key, value in data.items():
            if default_config is not None and key not in default_config:
                skipped.append(key)
                continue
            if default_config is not None:
                default = default_config[key]
                if (value is None and default is not None) or isinstance(default, bool) != isinstance(value, bool):
                    skipped.append(key)
                    continue
            try:
                config[key] = value
                if config.get(key) == value:
                    applied.append(key)
                else:
                    logger.warning(f'应用配置档案键被 validator 拒绝：{self.task_key} / {key}')
                    skipped.append(key)
            except Exception as e:
                logger.warning(f'应用配置档案键失败：{self.task_key} / {key}: {e}')
                skipped.append(key)
        logger.info(f'配置档案已应用：{self.task_key} / {name.strip()}'
                    f'（生效 {len(applied)}，跳过 {len(skipped)}）')
        return applied, skipped


class BatchProfiles:
    """「一键多任务」的档案后端：档案名 = 批次名，批次内容即档案内容。

    与 ConfigProfiles 同一套方法语义（list/save/load/delete/rename/apply），
    数据读写全部经 src/batch_model 落在 batch.json——批次是唯一存储，档案
    只是同一份数据在设置系统里的名字。apply 语义 = 选中该批次（写运行选择键
    ``_batch_id``/``_batch``，引擎按此解析要跑哪套）；save 语义 = 把当前批次
    复制为档案名对应的批次（同名覆盖内容，GUI 覆盖确认在调用方完成）。
    """

    def __init__(self, config_folder='configs', bootstrap=True):
        self.task_key = '一键多任务'
        self.config_folder = config_folder
        self.bootstrap = bootstrap     # False=纯读路径：文件缺失不引导落盘

    def _bm(self):
        from src import batch_model as bm
        return bm

    def _data(self):
        return self._bm().load_batches(config_folder=self.config_folder, bootstrap=self.bootstrap)

    def list(self):
        """全部批次名（batch.json 里的存储顺序，与「一键多任务」页一致）。"""
        return [b['name'] for b in self._data()['batches']]

    def existing_name(self, name):
        return name if name in self.list() else None

    def load(self, name):
        """读取批次内容 → ``{'items': [...]}``；名为空或批次不存在返回 None。"""
        name = str(name or '').strip()
        if not name:
            return None
        batch = self._bm().get_batch_by_name(name, self._data())
        return {'items': [dict(i) for i in batch['items']]} if batch else None

    def _source_items(self, config):
        """save 的复制来源：批次数据 dict（含 items）直接用；任务配置则按
        运行选择键（_batch_id → _batch）解析出当前选中批次。"""
        if isinstance(config, dict) and isinstance(config.get('items'), list):
            items = config['items']
            if not all(isinstance(i, dict) for i in items):
                raise ValueError('批次项格式不合法（含非对象元素）')
            return [dict(i) for i in items]
        if not isinstance(config, dict):
            return None
        data = self._data()
        batch = None
        batch_id = str(config.get('_batch_id') or '').strip()
        if batch_id:
            batch = self._bm().get_batch(batch_id, data)
        if batch is None:
            name = str(config.get('_batch') or '').strip()
            if name:
                batch = self._bm().get_batch_by_name(name, data)
        return [dict(i) for i in batch['items']] if batch else None

    def save(self, name, config, user_keys=None):
        """把当前批次复制为档案名对应的批次（同名覆盖内容）。user_keys 与键值
        档案共用签名，此处忽略——批次内容不接受键级筛选。"""
        name = str(name or '').strip()
        bm = self._bm()
        if not bm.valid_batch_name(name):
            raise ValueError(f'批次名不合法：{name!r}（非空且 ≤40 字符）')
        source = self._source_items(config)
        if source is None:
            raise ValueError('当前未选中批次：先在档案条点「应用」选中一套，或在「一键多任务」页运行一次，再保存')
        data = self._data()
        # 同名批次可能不止一个（历史数据）：带 _batch_id 时优先精确覆写当前选中的那个
        target = bm.get_batch_by_name(name, data)
        batch_id = str(config.get('_batch_id') or '').strip() if isinstance(config, dict) else ''
        if target is not None and batch_id and target['id'] != batch_id:
            same = bm.get_batch(batch_id, data)
            if same is not None and same['name'] == name:
                target = same
        if target is not None:
            bm.set_items(target['id'], source, config_folder=self.config_folder)
        else:
            bm.add_batch(name, source, config_folder=self.config_folder)
        logger.info(f'配置档案已保存：{self.task_key} / {name}（{len(source)} 项）')

    def delete(self, name):
        name = str(name or '').strip()
        batch = self._bm().get_batch_by_name(name, self._data()) if name else None
        if batch is None:
            return False
        self._bm().delete_batch(batch['id'], config_folder=self.config_folder)
        logger.info(f'配置档案已删除：{self.task_key} / {name}')
        return True

    def rename(self, old, new):
        old, new = str(old or '').strip(), str(new or '').strip()
        if not old or not self._bm().valid_batch_name(new):
            return False
        data = self._data()
        batch = self._bm().get_batch_by_name(old, data)
        if batch is None or self._bm().get_batch_by_name(new, data) is not None:
            return False
        self._bm().rename_batch(batch['id'], new, config_folder=self.config_folder)
        return True

    def apply(self, name, config, default_config=None):
        """选中该批次：写 ``_batch_id``/``_batch``（走 ``Config.__setitem__`` 校验+落盘）。

        返回 (applied_keys, skipped_keys)，键级判定与 ConfigProfiles.apply 一致
        （键不在 default_config 或写后被 validator 拒绝都算 skipped）。
        """
        name = str(name or '').strip()
        batch = self._bm().get_batch_by_name(name, self._data()) if name else None
        if batch is None:
            return [], []
        applied, skipped = [], []
        for key, value in (('_batch_id', batch['id']), ('_batch', batch['name'])):
            if default_config is not None and key not in default_config:
                skipped.append(key)
                continue
            try:
                config[key] = value
                if config.get(key) == value:
                    applied.append(key)
                else:
                    logger.warning(f'应用配置档案键被 validator 拒绝：{self.task_key} / {key}')
                    skipped.append(key)
            except Exception as e:
                logger.warning(f'应用配置档案键失败：{self.task_key} / {key}: {e}')
                skipped.append(key)
        logger.info(f'配置档案已应用：{self.task_key} / {name.strip()}'
                    f'（生效 {len(applied)}，跳过 {len(skipped)}）')
        return applied, skipped


def is_batch_profile_task(task_name):
    """该任务的档案是否=批次（唯一检查点：任务类声明 PROFILES_FROM_BATCHES）。"""
    from src.globals import TASK_MAP
    cls = TASK_MAP.get(str(task_name or '').strip())
    return cls is not None and getattr(cls, 'PROFILES_FROM_BATCHES', False)


def profile_store(task_name, config_folder=None, bootstrap=True):
    """按任务返回档案集合：批次任务（PROFILES_FROM_BATCHES）档案=批次，其余=文件档案。

    任务页档案条 / 调度行 / 批次项校验 / 验证项 / 配置备份等所有消费方统一从
    这里取档案集合；两种后端实现同一套接口，消费方多态使用，不感知任务类型。
    bootstrap=False 供纯读路径（备份导出/依赖校验/只读验证项）：文件缺失不引导落盘。
    """
    from ok.util.config import Config
    name = str(task_name or '').strip()
    folder = config_folder or Config.config_folder or 'configs'
    if is_batch_profile_task(name):
        return BatchProfiles(folder, bootstrap=bootstrap)
    return ConfigProfiles(name, folder)
