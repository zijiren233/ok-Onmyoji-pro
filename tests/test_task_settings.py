import unittest
from importlib import import_module
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from tests._support import requires_ok


def close_widget(widget):
    from PySide6.QtCore import QCoreApplication, QEvent

    widget.close()
    widget.deleteLater()
    # 离屏测试没有运行 Qt 主循环，显式处理任务切换排队的控件销毁事件。
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@requires_ok
class TaskSettingsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ok.core import config_schema
        from ok.ui.qt.tasks import tasks_page
        from tests.test_instances import _qapp
        from src.ui.task_settings_patch import install_task_settings_patch

        cls.app = _qapp()
        for module, name in ((tasks_page, "ConfigForm"), (config_schema, "config_visibility")):
            cls.enterClassContext(patch.object(module, name, getattr(module, name)))
        install_task_settings_patch()

    def test_registered_forms_match_schema_and_have_live_controls(self):
        from ok.core.config_schema import build_config_fields, normalize_config_keys
        from ok.ui.qt.tasks import tasks_page
        from ok.util.config import Config
        from src.config import config

        with TemporaryDirectory() as folder:
            for module, name in config["onetime_tasks"] + config["trigger_tasks"]:
                with self.subTest(task=name):
                    task = getattr(import_module(module), name)(SimpleNamespace(scene=None), None)
                    defaults, types = task.default_config, task.config_type
                    values = Config(name, defaults, folder=folder)
                    form = tasks_page.ConfigForm(task, values, defaults, task.config_description, types)
                    fields = build_config_fields(values, config_types=types, defaults=defaults)
                    visible = {k for k, row in form.config_widget_by_key.items() if not row.isHidden()}
                    self.assertEqual(form.is_empty, not visible)
                    self.assertSetEqual(visible, {field["key"] for field in fields})
                    for key, spec in types.items():
                        if not isinstance(spec, dict):
                            continue
                        for children in spec.get("sub_configs", {}).values():
                            self.assertFalse(set(normalize_config_keys(children)) - defaults.keys(), key)
                        if "show_when" in spec:
                            self.assertFalse(set(spec["show_when"][0]) - defaults.keys(), key)
                    close_widget(form)

    def test_detail_profiles_follow_editable_fields_and_batch_selection(self):
        from ok.ui.qt.tasks.tasks_page import TaskDetail
        from ok.util.config import Config
        from src.ui.profile_patch import install_profile_patch

        with TemporaryDirectory() as folder, patch.object(Config, "config_folder", folder), \
                patch.object(TaskDetail, "_profile_patched", False, create=True), \
                patch.object(TaskDetail, "show_task", TaskDetail.show_task), \
                patch.object(TaskDetail, "_show_tab", TaskDetail._show_tab):
            install_profile_patch()
            detail = TaskDetail()
            self.addCleanup(close_widget, detail)
            for name, hidden, has_bar in [("验证片段", True, False), ("日常任务", False, True),
                                          ("一键多任务", True, True), ("验证片段", True, False)]:
                with self.subTest(task=name):
                    defaults = {"参数": 1}
                    task = SimpleNamespace(name=name, config=Config(name, defaults, folder=folder),
                                           default_config=defaults, config_type={"参数": {"hidden": hidden}},
                                           config_description={}, enabled=False, info={"状态": "测试"})
                    detail.show_task(task, is_trigger=True)
                    self.assertEqual(detail.profile_bar.isHidden(), not has_bar)
                    detail.tabs.set_current("info")
                    self.assertTrue(detail.profile_bar.isHidden())
                    detail.tabs.set_current("settings")
                    self.assertEqual(detail.profile_bar.isHidden(), not has_bar)
            detail.show_task(None, is_trigger=True)
            self.assertTrue(detail.profile_bar.isHidden())

    def test_tab_follows_the_visible_rows_after_a_mode_change(self):
        from ok.ui.qt.tasks import tasks_page
        from ok.util.config import Config
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from src.tasks.AbyssShadowsTask import AbyssShadowsTask

        task = AbyssShadowsTask(SimpleNamespace(scene=None), None)
        with TemporaryDirectory() as folder:
            config = Config("AbyssShadowsTask", task.default_config, folder=folder)
            form = tasks_page.ConfigForm(task, config, task.default_config, task.config_description, task.config_type)
            self.addCleanup(close_widget, form)
            rows = form.config_widget_by_key
            form.show()
            form.activateWindow()
            self.app.processEvents()
            # 每类延后阈值行恒显：难度行隐藏后，Tab 落到下一个可见行（精英延后阈值）
            for difficulty, expected in (("跟随挑战难度", "Difficulty"), ("难", "Elite Low HP Skip")):
                tier = rows["Tier Difficulty"].combo_box
                tier.setCurrentIndex(rows["Tier Difficulty"].options.index(difficulty))
                tier.setFocus()
                QTest.keyClick(tier, Qt.Key.Key_Tab)
                self.assertTrue(rows[expected].isAncestorOf(self.app.focusWidget()))
                QTest.keyClick(self.app.focusWidget(), Qt.Key.Key_Backtab)
                self.assertIs(self.app.focusWidget(), tier)

    def test_preset_edits_profile_reset_and_reopen(self):
        from ok.ui.qt.tasks import tasks_page
        from ok.util.config import Config
        from src.task_profiles import ConfigProfiles
        from src.tasks.HuntTask import HuntTask

        task = HuntTask(SimpleNamespace(scene=None), None)
        with TemporaryDirectory() as folder:
            def open_form():
                values = Config("HuntTask", task.default_config, folder=folder)
                return tasks_page.ConfigForm(task, values, task.default_config, task.config_description,
                                             task.config_type)

            form = open_form()
            rows = form.config_widget_by_key
            self.assertTrue(rows["Team Name"].isHidden())
            rows["Preset Enable"].switch_button.setChecked(True)
            rows["Team Name"].line_edit.setText("  ")
            self.assertTrue(rows["Group Name"].isHidden())
            self.assertTrue(rows["翻页上限"].isHidden())
            rows["Team Name"].line_edit.setText("麒麟")
            rows["Group Name"].line_edit.setText("狩猎")
            self.assertFalse(rows["Group Name"].isHidden())
            self.assertLess(form.viewLayout.indexOf(rows["Team Name"]), form.viewLayout.indexOf(rows["Group Name"]))
            profiles = ConfigProfiles(task.name, folder)
            profiles.save("预设", form.config, user_keys=task.default_config)
            rows["Preset Enable"].switch_button.setChecked(False)
            profiles.save("当前阵容", form.config, user_keys=task.default_config)
            close_widget(form)
            form = open_form()
            rows = form.config_widget_by_key
            self.assertTrue(rows["Group Name"].isHidden())
            self.assertEqual(rows["Group Name"].line_edit.text(), "狩猎")
            form.reset_clicked()
            for name, hidden in [("预设", False), ("当前阵容", True), ("预设", False)]:
                profiles.apply(name, form.config, default_config=task.default_config)
                form.update_config()
                self.assertEqual(rows["Group Name"].isHidden(), hidden)
                self.assertEqual(rows["翻页上限"].isHidden(), hidden)
                self.assertEqual(rows["Group Name"].line_edit.text(), "狩猎")
            close_widget(form)
