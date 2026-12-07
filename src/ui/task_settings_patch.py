"""让任务详情页按当前执行路径展示设置，切换条件时保留编辑器和已填值。"""

from ok.core import config_schema
from ok.ui.qt.tasks import tasks_page
from ok.ui.qt.tasks.config_form import ConfigForm
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

from src.task_settings import settings_visibility


class TaskSettingsForm(ConfigForm):
    # 框架已按 sub_configs 深度优先创建所有行。接管它在建行后的订阅钩子，
    # 保留行的布局和输入焦点，并把文本、数值条件与原生依赖放在同一次刷新中。
    def _ConfigContentMixin__setup_sub_configs(self):
        self._setting_visible = settings_visibility(self.config, self.config_type)
        dependencies = {key: set() for key in self.config_keys}
        for parent, children in self.sub_configs_controlled_keys.items():
            for child in children:
                if child in dependencies:
                    dependencies[child].add(parent)
        for key in self.config_keys:
            spec = (self.config_type or {}).get(key)
            if isinstance(spec, dict) and "show_when" in spec:
                dependencies[key].update(spec["show_when"][0])
        for key in set().union(*dependencies.values()):
            widget = self.config_widget_by_key.get(key)
            if widget is not None:
                widget.value_changed.connect(self._refresh_visibility)
        # 同一行可能由多个开关控制。仅在首次建表时将子行排到相关输入之后。
        pending = dict(dependencies)
        reordered = False
        while pending:
            key = next((k for k, parents in pending.items() if parents.isdisjoint(pending)), None)
            if key is None:
                break
            index = len(dependencies) - len(pending)
            row = self.config_widget_by_key[key]
            if self.viewLayout.indexOf(row) != index:
                self.viewLayout.insertWidget(index, row)
                reordered = True
            del pending[key]
        if reordered:
            self._align_tab_order()
        self._refresh_visibility()

    def _align_tab_order(self):
        # Qt 移动布局行时不会移动 Tab 焦点链。弹出的下拉列表有自己的窗口和焦点顺序。
        previous = self
        window = self.window()
        for index in range(self.viewLayout.count()):
            row = self.viewLayout.itemAt(index).widget()
            for editor in row.findChildren(QWidget):
                if editor.focusPolicy() & Qt.FocusPolicy.TabFocus and editor.window() is window and not editor.focusProxy():
                    QWidget.setTabOrder(previous, editor)
                    previous = editor

    def _refresh_visibility(self):
        changed = False
        for key, row in self.config_widget_by_key.items():
            visible = self._setting_visible(key)
            if row.isHidden() == visible:
                row.setVisible(visible)
                changed = True
        if changed:
            self._adjust_config_content_size()

    def update_config(self):
        for widget in self.config_widgets:
            widget.update_value()
        self._refresh_visibility()


def install_task_settings_patch():
    tasks_page.ConfigForm = TaskSettingsForm
    config_schema.config_visibility = settings_visibility
