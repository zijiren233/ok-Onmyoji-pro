"""任务详情的收藏按钮、收藏分组和列表置顶。"""

from PySide6.QtCore import QCoreApplication, Qt

from ok import Logger

from src.ui.favorites_store import (FAVORITE_KEY, VERIFY_GROUP, _countable,
                                    is_favorite, load_favorites, toggle_favorite)

logger = Logger.get_logger(__name__)

KIND_ALL = 'all'
KIND_ONETIME = 'onetime'
KIND_TRIGGER = 'trigger'


def _task_folder(task):
    """从任务所属 executor 取实例配置目录；未挂载时返回 None 回退默认。"""
    executor = getattr(task, 'executor', None)
    return getattr(executor, 'config_folder', None) if executor is not None else None


def _page_folder(page):
    """从 TasksPage 所属实例取配置目录；无则回退首个任务的 executor 目录。"""
    page_og = getattr(page, 'og', None)
    executor = getattr(page_og, 'executor', None) if page_og is not None else None
    folder = getattr(executor, 'config_folder', None) if executor is not None else None
    if folder:
        return folder
    tasks = getattr(page, 'onetime_tasks', None) or getattr(page, 'trigger_tasks', None) or ()
    for task in tasks:
        folder = _task_folder(task)
        if folder:
            return folder
    return None


def _reorder_rows(section, favorites):
    """移动现有收藏行，保留可见性和两组各自的顺序。"""
    if not favorites:
        return
    pinned, others = [], []
    for row in section.rows:
        if _countable(row.task, favorites):
            pinned.append(row)
        else:
            others.append(row)
    if section.rows[:len(pinned)] == pinned:
        return
    section.rows = pinned + others
    for i, row in enumerate(pinned):
        section.rows_layout.removeWidget(row)
        section.rows_layout.insertWidget(i, row)


