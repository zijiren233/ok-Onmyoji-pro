"""The Tasks page: a task list beside the selected task's details.

The list groups one-time ("On-demand") tasks and trigger tasks into
sections, each scrolling on its own; they collapse only in the All view.
Every one-time row has its own run button and every trigger row its own
switch, so nothing needs a select-then-start double click; clicking a row
opens its settings. Tabs above the list filter by kind and by the tasks'
``group_name``; the last selected tab is remembered across starts.
"""

from contextvars import ContextVar
import inspect
import threading
import time

from PySide6.QtCore import QCoreApplication, QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QHBoxLayout, QHeaderView, QLabel, QMenu, QPushButton,
                               QScrollArea, QSizePolicy, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from ok import Logger, og
from ok.core.events import communicate
from ok.ui.qt.kit.buttons import Button
from ok.ui.qt.kit.cards import Card
from ok.ui.qt.kit.dialogs import Dialog
from ok.ui.qt.kit.feedback import Pill
from ok.ui.qt.kit.icons import icon as kit_icon, tinted_icon
from ok.ui.qt.kit.labels import Label
from ok.ui.qt.kit.motion import AnimatedStackedWidget
from ok.ui.qt.kit.switch import Switch
from ok.ui.qt.kit.table import Table
from ok.ui.qt.kit.tabs import TabStrip
from ok.ui.qt.kit.theme import set_style_property, theme
from ok.ui.qt.shell.nav_icons import FALLBACK, nav_icon
from ok.ui.qt.shell.run_bar import format_elapsed, game_display_name
from ok.ui.qt.tasks.config_form import ConfigForm
from ok.ui.qt.widget.UpdateConfigWidgetItem import value_to_string
from ok.util.config import Config

logger = Logger.get_logger(__name__)


LIST_WIDTH = 372
ROW_HEIGHT = 58
TRIGGER_LIST_MAX_HEIGHT = 4 * ROW_HEIGHT

KIND_ALL = "all"
KIND_ONETIME = "onetime"
KIND_TRIGGER = "trigger"
GROUP_PREFIX = "group:"


_row_app_ctx: ContextVar = ContextVar('tasks_page_row_app', default=None)


def _accepts_kwarg(func, name: str) -> bool:
    try:
        params = inspect.signature(func).parameters
    except (TypeError, ValueError):
        return False
    return name in params or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())


def _t(context: str, text: str) -> str:
    return QCoreApplication.translate(context, text)


def _app_tr(text, og=None):
    if og is None:
        og = globals()['og']
    return og.app.tr(text) if og.app is not None and text else (text or "")


# --- task actions -----------------------------------------------------------------

def start_task(task, parent: QWidget, og=None) -> None:
    """Run (or resume) a one-time task, confirming its first-run alert once."""

    if og is None:
        og = globals()['og']
    if task.enabled and task.paused:
        logger.info(f"resume paused task {task}")
        task.unpause()
        return
    if task.first_run_alert and not task.config.get('_first_run_alert'):
        dialog = Dialog(parent, _app_tr('Alert', og=og), _app_tr(task.first_run_alert, og=og),
                        ok_text=_app_tr('Confirm', og=og), cancel_text=_app_tr('Cancel', og=og))
        dialog.message_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        accepted = dialog.exec()
        dialog.deleteLater()
        if not accepted:
            return
        task.config['_first_run_alert'] = task.first_run_alert
    og.app.start_controller.start(task)


def _start_controller(og=None):
    if og is None:
        og = globals()['og']
    app = getattr(og, 'app', None)
    return getattr(app, 'start_controller', None)


def start_pending(task, og=None) -> bool:
    """Whether ``task`` was started and waits for the game to launch."""

    is_pending = getattr(_start_controller(og=og), 'is_task_pending', None)
    return callable(is_pending) and is_pending(task) is True


def task_active(task, og=None) -> bool:
    """Whether the task's button should stop it: enabled and not paused, or waiting for the game."""

    return bool(task.enabled and not task.paused) or start_pending(task, og=og)


def stop_task(task, og=None) -> None:
    if og is None:
        og = globals()['og']
    controller = _start_controller(og=og)
    if start_pending(task, og=og):
        controller.cancel_task(task)
    task.disable()
    task.unpause()


def set_trigger_enabled(task, enabled: bool) -> None:
    if enabled:
        threading.Thread(target=task.enable, name="TaskEnable", daemon=True).start()
    else:
        task.disable()


def task_status(task, executor, og=None):
    """``(text, tone, tooltip)`` for a one-time task's status pill, or ``None`` when idle."""

    if og is None:
        og = globals()['og']
    if not task.enabled:
        if start_pending(task, og=og):
            tooltip = _t("RunBar", "Launching {name}").format(
                name=game_display_name(getattr(og, 'config', None), og=og))
            return _t("TasksPage", "Queued"), "accent", tooltip
        return None
    if task.paused:
        return _t("TasksPage", "Paused"), "warning", ""
    if task.running:
        return _t("TaskTab", "Running"), "success", ""
    tooltip = ""
    if waiting_for := executor.waiting_for_task(task):
        tooltip = _t("TaskCard", "Waiting for {task_name} task to be completed").format(
            task_name=_app_tr(waiting_for.name, og=og))
    return _t("TasksPage", "Queued"), "accent", tooltip


