"""任务设置页的档案管理和备份操作。"""

from PySide6.QtCore import QPoint, QTimer
from PySide6.QtWidgets import QFileDialog, QFrame, QHBoxLayout, QInputDialog, QMenu, QVBoxLayout

from ok.ui.qt.kit.buttons import Button
from ok.ui.qt.kit.dialogs import Dialog
from ok.ui.qt.kit.feedback import Pill
from ok.ui.qt.kit.inputs import ComboBox
from ok.ui.qt.kit.labels import Label

from src import config_backup as cb
from src.task_profiles import BatchProfiles, profile_store

NEW_PROFILE = '➕ 另存为新档案…'


class ProfileBar(QFrame):
    """一行式档案操作条：由 tasks_page 在 show_task 时注入任务类名。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._task = None
        self._task_key = None
        self._profiles = None
        self._loading = False
        self._running = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.card = QFrame()
        self.card.setObjectName('profileCard')
        row = QHBoxLayout(self.card)
        row.setContentsMargins(12, 8, 12, 8)
        row.setSpacing(8)

        self.label = Label('配置档案', 'strong')
        self.label.setToolTip('一个任务可保存多份命名配置，随时一键切换')
        row.addWidget(self.label)

        self.combo = ComboBox()
        self.combo.setMinimumWidth(120)
        self.combo.setSizeAdjustPolicy(self.combo.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.combo.addItem(NEW_PROFILE)
        self.combo.activated.connect(self._on_pick)
        row.addWidget(self.combo, 1)

        self.save_btn = Button('保存', 'plus', 'tonal', 'small')
        self.save_btn.clicked.connect(self._on_save)
        row.addWidget(self.save_btn)

        self.apply_btn = Button('应用', 'check', 'secondary', 'small')
        self.apply_btn.clicked.connect(self._on_apply)
        row.addWidget(self.apply_btn)

        self.delete_btn = Button('删除', 'trash', 'danger', 'small')
        self.delete_btn.clicked.connect(self._on_delete)
        row.addWidget(self.delete_btn)

        self.backup_btn = Button('导入/导出', 'export', 'secondary', 'small')
        self.backup_btn.setToolTip('导出该任务的配置与全部档案到文件，或从文件导入（同名档案覆盖）')
        self.backup_btn.clicked.connect(self._on_backup_menu)
        row.addWidget(self.backup_btn)

        self.pill = Pill('', 'success', self.card)
        self.pill.hide()
        row.addWidget(self.pill)

        # 可复用的提示定时器：连续 flash 时先停旧再启新，避免旧定时器提前藏掉新提示
        self._flash_timer = QTimer(self)
        self._flash_timer.setSingleShot(True)
        self._flash_timer.timeout.connect(self.pill.hide)

        lay.addWidget(self.card)

    def resizeEvent(self, event):
        """窄宽度自适应：从右往左隐藏按钮（导入/导出→删除→应用→保存），保证下拉框永不重叠。"""
        super().resizeEvent(event)
        if not hasattr(self, 'backup_btn'):  # 最后创建的按钮，存在即代表全部按钮都已建好
            return
        lay = self.card.layout()
        margins = lay.contentsMargins()
        spacing = lay.spacing()
        # ProfileBar 布局无边距，卡片宽度≈自身宽度；用自身宽度算可用空间
        avail = self.width() - margins.left() - margins.right() \
            - self.label.sizeHint().width() - spacing - self.combo.minimumWidth() - spacing
        for btn in (self.backup_btn, self.delete_btn, self.apply_btn, self.save_btn):
            w = btn.sizeHint().width() + spacing
            if avail < w:
                btn.setVisible(False)
            else:
                avail -= w
                btn.setVisible(True)

    # ---- 对外接口（tasks_page 调用） -------------------------------------------------

    def _config_folder(self):
        """从当前任务所属 executor 取实例配置目录；未挂载时回退默认目录。"""
        executor = getattr(self._task, 'executor', None)
        return getattr(executor, 'config_folder', None) if executor is not None else None

    def set_task(self, task):
        self._task = task
        folder = self._config_folder()
        # 档案按任务显示名分目录（task_profiles_dir 内部统一清洗非法字符，
        # 这里必须传原始显示名——调度行/批次/备份全都用原始名查档案与任务表）
        key = (getattr(task, 'name', None) or task.__class__.__name__) if task else None
        self._task_key = str(key) if key else None
        # 工厂统一取档案集合：批次任务（一键多任务）返回 BatchProfiles，档案=批次
        self._profiles = profile_store(self._task_key, folder) if task else None
        batch_mode = isinstance(self._profiles, BatchProfiles)
        self.label.setText('批次' if batch_mode else '配置档案')
        self.label.setToolTip('批次即本任务的配置档案：下拉选择要执行的一套，'
                              '保存=复制当前批次、删除=删批次' if batch_mode
                              else '一个任务可保存多份命名配置，随时一键切换')
        self._reload()

    def show_for_tab(self, key, form):
        self.setVisible(key == 'settings' and (self._is_batch() or bool(form and not form.is_empty)))

    def refresh_state(self, running):
        """任务开始/停止时由 tasks_page 调：运行中不允许应用/保存。"""
        self._running = bool(running)
        self._update_buttons()

    # ---- 内部逻辑 -------------------------------------------------------------------

    def _names(self):
        return self._profiles.list() if self._profiles else []

    def _is_batch(self):
        """批次档案任务（一键多任务）：文案从「档案」切换为「批次」。"""
        return isinstance(self._profiles, BatchProfiles)

    def _new_item_text(self):
        return '➕ 保存为新批次…' if self._is_batch() else NEW_PROFILE

    def _reload(self):
        self._loading = True
        try:
            self.combo.clear()
            self.combo.addItem(self._new_item_text())
            for name in self._names():
                self.combo.addItem(name, name)
            self.combo.setCurrentIndex(0)
        finally:
            self._loading = False
        self._update_buttons()

    def _current_name(self):
        if self.combo.currentIndex() <= 0:
            return None
        return self.combo.currentData() or self.combo.currentText()

    def _update_buttons(self):
        has = self._current_name() is not None
        # 运行中禁用保存/应用（refresh_state 记录状态）——否则下拉切换触发重算时会把
        # 运行中被禁用的按钮重新点亮
        ok = bool(self._task) and not getattr(self, '_running', False)
        self.apply_btn.setEnabled(has and ok)
        self.save_btn.setEnabled(ok)
        self.delete_btn.setEnabled(has)

    def _on_pick(self, index):
        if self._loading:
            return
        if index == 0:
            self._on_save()
        self._update_buttons()   # 「另存为」取消早退后同样复位按钮态

    def _flash(self, text, tone='success'):
        self.pill.set_tone(tone)
        self.pill.setText(text)
        self.pill.show()
        self._flash_timer.stop()
        self._flash_timer.start(2500)

    def _on_save(self):
        if self._task is None or self._profiles is None or self._running:
            return
        kind = '批次' if self._is_batch() else '档案'
        title = f'保存{kind}'
        current = self._current_name()
        if current is not None:
            box = Dialog(self, title,
                         f'把当前配置覆盖保存到{kind}「{current}」？',
                         ok_text='覆盖保存')
            if not box.exec():
                return
            name = current
        else:
            name, ok = QInputDialog.getText(self.window(), title,
                                            f'{kind}名称：', text='方案 1')
            if not ok:
                return
            name = name.strip()
            existing = self._profiles.existing_name(name)
            if existing is not None:
                name = existing
                box = Dialog(self, title,
                             f'{kind}「{name}」已存在，把当前配置覆盖它？',
                             ok_text='覆盖保存')
                if not box.exec():
                    return
        try:
            self._profiles.save(name, self._task.config, user_keys=getattr(self._task, 'default_config', None))
            self._reload()
            self._select(name)
            self._flash('已保存')
        except Exception as e:
            self._flash(f'保存失败: {e}', 'danger')

    def _select(self, name):
        idx = self.combo.findData(name)
        if idx >= 0:
            self.combo.setCurrentIndex(idx)
        self._update_buttons()

    def _detail_form(self):
        """沿 parent 链找到 TaskDetail（档案条被 insertWidget 进 card 布局，
        self.parent() 是 Card，其上才是 TaskDetail）。"""
        w = self.parentWidget()
        while w is not None:
            form = getattr(w, 'form', None)
            if form is not None:
                return form
            w = w.parentWidget()
        return None

    def _on_apply(self):
        if self._task is None or self._profiles is None:
            return
        if getattr(self._task, 'running', False):
            self._flash('任务运行中，不能应用', 'danger')
            return
        name = self._current_name()
        if name is None:
            return
        applied, skipped = self._profiles.apply(
            name, self._task.config, default_config=getattr(self._task, 'default_config', None))
        form = self._detail_form()
        if form is not None:
            form.update_config()
        if applied:
            # 批次任务的应用=选中要执行的批次（写 _batch_id/_batch），报数量无意义
            if self._is_batch():
                self._flash(f'已选中批次「{name}」')
            else:
                msg = f'已应用 {len(applied)} 项'
                if skipped:
                    msg += f'（跳过 {len(skipped)} 项失效键）'
                self._flash(msg)
        else:
            self._flash('档案为空或已损坏', 'danger')

    def _on_delete(self):
        if self._profiles is None:
            return
        name = self._current_name()
        if name is None:
            return
        box = Dialog(self, f'删除{"批次" if self._is_batch() else "配置档案"}',
                     f'确定删除{"批次" if self._is_batch() else "档案"}「{name}」？此操作不可撤销。',
                     ok_text='删除', danger=True)
        if not box.exec():
            return
        try:
            deleted = self._profiles.delete(name)
        except (OSError, RuntimeError, ValueError) as e:
            # RuntimeError=batch.json 损坏时 mutate 拒绝写回（数据层保护语义）
            self._flash(f'删除失败: {e}', 'danger')
            return
        if deleted:
            self._reload()
            self._flash('已删除')
        else:
            self._flash('删除失败', 'danger')

    # ---- 任务级导入/导出 -----------------------------------------------------------------

    def _on_backup_menu(self):
        if self._task is None or self._task_key is None:
            return
        menu = QMenu(self.backup_btn)
        menu.addAction('导出配置（含全部档案）…', self._on_export_task)
        menu.addAction('导入配置（含档案）…', self._on_import_task)
        menu.exec(self.backup_btn.mapToGlobal(QPoint(0, self.backup_btn.height())))

    def _on_export_task(self):
        try:
            # 传运行实例的类：不在调度表里的可配置任务（如周常-斗技）也能备份
            bundle = cb.build_task_bundle(
                self._task_key, config_folder=self._config_folder(), task_cls=type(self._task))
            if bundle is None:
                self._flash('无法识别该任务的配置，无法导出', 'danger')
                return
            default = f"{self._task_key}-配置备份.json"
            path, _ = QFileDialog.getSaveFileName(self, '导出任务配置', default, 'JSON (*.json)')
            if not path:
                return
            cb.write_bundle_file(path, bundle)
            count = sum(len(v) for v in bundle['profiles'].values())
            self._flash(f'已导出（{count} 份档案）')
        except Exception as e:
            self._flash(f'导出失败: {e}', 'danger')

    def _on_import_task(self):
        if self._task is None or self._task_key is None:
            return
        # 与「应用」同一不变量：任务运行中禁止改写 task.config（会边跑边改参数）
        if getattr(self._task, 'running', False):
            self._flash('任务运行中，不能导入配置', 'danger')
            return
        path, _ = QFileDialog.getOpenFileName(self, '导入任务配置', '', 'JSON (*.json)')
        if not path:
            return
        bundle = cb.read_bundle_file(path)
        if bundle is None:
            self._flash('文件不是有效的配置备份', 'danger')
            return
        if bundle.get('kind') == 'global':
            self._flash('这是全局备份，请到「配置备份」页导入', 'danger')
            return
        box = Dialog(self, '导入任务配置',
                     '将覆盖该任务当前配置；同名档案覆盖、其余保留。继续？',
                     ok_text='导入')
        if not box.exec():
            return
        try:
            summary, problems = cb.import_task_bundle(
                bundle, self._task_key, task=self._task, config_folder=self._config_folder())
        except Exception as e:
            self._flash(f'导入失败: {e}', 'danger')
            return
        if summary is None:
            self._flash(problems[0] if problems else '导入失败', 'danger')
            return
        form = self._detail_form()
        if form is not None:
            form.update_config()
        self._reload()
        if problems:
            Dialog(self, '导入完成，但以下引用缺失',
                   '\n'.join(problems) + '\n\n调度触发时会跳过这些行并记失败，请修复后重新启用。').exec()
        else:
            self._flash('；'.join(summary) or '已导入')
