"""日志显示增强补丁（由 src/bootstrap 安装），包含三部分：

1. 左侧日志页指向实例日志文件：多开日志分离把各实例日志写到
   logs/{instance}/ok-script.log（含 1 号实例），而框架 LogPage 默认还盯着
   logs/ok-script.log，导致日志页空白。补丁从页面所属 app/executor 取
   instance_id 绑定本实例日志文件（找不到 executor 时回退旧逻辑）。

2. 任务日志按等级保留历史：框架的 log_info/log_warning/log_error 只把最后
   一条写进任务详情的 Log/Warning/Error 三行。补丁给每个任务实例加按等级的
   滚动缓冲（各保留 HISTORY_LIMIT 条，带 [HH:MM:SS] 时间戳，最新在后），
   信息页显示最近几条，悬停 tooltip 可看全文。

3. 信息页行高自适应内容：框架把信息渲染进固定 40px 行高的表格，多行日志
   历史只能露出约两行。补丁在每次填充后按值文本行数重设行高，上限随字体
   缩放，大 DPI 下历史也不截断。
"""

import time
from collections import deque
from pathlib import Path

from ok import Logger

logger = Logger.get_logger(__name__)

# 每个等级（Log/Warning/Error）的任务日志保留条数
HISTORY_LIMIT = 10


def instance_log_file(instance_id=None):
    """指定实例（或当前进程默认实例）的 ok-script.log 路径。"""
    if instance_id is None:
        try:
            from src.config import _get_instance_id
            iid = _get_instance_id()
        except Exception:
            iid = 1
    else:
        iid = instance_id
    return Path.cwd() / 'logs' / str(iid) / 'ok-script.log'


def _log_file_from_context(self, app=None):
    """从页面所属 app/executor 取 instance_id 拼日志路径；找不到 executor 时返回 None 回退旧逻辑。"""
    candidates = []
    if app is not None:
        app_og = getattr(app, 'og', None)
        if app_og is not None:
            candidates.append(getattr(app_og, 'executor', None))
        candidates.append(getattr(app, 'executor', None))
        candidates.append(getattr(app, 'task_executor', None))
    candidates.append(getattr(self, 'executor', None))
    page_og = getattr(self, 'og', None)
    if page_og is not None:
        candidates.append(getattr(page_og, 'executor', None))
    for executor in candidates:
        if executor is None:
            continue
        cfg = getattr(executor, 'config', None)
        if cfg is not None and hasattr(cfg, 'get'):
            iid = cfg.get('instance_id')
            if iid is not None:
                return instance_log_file(iid)
    return None


def install_log_page_patch():
    """LogPage 默认打开当前实例的日志文件（修复左侧日志页空白）。"""
    try:
        from ok.ui.qt.shell.log_page import LogPage
    except Exception as e:  # 无 GUI 环境（如无头测试）无法接入，记录后跳过
        logger.warning(f'LogPage 补丁未安装：{e}')
        return
    if getattr(LogPage, '_instance_log_patched', False):
        return
    LogPage._instance_log_patched = True
    original_init = LogPage.__init__

    def init_with_instance_log(self, log_file=None, parent=None, *args, **kwargs):
        app = args[0] if args else kwargs.get('app')
        if log_file is None:
            # 优先从所属 app/executor 取本实例日志路径（同进程多实例各自看各自日志），找不到再回退旧逻辑
            log_file = _log_file_from_context(self, app=app) or instance_log_file()
        original_init(self, log_file, parent, *args, **kwargs)

    LogPage.__init__ = init_with_instance_log
    logger.info('LogPage 已指向实例日志文件（logs/{instance}/ok-script.log）')


def install_task_log_history():
    """任务详情的 Log/Warning/Error 保留按等级的滚动历史，不再只显示最后一条。"""
    try:
        from ok.task.task import BaseTask
    except Exception as e:
        logger.warning(f'任务日志历史补丁未安装：{e}')
        return
    if getattr(BaseTask, '_log_history_patched', False):
        return
    BaseTask._log_history_patched = True

    def wrap(level_key, original):
        def logged(self, message, *args, **kwargs):
            original(self, message, *args, **kwargs)
            try:
                # 读框架写回的条目：log_error 会把 exception 文本并进 info[key]，
                # 只拿 message 会把异常详情从信息页挤掉
                entry = str(self.info.get(level_key, message))
                entry = f"[{time.strftime('%H:%M:%S')}] {entry}"
                rings = getattr(self, '_log_history', None)
                if rings is None:
                    rings = {}
                    self._log_history = rings
                ring = rings.setdefault(level_key, deque(maxlen=HISTORY_LIMIT))
                ring.append(entry)
                # 直接写 self.info 而不走 info_set：框架 info_set 只对 Log/Error
                # 跳过写文件日志，Warning 的多行历史会整段打进 ok-script.log 刷屏
                self.info[level_key] = '\n'.join(ring)
            except Exception as e:  # 信息页更新失败不影响日志主流程
                logger.warning(f'任务日志历史更新失败：{e}')
        return logged

    BaseTask.log_info = wrap('Log', BaseTask.log_info)
    BaseTask.log_warning = wrap('Warning', BaseTask.log_warning)
    BaseTask.log_error = wrap('Error', BaseTask.log_error)

    # 任务每轮 enable() 会调 info_clear() 清信息页，滚动缓冲跟着清——
    # 否则新轮次的第一条日志会把上一轮的 Warning/Error 复活到信息页
    _original_info_clear = BaseTask.info_clear

    def info_clear_with_history(self):
        rings = getattr(self, '_log_history', None)
        if rings is not None:
            rings.clear()
        return _original_info_clear(self)

    BaseTask.info_clear = info_clear_with_history
    logger.info(f'任务日志历史已启用（Log/Warning/Error 各 {HISTORY_LIMIT} 条，带时间戳）')


def install_info_row_resize():
    """任务详情信息页行高自适应内容，多行日志历史完整显示，失败不影响原渲染。"""
    try:
        from ok.ui.qt.tasks.tasks_page import TaskDetail
    except Exception as e:  # 无 GUI 环境（如无头测试）无法接入，记录后跳过
        logger.warning(f'信息页行高补丁未安装：{e}')
        return
    if getattr(TaskDetail, '_info_row_resize_patched', False):
        return
    TaskDetail._info_row_resize_patched = True
    original_fill = TaskDetail._fill_info

    def fill_info_with_row_resize(self):
        original_fill(self)
        try:
            table = self.info_table
            default_h = table.verticalHeader().defaultSectionSize()
            line_h = table.fontMetrics().height() + 2
            # 上限随字体缩放（约 11 行容量），固定像素在大 DPI 下会截断历史
            cap_h = 11 * line_h + 10
            for row in range(table.rowCount()):
                item = table.item(row, 1)
                if item is None:
                    continue
                lines = item.text().count('\n') + 1
                # 单行也要复位回默认行高：resizeSection 按行索引缓存，
                # 切换任务后同一行变成单行值时不复位会残留旧的多行行高
                h = default_h if lines <= 1 else max(default_h, min(lines * line_h + 10, cap_h))
                if table.verticalHeader().sectionSize(row) != h:
                    table.verticalHeader().resizeSection(row, h)
        except Exception as e:
            logger.warning(f'信息页行高调整失败：{e}')

    TaskDetail._fill_info = fill_info_with_row_resize
    logger.info('任务详情信息页行高已自适应内容（多行日志完整显示）')


def install_log_patches():
    """聚合入口：依次安装全部日志相关补丁。"""
    install_log_page_patch()
    install_task_log_history()
    install_info_row_resize()