def _category_tint(source, key, fallback=None, og=None):
    if og is None:
        og = globals()['og']
    config = getattr(og, 'config', None) or {}
    colors = config.get('task_category_colors', {})
    color = colors.get(key, colors.get(fallback))
    if source is None or color is None:
        return source
    qicon = kit_icon(source) if isinstance(source, str) else source
    return tinted_icon(qicon, color)


def task_icon(task, is_trigger=False, og=None):
    """A QIcon or bundled icon name for the task, or ``None`` for a monogram."""

    source = getattr(task, 'icon', None)
    if source is None:
        return None
    resolved = nav_icon(source, trim_transparent=True)
    if resolved == FALLBACK:
        return None
    kind = KIND_TRIGGER if is_trigger else KIND_ONETIME
    group = getattr(task, 'group_name', None)
    return _category_tint(resolved, GROUP_PREFIX + group if group else kind, kind, og=og)


def task_category_icon(key, fallback=None, og=None):
    """Resolve app-provided category artwork, keeping the default kit icons."""

    if og is None:
        og = globals()['og']
    config = getattr(og, 'config', None) or {}
    if key.startswith(GROUP_PREFIX):
        source = fallback
    else:
        source = config.get('task_category_icons', {}).get(key, fallback)
    resolved = nav_icon(source, trim_transparent=True) if source is not None else None
    return _category_tint(resolved, key, og=og)


def split_leading_symbol(name: str):
    """Split a leading emoji or symbol off a task name: ``("📅", "Daily Task")``.

    Apps often prefix task names with an emoji; it becomes the row's tile.
    """

    name = name.strip()
    head, _, rest = name.partition(" ")
    if head and rest and not any(char.isalnum() for char in head):
        return head, rest.strip()
    return None, name


def display_name(task, og=None) -> str:
    return split_leading_symbol(_app_tr(task.name, og=og))[1]


def monogram(name: str) -> str:
    words = [word for word in name.replace('_', ' ').split() if word]
    if not words:
        return "?"
    if len(words) == 1 or not words[0][:1].isascii():
        return words[0][:2].upper() if words[0][:1].isascii() else words[0][:1]
    return (words[0][0] + words[1][0]).upper()


def visible_tasks(executor, task_manager=None):
    """``(onetime, triggers)`` shown on the page; imported scripts keep their own pages."""

    imported = set()
    if task_manager is not None:
        imported = {entry.get('script_name') for entry in task_manager.imported_scripts.values()}

    def shown(task):
        return getattr(task, 'visible', True) and getattr(task, 'group_name', None) not in imported - {None}

    return [t for t in executor.onetime_tasks if shown(t)], [t for t in executor.trigger_tasks if shown(t)]


def task_groups(tasks):
    """Ordered ``{group_name: group_icon}`` for tasks that declare a group."""

    groups = {}
    for task in tasks:
        name = getattr(task, 'group_name', None)
        if name and name not in groups:
            groups[name] = getattr(task, 'group_icon', None)
    return groups


def matches_filter(task, key: str, is_trigger: bool) -> bool:
    if key == KIND_ALL:
        return True
    if key == KIND_ONETIME:
        return not is_trigger
    if key == KIND_TRIGGER:
        return is_trigger
    if key.startswith(GROUP_PREFIX):
        return getattr(task, 'group_name', None) == key[len(GROUP_PREFIX):]
    return True


# --- list -------------------------------------------------------------------------

class TaskIconTile(QLabel):
    """The task's own icon or monogram, without a background tile."""

    def __init__(self, task, size: int = 36, parent=None, *, is_trigger=False, app=None):
        super().__init__(parent)
        self._app = app
        self.og = app.og if app is not None else og
        self.communicate = app.communicate if app is not None else communicate
        self.setObjectName("taskTile")
        self.setFixedSize(size, size)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._task = task
        self._is_trigger = is_trigger
        self._glyph = round(size * 0.78)
        theme.changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        source = task_icon(self._task, self._is_trigger, og=self.og)
        if source is None:
            symbol, name = split_leading_symbol(_app_tr(self._task.name, og=self.og))
            if symbol:
                font = self.font()
                font.setPixelSize(int(self._glyph * 0.85))
                self.setFont(font)
            self.setText(symbol or monogram(name))
            return
        qicon = source if not isinstance(source, str) else kit_icon(source, "text_secondary")
        self.setPixmap(qicon.pixmap(QSize(self._glyph, self._glyph), self.devicePixelRatioF()))


