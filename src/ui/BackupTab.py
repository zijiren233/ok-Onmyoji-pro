"""当前窗口的配置备份与恢复。"""
import os

from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QVBoxLayout
from qfluentwidgets import (
    BodyLabel, CaptionLabel, CardWidget, FluentIcon, InfoBar, InfoBarPosition,
    MessageBox, PrimaryPushButton, PushButton, TitleLabel,
)

from ok.gui.widget.CustomTab import CustomTab
from src import config_backup as cb


class BackupTab(CustomTab):
    def __init__(self):
        super().__init__()
        self.icon = FluentIcon.SAVE
        self._setup_ui()

    def _setup_ui(self):
        header = CardWidget()
        header_lay = QVBoxLayout(header)
        header_lay.setContentsMargins(16, 14, 16, 14)
        header_lay.setSpacing(8)
        header_lay.addWidget(TitleLabel("配置备份"))
        intro = BodyLabel("备份当前窗口的任务设置、配置档案、调度方案和批次。单个任务可在「配置档案」中备份。")
        intro.setWordWrap(True)
        header_lay.addWidget(intro)
        self.add_widget(header)

        export_card = CardWidget()
        export_lay = QVBoxLayout(export_card)
        export_lay.setContentsMargins(16, 14, 16, 14)
        export_lay.setSpacing(6)
        export_row = QHBoxLayout()
        export_row.setSpacing(10)
        self.export_btn = PrimaryPushButton(FluentIcon.SHARE, "导出全部配置…")
        self.export_btn.clicked.connect(self._on_export)
        export_row.addWidget(self.export_btn)
        export_row.addStretch()
        export_lay.addLayout(export_row)
        self.add_widget(export_card)

        import_card = CardWidget()
        import_lay = QVBoxLayout(import_card)
        import_lay.setContentsMargins(16, 14, 16, 14)
        import_lay.setSpacing(6)
        import_tip = CaptionLabel(
            "导入会覆盖备份中的任务设置和同名档案。备份包含调度方案或批次时，会整体替换对应内容。")
        import_tip.setWordWrap(True)
        import_lay.addWidget(import_tip)
        import_row = QHBoxLayout()
        import_row.setSpacing(10)
        self.import_btn = PushButton(FluentIcon.DOWNLOAD, "选择备份文件导入…")
        self.import_btn.clicked.connect(self._on_import)
        import_row.addWidget(self.import_btn)
        import_row.addStretch()
        import_lay.addLayout(import_row)
        self.report = BodyLabel("")
        self.report.setWordWrap(True)
        import_lay.addWidget(self.report)
        self.add_widget(import_card)

    def _config_folder(self):
        return getattr(self.executor, 'config_folder', None) if self.executor is not None else None

    def _task_index(self):
        """全部运行任务的 {显示名: 类}——比调度任务表更全（含周常-斗技等不可调度但可配置的任务）。"""
        index = {}
        if self.executor is not None:
            for t in self.executor.get_all_tasks():
                name = getattr(t, "name", None)
                if name and name not in index:
                    index[name] = type(t)
        return index or None

    def _on_export(self):
        import datetime
        default = f"ok-Onmyoji-全局配置备份-{datetime.datetime.now():%Y%m%d}.json"
        path, _ = QFileDialog.getSaveFileName(self, "导出全部配置", default, "JSON (*.json)")
        if not path:
            return
        try:
            bundle = cb.build_global_bundle(
                config_folder=self._config_folder(), task_index=self._task_index())
            cb.write_bundle_file(path, bundle)
        except Exception as e:
            InfoBar.error("导出失败", str(e), duration=5000, position=InfoBarPosition.TOP, parent=self)
            return
        count_profiles = sum(len(v) for v in bundle.get("profiles", {}).values())
        self.report.setText(
            f"已导出到 {path}\n包含 {len(bundle.get('tasks', {}))} 个任务配置、"
            f"{count_profiles} 份配置档案"
            + ("、调度方案" if bundle.get("schedule") else "")
            + ("、一键多任务批次" if bundle.get("batches") else ""))
        InfoBar.success("导出完成", os.path.abspath(path), duration=4000,
                        position=InfoBarPosition.TOP, parent=self)

    def _on_import(self):
        path, _ = QFileDialog.getOpenFileName(self, "导入配置备份", "", "JSON (*.json)")
        if not path:
            return
        bundle = cb.read_bundle_file(path)
        if bundle is None:
            InfoBar.error("导入失败", "文件不是有效的 ok-Onmyoji 配置备份", duration=4000,
                          position=InfoBarPosition.TOP, parent=self)
            return
        kind = "全局配置（任务配置/档案/调度方案/批次）" if bundle.get("kind") == "global" \
            else f"任务级备份（{bundle.get('task', '?')}）——建议到对应任务页导入"
        box = MessageBox("确认导入？",
                         f"备份创建于 {bundle.get('created', '未知时间')}，类型：{kind}。\n"
                         "将覆盖当前实例的对应配置（档案同名覆盖、其余保留），此操作不可撤销。",
                         parent=self)
        box.yesButton.setText("导入")
        box.cancelButton.setText("取消")
        if box.exec() != QDialog.Accepted:
            return
        try:
            if bundle.get("kind") == "task":
                task_name = bundle.get("task", "")
                inst = None
                if self.executor is not None:
                    for t in self.executor.get_all_tasks():
                        if getattr(t, "name", None) == task_name:
                            inst = t
                            break
                if inst is not None and getattr(inst, "running", False):
                    raise ValueError(f"任务「{task_name}」正在运行，请先停止再导入其配置")
                summary, problems = cb.import_task_bundle(
                    bundle, task_name, task=inst, config_folder=self._config_folder())
            else:
                summary, problems = cb.import_bundle(bundle, config_folder=self._config_folder())
        except Exception as e:
            InfoBar.error("导入失败", str(e), duration=5000, position=InfoBarPosition.TOP, parent=self)
            return
        lines = [f"已从 {os.path.basename(path)} 导入完成。"]
        lines += [f"· {s}" for s in summary]
        if bundle.get("kind") == "global":
            lines.append("· 运行中的任务页需重启应用后显示新值；调度引擎下次触发即用新配置")
        if problems:
            lines.append("")
            lines.append("⚠ 以下调度/批次引用存在缺失，触发时会跳过并记失败：")
            lines += [f"· {p}" for p in problems]
        self.report.setText("\n".join(lines))
        if problems:
            InfoBar.warning("导入完成，但有引用缺失", f"共 {len(problems)} 处，详见下方报告",
                            duration=5000, position=InfoBarPosition.TOP, parent=self)
        else:
            InfoBar.success("导入完成", "；".join(summary) or "配置已恢复", duration=4000,
                            position=InfoBarPosition.TOP, parent=self)

    @property
    def name(self):
        return "配置备份"