def install_favorite_patch():
    """把收藏心标接进 TaskDetail 标题行，并让列表把收藏任务置顶。"""
    try:
        import ok.ui.qt.tasks.tasks_page as TP
        from ok.ui.qt.kit.buttons import Button
        from ok.ui.qt.tasks.tasks_page import TaskDetail, TasksPage
    except Exception as e:  # 无 GUI 环境（如无头测试）无法接入，记录后跳过
        logger.warning(f'收藏补丁未安装：{e}')
        return

    if getattr(TaskDetail, '_favorite_patched', False):
        return
    TaskDetail._favorite_patched = True

    original_show_task = TaskDetail.show_task

    def show_task_with_favorite(self, task, is_trigger):
        original_show_task(self, task, is_trigger)
        star = getattr(self, 'favorite_button', None)
        if star is None:
            from ok.ui.qt.kit.theme import set_style_property as _ssp
            star = Button('', 'heart', 'subtle', 'small')
            star._ssp = _ssp
            self.favorite_button = star
            star.clicked.connect(lambda: self._toggle_favorite())
            header = self.card.layout().itemAt(0)
            if header is not None:  # header 是 QHBoxLayout
                header.addWidget(star, 0, Qt.AlignmentFlag.AlignVCenter)
        if task is not None and getattr(task, 'group_name', None) != VERIFY_GROUP:
            # 验证任务不显示收藏心标：收藏体系（计数/置顶/列表徽标）都排除验证任务，
            # 显示一个点了没任何效果的心标只会误导
            star.setVisible(True)
            self._sync_favorite_icon()
        else:
            star.setVisible(False)

    def _toggle_favorite(self):
        toggle_favorite(self.task, config_folder=_task_folder(self.task))
        self._sync_favorite_icon()
        # 轻量刷新左侧列表（向上找宿主 TasksPage）：refresh_tasks 会全量重建
        # ~120 行 Qt 控件树，是点击收藏卡顿数秒的根因
        parent = self.parent()
        while parent is not None and not isinstance(parent, TasksPage):
            parent = parent.parent()
        if parent is not None:
            parent.refresh_favorite_state()

    def _sync_favorite_icon(self):
        star = self.favorite_button
        fav = is_favorite(self.task, config_folder=_task_folder(self.task))
        star.set_variant('primary' if fav else 'subtle')
        star.set_icon('heart')
        star.setToolTip('取消收藏' if fav else '收藏任务（置顶显示）')
        star._ssp(star, 'favorite', fav)

    TaskDetail.show_task = show_task_with_favorite
    TaskDetail._toggle_favorite = _toggle_favorite
    TaskDetail._sync_favorite_icon = _sync_favorite_icon

    if getattr(TasksPage, '_favorite_patched', False):
        return
    TasksPage._favorite_patched = True

    # 行内收藏标记：TaskRow 构建时放一颗小爱心 Pill（♥，accent 色），
    # 放在末尾的 run 按钮 / 开关之前；显隐由 refresh() 统一同步
    original_row_init = TP.TaskRow.__init__
    original_task_row_refresh = TP.TaskRow.refresh

    def row_init_with_badge(self, task, is_trigger, parent=None):
        original_row_init(self, task, is_trigger, parent)
        badge = TP.Pill('♥', 'accent')
        badge.setToolTip('已收藏')
        badge.hide()
        self.favorite_badge = badge
        layout = self.layout()
        layout.insertWidget(layout.count() - 1, badge, 0, Qt.AlignmentFlag.AlignVCenter)
        badge.setVisible(_countable(task, config_folder=_task_folder(task)))

    def task_row_refresh_with_badge(self, favorites=None):
        original_task_row_refresh(self)
        badge = getattr(self, 'favorite_badge', None)
        if badge is not None:
            # favorites 由调用方整页读一次传入（秒级 tick 传；事件驱动的单次刷新就地读）
            if favorites is None:
                favorites = load_favorites(_task_folder(self.task))
            badge.setVisible(_countable(self.task, favorites=favorites))

    TP.TaskRow.__init__ = row_init_with_badge
    TP.TaskRow.refresh = task_row_refresh_with_badge

    original_refresh_tasks = TasksPage.refresh_tasks
    original_make_row = TasksPage._make_row
    original_matches_filter = TP.matches_filter
    original_build_filters = TasksPage._build_filters
    original_apply_filter = TasksPage._apply_filter

    def make_row_with_reuse(self, task, is_trigger):
        """复用上一轮的同任务行：task_list_updated 每次触发都全量重建 ~120 行
        控件树（deleteLater+新建），是任务页各种卡顿的根因。复用行不走
        picked 重连（已连接），refresh 同步状态与收藏徽标。"""
        row = getattr(self, '_stale_rows', {}).get(task)
        if row is not None and row.is_trigger == is_trigger:
            row.refresh()
            self.rows[task] = row
            return row
        return original_make_row(self, task, is_trigger)

    def set_rows_keep_alive(self, rows):
        """set_rows 的保活版：仍被新列表引用的行不 deleteLater，仅从布局摘除后
        按新顺序放回（配合 make_row 复用）。"""
        keep = set(map(id, rows))
        for row in self.rows:
            if id(row) not in keep:
                self.rows_layout.removeWidget(row)
                row.setParent(None)
                row.deleteLater()
        self.rows = list(rows)
        for row in self.rows:
            self.rows_layout.insertWidget(self.rows_layout.count() - 1, row)
        self.shown = len(self.rows)
        self.count_label.setText(str(len(self.rows)))

    TasksPage._make_row = make_row_with_reuse
    TP.TaskSection.set_rows = set_rows_keep_alive

    def apply_filter_with_reorder(self):
        """每次过滤应用后都重排一次：收藏永远在各分区最上面，
        不依赖 refresh_tasks 是否被再次触发（覆盖重启后只走过滤的场景）。"""
        original_apply_filter(self)
        favorites = load_favorites(_page_folder(self))
        for section in (self.onetime_section, self.trigger_section):
            _reorder_rows(section, favorites)

    def refresh_tasks_with_favorites(self):
        # 框架 refresh_tasks 在收藏重排「之前」就把默认选中指到原始任务表第一个
        # （=非收藏的第一个）；fresh 标记「本次是框架默认选中」，重排后改指显示顺序
        # 第一行（收藏置顶后的最顶部）。仅全新会话生效，绝不覆盖用户已点的选择。
        self._stale_rows = dict(self.rows)   # 供 make_row 复用上一轮的行
        fresh = self.selected_task is None
        original_refresh_tasks(self)
        favorites = load_favorites(_page_folder(self))
        if fresh:
            first = None
            for section in (self.onetime_section, self.trigger_section):
                first = next((row for row in section.rows if not row.isHidden()), None)
                if first is not None:
                    break
            if first is not None and self.selected_task is not first.task:
                self.select_task(first.task, scroll_to=False)
        # 收藏 tab 角标数（验证任务不计入）；首次出现收藏时自动切到收藏 tab
        tasks = self.onetime_tasks + self.trigger_tasks
        n_fav = len([t for t in tasks if _countable(t, favorites)])
        if n_fav and FAVORITE_KEY in self.filter_tabs.keys():
            self.filter_tabs.set_count(FAVORITE_KEY, n_fav)
            saved = self.state.get('filter')
            if saved == FAVORITE_KEY and self.filter_tabs.current_key() != FAVORITE_KEY:
                self.set_filter(FAVORITE_KEY)
            elif saved in (None, '') and self.filter_tabs.current_key() == KIND_ALL:
                # 会话内首次构建（用户从未点过任何 tab）→ 默认展示收藏
                self.set_filter(FAVORITE_KEY)
        elif not n_fav and FAVORITE_KEY in self.filter_tabs.keys():
            # 收藏清空后隐藏 tab 并清角标（TabStrip 无移除 API，用隐藏实现）；
            # 正停在收藏页则切回 All，避免停留在一个空列表页
            self.filter_tabs.set_count(FAVORITE_KEY, 0)
            item = self.filter_tabs.item(FAVORITE_KEY)
            if item is not None:
                item.setVisible(False)
            if self.filter_tabs.current_key() == FAVORITE_KEY:
                self.set_filter(KIND_ALL)

    def matches_filter_with_fav(task, key, is_trigger):
        if key == FAVORITE_KEY:
            return _countable(task, config_folder=_task_folder(task))
        # 验证任务只在「验证」分组 tab 出现，不进 All/按需/触发
        if key in (KIND_ALL, KIND_ONETIME, KIND_TRIGGER) and getattr(task, 'group_name', None) == VERIFY_GROUP:
            return False
        return original_matches_filter(task, key, is_trigger)

    def build_filters_with_fav(self):
        original_build_filters(self)
        # 在「All」之后插入收藏 tab（有收藏才显示；其余分组 tab 保持在后面）
        favorites = load_favorites(_page_folder(self))
        tasks = self.onetime_tasks + self.trigger_tasks
        n_fav = len([t for t in tasks if _countable(t, favorites)])
        if n_fav and FAVORITE_KEY not in self.filter_tabs.keys():
            self.filter_tabs.add_tab(FAVORITE_KEY, _app_tr_fav(self), n_fav, 'heart')
            _move_tab_after_all(self.filter_tabs)
        elif n_fav:
            self.filter_tabs.set_count(FAVORITE_KEY, n_fav)
            # 收藏重新出现时恢复可见（清空后曾被隐藏）
            item = self.filter_tabs.item(FAVORITE_KEY)
            if item is not None:
                item.setVisible(True)
        # 修正 tab 计数：验证任务只进「验证」分组，不进 All/按需/触发
        for key in (KIND_ALL, KIND_ONETIME, KIND_TRIGGER):
            if key not in self.filter_tabs.keys():
                continue
            if key == KIND_ALL:
                count = len(tasks) - len([t for t in tasks if getattr(t, 'group_name', None) == VERIFY_GROUP])
            elif key == KIND_ONETIME:
                count = len([t for t in self.onetime_tasks if getattr(t, 'group_name', None) != VERIFY_GROUP])
            else:
                count = len([t for t in self.trigger_tasks if getattr(t, 'group_name', None) != VERIFY_GROUP])
            self.filter_tabs.set_count(key, count)

    def _app_tr_fav(page=None):
        # 优先走本页所属实例的 app.tr（不读全局 og），无则回退 Qt 翻译
        page_og = getattr(page, 'og', None)
        candidates = (getattr(page, '_app', None),
                      getattr(page_og, 'app', None) if page_og is not None else None)
        for app in candidates:
            if app is not None and hasattr(app, 'tr'):
                try:
                    return app.tr('收藏') or '收藏'
                except Exception:
                    pass
        try:
            return QCoreApplication.translate('app', '收藏') or '收藏'
        except Exception:
            return '收藏'

    def _move_tab_after_all(filter_tabs):
        """把收藏 tab 的 widget 在布局里挪到 All tab 右侧（TabStrip 无 insert API）。"""
        layout = filter_tabs.layout()
        all_item = filter_tabs.item(KIND_ALL)
        fav_item = filter_tabs.item(FAVORITE_KEY)
        if all_item is None or fav_item is None:
            return
        idx_all = layout.indexOf(all_item)
        layout.removeWidget(fav_item)
        layout.insertWidget(idx_all + 1, fav_item)

    TasksPage.refresh_tasks = refresh_tasks_with_favorites
    TP.matches_filter = matches_filter_with_fav
    TasksPage._build_filters = build_filters_with_fav
    TasksPage._apply_filter = apply_filter_with_reorder

    def refresh_favorite_state(self):
        """收藏切换后的轻量刷新：只重排现有行、同步徽标与收藏角标，不重建行
        （refresh_tasks 全量重建控件树是收藏点击卡顿的根因）。首次出现收藏
        需要新建收藏 tab 时才走一次完整刷新。"""
        favorites = load_favorites(_page_folder(self))
        for section in (self.onetime_section, self.trigger_section):
            _reorder_rows(section, favorites)
            for row in section.rows:
                badge = getattr(row, 'favorite_badge', None)
                if badge is not None:
                    badge.setVisible(_countable(row.task, favorites))
        tasks = self.onetime_tasks + self.trigger_tasks
        n_fav = len([t for t in tasks if _countable(t, favorites)])
        if FAVORITE_KEY not in self.filter_tabs.keys():
            if n_fav:
                self.refresh_tasks()   # 首颗收藏：需新建收藏 tab，走完整刷新（低频）
            return
        self.filter_tabs.set_count(FAVORITE_KEY, n_fav)
        item = self.filter_tabs.item(FAVORITE_KEY)
        if item is not None:
            item.setVisible(n_fav > 0)
        if self.filter_tabs.current_key() == FAVORITE_KEY:
            if n_fav == 0:
                self.set_filter(KIND_ALL)   # 收藏清空且正停在收藏页 → 切回 All
            else:
                self._apply_filter()

    TasksPage.refresh_favorite_state = refresh_favorite_state

    def tick_visible_rows_only(self):
        """每秒的行状态刷新只处理可见行（被过滤隐藏的行先跳过，恢复可见时
        下一拍即同步）——页面上通常只有 1/3 的行可见，省掉大半逐行开销。
        收藏集合整页读一次复用，避免逐行走缓存键查询。"""
        if not self.isVisible():
            return
        favorites = load_favorites(_page_folder(self))
        for row in self.rows.values():
            if not row.isHidden():
                row.refresh(favorites)
        self.detail.refresh()

    TasksPage._tick = tick_visible_rows_only