class TaskRow(QFrame):
    """One task: tile, name, description, status and its run button or switch."""

    picked = Signal(object)

    def __init__(self, task, is_trigger: bool, parent=None, app=None):
        super().__init__(parent)
        app = app if app is not None else _row_app_ctx.get()
        self._app = app
        self.og = app.og if app is not None else og
        self.communicate = app.communicate if app is not None else communicate
        self.task = task
        self.is_trigger = is_trigger
        self._status_key = None
        self._action_running = None
        self.setFixedHeight(ROW_HEIGHT)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setProperty("selected", False)

        self.tile = TaskIconTile(task, is_trigger=is_trigger, app=app)
        self._name = display_name(task, og=self.og)
        self._description = _app_tr(getattr(task, 'description', '') or '', og=self.og)
        self.name_label = Label(self._name, "strong")
        self.description_label = Label("", "caption")
        # Only hide: showing a widget before it has a parent opens it as a
        # top-level window, which flashes on screen while the page is built.
        if not self._description:
            self.description_label.hide()
        # Elided labels must not ask for their full text width, or the row's
        # button or switch is pushed out of view.
        for label in (self.name_label, self.description_label):
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            label.setMinimumWidth(1)
        self.status_pill = Pill("", "neutral")
        self.status_pill.hide()
        text = QVBoxLayout()
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(2)
        text.addStretch(1)
        text.addWidget(self.name_label)
        text.addWidget(self.description_label)
        text.addStretch(1)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 0, 10, 0)
        layout.setSpacing(12)
        layout.addWidget(self.tile)
        layout.addLayout(text, 1)
        layout.addWidget(self.status_pill)

        if is_trigger:
            self.switch = Switch()
            self.switch.setToolTip(_app_tr(task.name, og=self.og))
            self.switch.toggled.connect(lambda on: set_trigger_enabled(self.task, on))
            layout.addWidget(self.switch)
            self.action_button = None
        else:
            self.switch = None
            self.action_button = Button(icon="play", variant="secondary", size="small")
            self.action_button.setFixedSize(32, 32)
            self.action_button.clicked.connect(self._on_action)
            layout.addWidget(self.action_button)
        self.refresh()

    def set_selected(self, selected: bool) -> None:
        set_style_property(self, "selected", selected)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._elide_description()

    def _elide_description(self) -> None:
        for label, text in ((self.name_label, self._name), (self.description_label, self._description)):
            width = max(40, label.width())
            label.setText(QFontMetrics(label.font()).elidedText(text, Qt.TextElideMode.ElideRight, width))
            label.setToolTip(text)

    def refresh(self) -> None:
        task = self.task
        if self.is_trigger:
            if self.switch.isChecked() != bool(task.enabled):
                self.switch.blockSignals(True)
                self.switch.setChecked(bool(task.enabled))
                self.switch.blockSignals(False)
            return
        status = task_status(task, self.og.executor, og=self.og)
        key = None if status is None else (status[0], status[1], status[2])
        if key != self._status_key:
            self._status_key = key
            self.status_pill.setVisible(status is not None)
            if status is not None:
                text, tone, tooltip = status
                self.status_pill.setText(text)
                self.status_pill.set_tone(tone)
                self.status_pill.setToolTip(tooltip)
        running = task_active(task, og=self.og)
        if running != self._action_running:
            # 每秒的整页刷新里绝大多数行状态不变：图标与 tooltip 只在状态翻转时重设
            # （set_icon 重新渲染图标、setToolTip 触发布局，逐行每拍做一次开销很大）
            self._action_running = running
            self.action_button.set_icon("stop" if running else "play")
            if running:
                self.action_button.setToolTip(_t("TaskCard", "Stop"))
            elif task.enabled and task.paused:
                self.action_button.setToolTip(_t("TaskCard", "Resume"))
            else:
                self.action_button.setToolTip(_t("TaskCard", "Start"))

    def _on_action(self) -> None:
        task = self.task
        if task_active(task, og=self.og):
            stop_task(task, og=self.og)
        else:
            start_task(task, self, og=self.og)
        self.refresh()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.picked.emit(self.task)
        super().mouseReleaseEvent(event)


class TaskSection(Card):
    """A collapsible card listing task rows; the rows scroll inside it."""

    toggled = Signal(bool)

    def __init__(self, title: str, icon_name, parent=None):
        super().__init__(parent)
        self.rows = []
        self.shown = 0
        self._expanded = True
        self._collapsible = True
        self._icon_name = icon_name
        self.header = QPushButton(self)
        self.header.setObjectName("sectionHeader")
        self.header.setCursor(Qt.CursorShape.PointingHandCursor)
        self.header.setFixedHeight(46)
        self.header.clicked.connect(self._on_header_clicked)
        self.icon_label = QLabel()
        self.icon_label.setFixedSize(20, 20)
        self.title_label = Label(title, "strong")
        self.count_label = Label("", "chip")
        self.chevron = QLabel()
        self.chevron.setFixedSize(14, 14)
        header_layout = QHBoxLayout(self.header)
        header_layout.setContentsMargins(14, 0, 14, 0)
        header_layout.setSpacing(10)
        for widget in (self.icon_label, self.title_label, self.count_label):
            widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            header_layout.addWidget(widget, 0, Qt.AlignmentFlag.AlignVCenter)
        header_layout.addStretch(1)
        self.chevron.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        header_layout.addWidget(self.chevron)

        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        contents = QWidget()
        contents.setObjectName("scrollContents")
        self.rows_layout = QVBoxLayout(contents)
        self.rows_layout.setContentsMargins(6, 6, 6, 6)
        self.rows_layout.setSpacing(2)
        self.rows_layout.addStretch(1)
        self.scroll.setWidget(contents)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.header)
        layout.addWidget(self.scroll, 1)
        theme.changed.connect(self._refresh_icons)
        self._refresh_icons()

    def set_rows(self, rows) -> None:
        for row in self.rows:
            self.rows_layout.removeWidget(row)
            row.setParent(None)
            row.deleteLater()
        self.rows = list(rows)
        for row in self.rows:
            self.rows_layout.insertWidget(self.rows_layout.count() - 1, row)
        self.shown = len(self.rows)
        self.count_label.setText(str(len(self.rows)))

    def append_rows(self, rows) -> None:
        """Attach lazily-built rows without touching the ones already listed."""
        for row in rows:
            self.rows.append(row)
            self.rows_layout.insertWidget(self.rows_layout.count() - 1, row)

    def drop_rows(self, keep) -> None:
        """Remove rows whose task is no longer listed (``keep`` is a set)."""
        kept = []
        for row in self.rows:
            if row.task in keep:
                kept.append(row)
                continue
            self.rows_layout.removeWidget(row)
            row.setParent(None)
            row.deleteLater()
        self.rows = kept

    def set_count_text(self, text: str) -> None:
        if self.count_label.text() != text:
            self.count_label.setText(text)

    def set_title(self, title: str, icon_name) -> None:
        if self.title_label.text() == title and self._icon_name == icon_name:
            return
        self.title_label.setText(title)
        self._icon_name = icon_name
        self._refresh_icons()

    def is_expanded(self) -> bool:
        return self._expanded or not self._collapsible

    def set_expanded(self, expanded: bool) -> None:
        if expanded == self._expanded:
            return
        self._expanded = expanded
        self._update_expansion()
        self.toggled.emit(expanded)

    def set_collapsible(self, collapsible: bool) -> None:
        """A section that cannot collapse stays open and hides its chevron;
        its own collapsed state returns when it becomes collapsible again."""

        if self._collapsible == collapsible:
            return
        self._collapsible = collapsible
        self.header.setCursor(Qt.CursorShape.PointingHandCursor if collapsible else Qt.CursorShape.ArrowCursor)
        self.chevron.setVisible(collapsible)
        self._update_expansion()

    def _update_expansion(self) -> None:
        expanded = self.is_expanded()
        self.scroll.setVisible(expanded)
        set_style_property(self.header, "collapsed", not expanded)
        self._refresh_icons()

    def _on_header_clicked(self) -> None:
        if self._collapsible:
            self.set_expanded(not self._expanded)

    def content_height(self) -> int:
        count = self.shown
        margins = self.rows_layout.contentsMargins()
        return count * ROW_HEIGHT + margins.top() + margins.bottom() + self.rows_layout.spacing() * max(0, count - 1)

    def _refresh_icons(self) -> None:
        dpr = self.devicePixelRatioF()
        source = nav_icon(self._icon_name, trim_transparent=True)
        icon = kit_icon(source, "text", 1.8) if isinstance(source, str) else source
        self.icon_label.setPixmap(icon.pixmap(QSize(20, 20), dpr))
        chevron = "chevron-up" if self.is_expanded() else "chevron-down"
        self.chevron.setPixmap(kit_icon(chevron, "text_tertiary", 2).pixmap(QSize(14, 14), dpr))


