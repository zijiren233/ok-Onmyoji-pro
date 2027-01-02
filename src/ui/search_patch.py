"""任务页搜索框：任务名/分组/描述的子串与全拼/首字母模糊匹配。

搜索在当前 tab 的任务集内进行（叠加 tab 过滤，清空即恢复）；收藏置顶排序与
徽标由收藏补丁的过滤链自动叠加。拼音数据来自 src/ui/pinyin_data.py（静态表，
语料外的字退化为子串匹配）。
"""
from contextvars import ContextVar
import re

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QLineEdit

from ok import Logger

from src.ui.pinyin_data import PINYIN

logger = Logger.get_logger(__name__)

SEARCH_DEBOUNCE_MS = 250
_ASCII_ALNUM = re.compile(r'[0-9a-z]')

# 过滤调用链中传递当前 TasksPage 实例的搜索词，避免模块级状态在多实例间串台
_search_query_ctx = ContextVar('tasks_page_search_query', default='')
_keys_cache = {}


def _pinyin_keys(name):
    """(全拼连写小写, 首字母小写)；表外 ASCII 字符原样并入全拼与首字母。"""
    if not name:
        return ('', '')
    cached = _keys_cache.get(name)
    if cached is not None:
        return cached
    full, initial = [], []
    for ch in name:
        entry = PINYIN.get(ch)
        if entry:
            _primary, variants = entry
            full.append(variants)
            initial.append(_primary[0])
        else:
            low = ch.lower()
            full.append(low)
            if _ASCII_ALNUM.fullmatch(low):
                initial.append(low)
    keys = (''.join(full), ''.join(initial))
    if len(_keys_cache) > 4096:
        _keys_cache.clear()
    _keys_cache[name] = keys
    return keys


def search_match(task, query):
    """任务名 / 分组 / 描述的子串、全拼、首字母匹配（大小写与空格不敏感）。

    描述只参与子串与全拼（长文首字母易产生噪声命中）。
    """
    query = ''.join(query.split()).lower()
    if not query:
        return True
    name = getattr(task, 'name', None) or ''
    if query in name.lower().replace(' ', ''):
        return True
    full, initial = _pinyin_keys(name)
    if query in full or query in initial:
        return True
    group = getattr(task, 'group_name', None) or ''
    if group:
        if query in group.lower():
            return True
        g_full, g_initial = _pinyin_keys(group)
        if query in g_full or query in g_initial:
            return True
    description = getattr(task, 'description', None) or ''
    if description:
        if query in description.lower():
            return True
        d_full, _d_initial = _pinyin_keys(description)
        if query in d_full:
            return True
    return False


def install_search_patch():
    """给 TasksPage 顶栏加搜索框，并让 matches_filter 叠加搜索过滤。"""
    try:
        import ok.ui.qt.tasks.tasks_page as TP
    except Exception as e:  # 无 GUI 环境（如无头测试）无法接入，记录后跳过
        logger.warning(f'搜索补丁未安装：{e}')
        return

    page_cls = TP.TasksPage
    if getattr(page_cls, '_search_patched', False):
        return
    page_cls._search_patched = True

    previous_matches = TP.matches_filter   # 安装顺序在收藏补丁之后 → 其叠加版
    previous_apply_filter = page_cls._apply_filter  # 安装顺序在收藏补丁之后 → 含收藏重排

    def matches_filter_with_search(task, key, is_trigger):
        if not previous_matches(task, key, is_trigger):
            return False
        query = _search_query_ctx.get()
        if query:
            return search_match(task, query)
        return True

    def apply_filter_with_search(self):
        # 搜索词跟随本页实例（self._search_text），同进程多实例过滤互不串台
        token = _search_query_ctx.set(getattr(self, '_search_text', ''))
        try:
            previous_apply_filter(self)
        finally:
            _search_query_ctx.reset(token)

    TP.matches_filter = matches_filter_with_search

    original_init = page_cls.__init__

    def init_with_search(self, *args, **kwargs):
        self._search_text = ''
        original_init(self, *args, **kwargs)
        self._search_debounce = QTimer(self)
        self._search_debounce.setSingleShot(True)
        self._search_debounce.setInterval(SEARCH_DEBOUNCE_MS)
        self._search_debounce.timeout.connect(
            lambda: self.set_search_text(self.search_box.text()))

        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText('搜索任务（名称 / 拼音）')
        self.search_box.setClearButtonEnabled(True)
        self.search_box.setFixedWidth(200)
        self.search_box.textChanged.connect(lambda _t: self._search_debounce.start())
        self.search_box.returnPressed.connect(
            lambda: self.set_search_text(self.search_box.text()))
        top = self.layout().itemAt(0)
        if isinstance(top, QHBoxLayout):
            # 顶栏顺序：标题 | 过滤 tabs | 弹性 | 搜索框（elastic 之后靠右）
            top.addWidget(self.search_box, 0, Qt.AlignmentFlag.AlignVCenter)

    def set_search_text(self, text):
        text = (text or '').strip()
        if text == getattr(self, '_search_text', ''):
            return
        self._search_text = text
        self._apply_filter()

    page_cls.__init__ = init_with_search
    page_cls.set_search_text = set_search_text
    page_cls._apply_filter = apply_filter_with_search