# --- detail -----------------------------------------------------------------------

class TaskDetail(QWidget):
    """The selected task: header, status, actions, settings and live info."""

    def __init__(self, parent=None, app=None):
        super().__init__(parent)
        self._app = app
        self.og = app.og if app is not None else og
        self.communicate = app.communicate if app is not None else communicate
        self.task = None
        self.is_trigger = False
        self.form = None
        self._was_running = False

        self.card = Card()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.card)

        self.title_label = Label("", "title")
        self.title_label.setWordWrap(True)
        self.description_label = Label("", "secondary", word_wrap=True)
        self.status_label = Label("", "caption")
        self.status_label.hide()
        text = QVBoxLayout()
        text.setSpacing(6)
        text.addWidget(self.title_label)
        text.addWidget(self.description_label)
        text.addWidget(self.status_label)

        self.instructions_button = Button(_t("TaskCard", "Instructions"), "info")
        self.instructions_button.clicked.connect(self.show_instructions)
        self.edit_button = Button(_t("TaskCard", "Edit"), "pen")
        self.edit_button.clicked.connect(self.edit_task)
        self.reset_button = Button(_t("ConfigCard", "Reset Config"), "reset", "subtle", "small")
        self.reset_button.clicked.connect(self.reset_config)
        self.more_button = Button(icon="chevron-down")
        self.more_button.setToolTip(_t("TasksPage", "More actions"))
        self.more_menu = QMenu(self.more_button)
        self.more_menu.addAction(_t("ConfigCard", "Add Start Menu Shortcut"), self._create_shortcut)
        self.more_button.clicked.connect(lambda: self.more_menu.exec(
            self.more_button.mapToGlobal(self.more_button.rect().bottomLeft())))
        self.pause_button = Button(_t("TaskCard", "Pause"), "pause")
        self.pause_button.clicked.connect(lambda: self.task and self.task.pause())
        self.stop_button = Button(_t("TaskCard", "Stop"), "stop", "danger")
        self.stop_button.clicked.connect(lambda: self.task and stop_task(self.task, og=self.og))
        self.run_button = Button(_t("TasksPage", "Run task"), "play", "primary")
        self.run_button.clicked.connect(lambda: self.task and start_task(self.task, self, og=self.og))
        self.trigger_label = Label(_t("TaskCard", "Enabled"), "secondary")
        self.trigger_switch = Switch()
        self.trigger_switch.toggled.connect(lambda on: self.task and set_trigger_enabled(self.task, on))

        actions = QHBoxLayout()
        actions.setSpacing(8)
        for widget in (self.instructions_button, self.edit_button, self.more_button,
                       self.pause_button, self.stop_button, self.run_button, self.trigger_label,
                       self.trigger_switch):
            actions.addWidget(widget, 0, Qt.AlignmentFlag.AlignVCenter)

        header = QHBoxLayout()
        header.setSpacing(16)
        header.addLayout(text, 1)
        header.addLayout(actions)

        self.tabs = TabStrip("underline")
        self.tabs.add_tab("settings", _t("TasksPage", "Settings"), icon="gear")
        self.tabs.add_tab("info", _t("TaskTab", "Info"), icon="file")
        self.tabs.current_changed.connect(self._show_tab)
        # Reset belongs to the settings it resets, so it sits on the tab row.
        self.tabs.layout().addWidget(self.reset_button, 0, Qt.AlignmentFlag.AlignVCenter)

        self.form_scroll = QScrollArea()
        self.form_scroll.setWidgetResizable(True)
        self.form_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.form_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.info_table = Table(0, 2)
        self.info_table.setHorizontalHeaderLabels([_t("TaskTab", "Info"), _t("TaskTab", "Value")])
        self.info_table.verticalHeader().hide()
        self.info_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.info_table.horizontalHeader().setStretchLastSection(True)
        # Left-aligned headers line up with the padded cell text below them.
        self.info_table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.info_table.verticalHeader().setDefaultSectionSize(40)
        self.info_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.info_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.pages = AnimatedStackedWidget(Qt.Orientation.Horizontal)
        self.pages.addWidget(self.form_scroll)
        self.pages.addWidget(self.info_table)

        self.placeholder = Label(_t("TasksPage", "Select a task to see its settings."), "secondary")
        self.placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)

        layout = QVBoxLayout(self.card)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(14)
        layout.addLayout(header)
        layout.addWidget(self.tabs)
        layout.addWidget(self.pages, 1)
        layout.addWidget(self.placeholder, 1)
        self._set_has_task(False)

    def _set_has_task(self, has_task: bool) -> None:
        for widget in (self.title_label, self.description_label, self.tabs, self.pages):
            widget.setVisible(has_task)
        self.placeholder.setVisible(not has_task)
        if not has_task:
            for widget in (self.instructions_button, self.edit_button, self.reset_button, self.more_button,
                           self.pause_button, self.stop_button, self.run_button, self.trigger_label,
                           self.trigger_switch, self.status_label):
                widget.hide()

    def show_task(self, task, is_trigger: bool) -> None:
        self.task = task
        self.is_trigger = is_trigger
        self._set_has_task(task is not None)
        if task is None:
            return
        self.title_label.setText(display_name(task, og=self.og))
        description = _app_tr(getattr(task, 'description', '') or '', og=self.og)
        self.description_label.setText(description)
        self.description_label.setVisible(bool(description))
        if self.form is not None:
            self.form.setParent(None)
            self.form.deleteLater()
        self.form = ConfigForm(task, task.config, task.default_config, task.config_description, task.config_type)
        self.form_scroll.setWidget(self.form)
        self.instructions_button.setVisible(bool(getattr(task, 'instructions', None)))
        self.edit_button.setVisible(bool(getattr(task, 'is_custom', False)))
        self.more_button.setVisible(bool(getattr(task, 'show_create_shortcut', False)))
        # A running task opens on its live info; otherwise on its settings.
        self._was_running = self._is_running(task)
        self._open_tab("info" if self._was_running else "settings")
        self.refresh()

    def _is_running(self, task) -> bool:
        return bool(task is not None and not self.is_trigger and task.enabled and task.running)

    def _open_tab(self, key: str) -> None:
        self.tabs.item("info").setVisible(key == "info" or self._has_info())
        self.tabs.set_current(key)
        self._show_tab(key)

    def _has_info(self) -> bool:
        return self.task is not None and (bool(self.task.info) or self._is_running(self.task))

    def refresh(self) -> None:
        task = self.task
        if task is None:
            return
        running = self._is_running(task)
        if running and not self._was_running:
            # The selected task just started: follow it on the Info tab.
            self._open_tab("info")
        self._was_running = running
        has_info = self._has_info()
        self.tabs.item("info").setVisible(has_info)
        if not has_info and self.tabs.current_key() == "info":
            self._open_tab("settings")
        self.reset_button.setVisible(self.tabs.current_key() == "settings" and bool(task.default_config)
                                     and self.form is not None and not self.form.is_empty)
        if self.pages.currentWidget() is self.info_table:
            self._fill_info()

        if self.is_trigger:
            for widget in (self.pause_button, self.stop_button, self.run_button):
                widget.hide()
            self.trigger_label.show()
            self.trigger_switch.show()
            if self.trigger_switch.isChecked() != bool(task.enabled):
                self.trigger_switch.blockSignals(True)
                self.trigger_switch.setChecked(bool(task.enabled))
                self.trigger_switch.blockSignals(False)
            self.status_label.hide()
            return

        self.trigger_label.hide()
        self.trigger_switch.hide()
        running = task.enabled and task.running and not task.paused
        pending = start_pending(task, og=self.og)
        self.pause_button.setVisible(running)
        self.stop_button.setVisible(bool(task.enabled) or pending)
        self.run_button.setVisible((not task.enabled or task.paused) and not pending)
        self.run_button.setText(_t("TaskCard", "Resume") if task.enabled and task.paused
                                else _t("TasksPage", "Run task"))
        status = task_status(task, self.og.executor, og=self.og)
        if status is None:
            self.status_label.hide()
            return
        text, tone, tooltip = status
        if running and getattr(task, 'start_time', 0):
            text = f"{text} · {_t('TaskTab', 'Time Elapsed')} {format_elapsed(time.time() - task.start_time)}"
        elif tooltip:
            text = f"{text} · {tooltip}"
        self.status_label.setText(text)
        self.status_label.setStyleSheet(f"color: {theme.color(tone).name()};")
        self.status_label.show()

    def _show_tab(self, key: str) -> None:
        if key == "info":
            self.pages.setCurrentWidget(self.info_table)
            self._fill_info()
        else:
            self.pages.setCurrentWidget(self.form_scroll)
        if self.task is not None:
            self.reset_button.setVisible(key == "settings" and bool(self.task.default_config)
                                         and self.form is not None and not self.form.is_empty)

    def _fill_info(self) -> None:
        info = self.task.info if self.task is not None else {}
        self.info_table.setRowCount(len(info))
        for row, (key, value) in enumerate(info.items()):
            for column, text in enumerate((_app_tr(key, og=self.og), _app_tr(value_to_string(value), og=self.og))):
                item = self.info_table.item(row, column)
                if item is None:
                    item = QTableWidgetItem()
                    self.info_table.setItem(row, column, item)
                item.setText(text)
                item.setToolTip(text)

    def reset_config(self) -> None:
        if self.task is None:
            return
        self.task.config.reset_to_default()
        if self.form is not None:
            self.form.update_config()

    def _create_shortcut(self) -> None:
        if self.task is not None:
            self.task.create_shortcut()

    def edit_task(self) -> None:
        if self.task is None:
            return
        self.og.main_window.edit_task_tab.load_task(self.task)
        self.og.main_window.switch_to(self.og.main_window.edit_task_tab)

    def show_instructions(self) -> None:
        instructions = getattr(self.task, 'instructions', None) if self.task is not None else None
        if not instructions:
            return
        import re
        # Auto-link plain URLs while preserving existing <a> tags.
        parts = re.split(r'(<a\s[^>]*>.*?</a>)', instructions, flags=re.DOTALL)
        for i, part in enumerate(parts):
            if not part.startswith('<a '):
                parts[i] = re.sub(r'(https?://[^\s<>"]+)', r'<a href="\1">\1</a>', part)
        dialog = Dialog(self, _app_tr(self.task.name, og=self.og), width=560)
        dialog.set_cancel_visible(False)
        label = dialog.message_label
        label.setTextFormat(Qt.TextFormat.RichText)
        label.setOpenExternalLinks(True)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        label.setText(''.join(parts).replace('\n', '<br>'))
        label.show()
        dialog.exec()
        dialog.deleteLater()


# --- page -------------------------------------------------------------------------

class TasksPage(QWidget):
    """All visible tasks with filter tabs, a sectioned list and a detail pane.

    Subclasses show another task set by overriding :meth:`collect_tasks`.
    """

    state_name = "tasks_page"
    """Config file remembering the last selected filter tab."""

    def __init__(self, parent=None, title: str = None, app=None):
        super().__init__(parent)
        self._app = app
        self.og = app.og if app is not None else og
        self.communicate = app.communicate if app is not None else communicate
        self.setObjectName("TasksPage")
        # 切页动画会把整页包进 QGraphicsOpacityEffect（每帧全页光栅化）——对这张
        # 上千控件的大页代价过高，跳过过渡直接切换。
        self.setProperty("skip_transition", True)
        self.onetime_tasks = []
        self.trigger_tasks = []
        self.rows = {}
        self.groups = {}
        self.selected_task = None
        # Rows stream in after the page is shown: building a widget row per task
        # up front costs seconds on large task sets and bloats the whole window
        # tree (slower show, drag-out and docking for every embed).
        self._pending_rows = []
        self._build_scheduled = False
        self._build_on_show = False

        folder = (self.og.config or {}).get("config_folder") if self.og is not None else None
        self.state = Config(self.state_name, {"filter": KIND_ALL}, folder=folder)
        self.title_label = Label(title or _t("MainWindow", "Tasks"), "display")
        self.filter_tabs = TabStrip()
        self.filter_tabs.current_changed.connect(self._on_filter_changed)
        top = QHBoxLayout()
        top.setSpacing(16)
        top.addWidget(self.title_label)
        top.addWidget(self.filter_tabs)
        top.addStretch(1)

        self.onetime_section = TaskSection(_t("TasksPage", "On-demand"),
                                           task_category_icon(KIND_ONETIME, "bolt", og=self.og))
        self.trigger_section = TaskSection(_t("TasksPage", "Triggers"),
                                           task_category_icon(KIND_TRIGGER, "timer", og=self.og))
        self.onetime_section.toggled.connect(lambda _on: self._layout_sections())
        self.trigger_section.toggled.connect(lambda _on: self._layout_sections())
        self.list_column = QVBoxLayout()
        self.list_column.setSpacing(12)
        self.list_column.addWidget(self.onetime_section, 1)
        self.list_column.addWidget(self.trigger_section, 0)
        # Takes the free height when no section does, keeping collapsed headers on top.
        self.list_column.addStretch(0)
        self.list_holder = list_holder = QWidget()
        list_holder.setFixedWidth(LIST_WIDTH)
        list_holder.setLayout(self.list_column)
        self.list_column.setContentsMargins(0, 0, 0, 0)

        self.detail = TaskDetail(app=app)
        body = QHBoxLayout()
        body.setSpacing(16)
        body.addWidget(list_holder)
        body.addWidget(self.detail, 1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(16)
        layout.addLayout(top)
        layout.addLayout(body, 1)
        theme.install(self)

        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._tick)
        self.timer.start()
        self.communicate.task.connect(self._on_task_event)
        self.communicate.task_list_updated.connect(self.refresh_tasks)
        self.refresh_tasks()

    # --- building -------------------------------------------------------------

    def has_tasks(self) -> bool:
        return bool(self.onetime_tasks or self.trigger_tasks)

    def has_task(self, task) -> bool:
        return task in self.rows or task in self.onetime_tasks or task in self.trigger_tasks

    def collect_tasks(self):
        """``(onetime, triggers)`` this page lists."""
        return visible_tasks(self.og.executor, getattr(self.og, 'task_manager', None))

    def refresh_tasks(self) -> None:
        self.onetime_tasks, self.trigger_tasks = self.collect_tasks()
        alive = self.onetime_tasks + self.trigger_tasks
        keep = set(alive)
        for section in (self.onetime_section, self.trigger_section):
            section.drop_rows(keep)
        self.rows = {task: row for task, row in self.rows.items() if task in keep}
        self._pending_rows = [(task, False) for task in self.onetime_tasks if task not in self.rows]
        self._pending_rows += [(task, True) for task in self.trigger_tasks if task not in self.rows]
        self._build_filters()
        selected = self.selected_task if self.selected_task in keep else None
        if selected is None and alive:
            selected = alive[0]
        self.select_task(selected)
        self._apply_filter()
        self._schedule_build()

    # --- lazy row building ------------------------------------------------------

    def _schedule_build(self) -> None:
        if not self._pending_rows:
            return
        if not self.isVisible():
            self._build_on_show = True       # a hidden page builds nothing yet
            return
        if not self._build_scheduled:
            self._build_scheduled = True
            QTimer.singleShot(0, self._build_chunk)

    def _build_chunk(self) -> None:
        """Build the next chunk of task rows; one chunk per event-loop pass."""
        self._build_scheduled = False
        if not self._pending_rows:
            return
        chunk, self._pending_rows = self._pending_rows[:16], self._pending_rows[16:]
        by_section = {id(self.onetime_section): [], id(self.trigger_section): []}
        for task, is_trigger in chunk:
            if task not in self.onetime_tasks and task not in self.trigger_tasks:
                continue                     # the task list changed while queued
            row = self._make_row(task, is_trigger)
            by_section[id(self.trigger_section if is_trigger else self.onetime_section)].append(row)
        for section in (self.onetime_section, self.trigger_section):
            rows = by_section[id(section)]
            if rows:
                section.append_rows(rows)
        self._apply_filter()
        if self._pending_rows:
            self._schedule_build()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self.isVisible() and self._build_on_show:
            self._build_on_show = False
            self._schedule_build()

    def _make_row(self, task, is_trigger: bool) -> TaskRow:
        if _accepts_kwarg(TaskRow.__init__, 'app'):
            row = TaskRow(task, is_trigger, app=self._app)
        else:
            # 兼容未透传 app 关键字的外部补丁（如 favorite_patch 包装 TaskRow.__init__）
            token = _row_app_ctx.set(self._app)
            try:
                row = TaskRow(task, is_trigger)
            finally:
                _row_app_ctx.reset(token)
        row.picked.connect(self.select_task)
        self.rows[task] = row
        return row

    def _build_filters(self) -> None:
        current = self.filter_tabs.current_key() or self.state.get("filter") or KIND_ALL
        self.filter_tabs.blockSignals(True)
        self.filter_tabs.clear()

        both_kinds = bool(self.onetime_tasks) and bool(self.trigger_tasks)
        groups = task_groups(self.onetime_tasks + self.trigger_tasks)
        self.groups = groups
        self.filter_tabs.add_tab(KIND_ALL, _t("TasksPage", "All"), len(self.onetime_tasks) + len(self.trigger_tasks),
                                 task_category_icon(KIND_ALL, og=self.og))
        if both_kinds:
            self.filter_tabs.add_tab(KIND_ONETIME, _t("TasksPage", "On-demand"), len(self.onetime_tasks),
                                     task_category_icon(KIND_ONETIME, "bolt", og=self.og))
            self.filter_tabs.add_tab(KIND_TRIGGER, _t("TasksPage", "Triggers"), len(self.trigger_tasks),
                                     task_category_icon(KIND_TRIGGER, "timer", og=self.og))
        if groups:
            self.filter_tabs.add_separator()
            for name, group_icon in groups.items():
                count = len([t for t in self.onetime_tasks + self.trigger_tasks
                             if getattr(t, 'group_name', None) == name])
                resolved = task_category_icon(GROUP_PREFIX + name, group_icon, og=self.og)
                self.filter_tabs.add_tab(GROUP_PREFIX + name, _app_tr(name, og=self.og), count, resolved)
        self.filter_tabs.setVisible(both_kinds or bool(groups))
        keys = self.filter_tabs.keys()
        self.filter_tabs.set_current(current if current in keys else KIND_ALL)
        self.filter_tabs.blockSignals(False)

    # --- filtering and layout -------------------------------------------------

    def current_filter(self) -> str:
        return self.filter_tabs.current_key() or KIND_ALL

    def set_filter(self, key: str) -> None:
        if key in self.filter_tabs.keys():
            self.filter_tabs.set_current(key)

    def _on_filter_changed(self, key: str) -> None:
        self.state["filter"] = key
        self._apply_filter()

    def _apply_filter(self) -> None:
        # Only the list column changes here; freeze its painting until the new layout settles.
        holder = self.list_holder
        updates_enabled = holder.updatesEnabled()
        holder.setUpdatesEnabled(False)
        sections = ((self.onetime_section, self.onetime_tasks, False),
                    (self.trigger_section, self.trigger_tasks, True))
        try:
            key = self.current_filter()
            for section, tasks, is_trigger in sections:
                for row in section.rows:
                    row.setVisible(matches_filter(row.task, key, row.is_trigger))
                # Count from the task list: rows stream in lazily, so row widgets
                # lag behind and would show a growing number.
                section.shown = len([task for task in tasks if matches_filter(task, key, is_trigger)])
                section.set_count_text(str(section.shown))
                # Sections collapse only in the All view; a single category is one list.
                section.set_collapsible(key == KIND_ALL)

            for section, _tasks, _trigger in sections:
                if not section.shown:
                    section.hide()
            self._layout_sections()
            self._title_sections(key)
            for section, _tasks, _trigger in sections:
                if section.shown:
                    section.show()

            if self.selected_task in self.rows and self.rows[self.selected_task].isHidden():
                first = next((row for section, _t, _g in sections for row in section.rows if not row.isHidden()),
                             None)
                if first is not None:
                    section = self.trigger_section if first.is_trigger else self.onetime_section
                    section.scroll.verticalScrollBar().setValue(0)
                self.select_task(first.task if first is not None else None, scroll_to=False)

            self.list_column.activate()
            for section, _tasks, _trigger in sections:
                if section.shown:
                    self._settle_scrollbars(section.scroll)
        finally:
            holder.setUpdatesEnabled(updates_enabled)

    @staticmethod
    def _settle_scrollbars(scroll) -> None:
        """Update the scroll range and lay out the scrollbars now, not on Qt's
        queued pass, so a reused list never paints with the previous filter's bar."""

        QCoreApplication.sendEvent(scroll, QEvent(QEvent.Type.LayoutRequest))
        # Re-applying the policy lays out the scrollbars synchronously from the new range.
        scroll.setVerticalScrollBarPolicy(scroll.verticalScrollBarPolicy())

    def _title_sections(self, key: str) -> None:
        """A category shown as one section takes the category's name and icon."""

        onetime, trigger = self.onetime_section, self.trigger_section
        single_group = key.startswith(GROUP_PREFIX) and bool(onetime.shown) != bool(trigger.shown)
        for section, kind, title, icon in (
            (onetime, KIND_ONETIME, "On-demand", "bolt"),
            (trigger, KIND_TRIGGER, "Triggers", "timer"),
        ):
            if single_group and section.shown:
                name = key[len(GROUP_PREFIX):]
                section.set_title(_app_tr(name, og=self.og),
                                  task_category_icon(key, self.groups.get(name), og=self.og))
            else:
                section.set_title(_t("TasksPage", title), task_category_icon(kind, icon, og=self.og))

    def _layout_sections(self) -> None:
        # One-time tasks take the free height; triggers keep a short scrolling list
        # unless they are the only section or the one-time section is collapsed.
        onetime, trigger = self.onetime_section, self.trigger_section
        trigger_alone = not onetime.shown or not onetime.is_expanded()

        target_trigger_max = 16777215
        if not trigger.is_expanded():
            target_trigger_max = trigger.header.height() + 2
        elif not trigger_alone:
            target_trigger_max = min(TRIGGER_LIST_MAX_HEIGHT, trigger.content_height()) + trigger.header.height() + 2

        target_onetime_max = 16777215
        if not onetime.is_expanded():
            target_onetime_max = onetime.header.height() + 2

        if trigger.maximumHeight() != target_trigger_max:
            trigger.setMaximumHeight(target_trigger_max)
        if onetime.maximumHeight() != target_onetime_max:
            onetime.setMaximumHeight(target_onetime_max)

        onetime_grows = bool(onetime.shown) and onetime.is_expanded()
        trigger_grows = bool(trigger.shown) and trigger_alone and trigger.is_expanded()
        self.list_column.setStretchFactor(onetime, 1 if onetime_grows else 0)
        self.list_column.setStretchFactor(trigger, 1 if trigger_grows else 0)
        self.list_column.setStretch(2, 0 if onetime_grows or trigger_grows else 1)

    # --- selection and updates ------------------------------------------------

    def select_task(self, task, scroll_to: bool = True) -> None:
        if self.selected_task != task and self.selected_task in self.rows:
            self.rows[self.selected_task].set_selected(False)
        self.selected_task = task
        row = self.rows.get(task)
        if row is not None:
            row.set_selected(True)
            section = self.trigger_section if row.is_trigger else self.onetime_section
            if scroll_to:
                # After a filter change the section still has its old height; scroll
                # once the layout has settled, or the list jumps and springs back.
                def ensure_selected_visible():
                    if self.selected_task == task and self.rows.get(task) is row and not row.isHidden():
                        section.scroll.ensureWidgetVisible(row)

                QTimer.singleShot(0, row, ensure_selected_visible)
        self.detail.show_task(task, row.is_trigger if row is not None else task in self.trigger_tasks)

    def _on_task_event(self, task=None) -> None:
        if task is not None and task in self.rows:
            self.rows[task].refresh()
        else:
            for row in self.rows.values():
                row.refresh()
        self.detail.refresh()

    def dispose(self) -> None:
        """Unsubscribe from app events before the page is deleted."""

        self.communicate.task.disconnect(self._on_task_event)
        self.communicate.task_list_updated.disconnect(self.refresh_tasks)
        self.timer.stop()

    def _tick(self) -> None:
        if not self.isVisible():
            return
        for row in self.rows.values():
            row.refresh()
        self.detail.refresh()
