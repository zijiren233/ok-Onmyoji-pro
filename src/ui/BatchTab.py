"""「一键多任务」面板：批次编排（拖拽排序）+ 一键顺序执行。

批次 = 有序任务清单，**顺序即执行顺序**（没有优先级概念），数据层
src/batch_model.py 存 configs/batch.json，执行引擎为一次性任务
src/tasks/BatchRunnerTask.py（点「运行此批次」后由 start_controller 启动，
停止按钮/运行状态与普通任务一致）。项的参数差异一律走「配置档案」。
"""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QHBoxLayout, QListWidgetItem, QSizePolicy,
    QVBoxLayout, QWidget,
)
from qfluentwidgets import (
    BodyLabel, CaptionLabel, CardWidget, ComboBox, FluentIcon, InfoBar,
    InfoBarPosition, ListWidget, MessageBox, MessageBoxBase, PrimaryPushButton,
    SpinBox, TitleLabel, TransparentPushButton, TransparentToolButton,
)

from ok import Config
from ok.gui.widget.CustomTab import CustomTab
from src import batch_model as bm
from src.globals import ALL_TASK_NAMES
from src.ui.common import (parse_task_combo,
                           populate_profile_combo, preserve_missing_task,
                           prompt_name as _prompt_name)


class _ItemEditor(MessageBoxBase):
    """批次项编辑对话框：任务 + 配置档案 + 间隔（逐项自定义任务间隔）。"""

    def __init__(self, parent=None, item=None, config_folder=None):
        super().__init__(parent)
        self.setWindowTitle("编辑任务" if item else "添加任务")
        self.yesButton.setText("保存")
        self.cancelButton.setText("取消")
        if config_folder is None:
            executor = getattr(parent, "executor", None) if parent is not None else None
            config_folder = getattr(executor, "config_folder", None) if executor is not None else None
        self._config_folder = config_folder

        form = self.viewLayout
        form.setSpacing(8)
        form.addWidget(CaptionLabel("任务（执行顺序由列表位置决定，与添加顺序无关）"))
        task_combo = ComboBox()
        task_combo.addItems(ALL_TASK_NAMES)
        if item:
            # 原任务已不在可选清单（失效/已移除）：占位保留，绝不静默落到第一项
            preserve_missing_task(task_combo, item.get("task", ""))
        form.addWidget(task_combo)

        form.addWidget(CaptionLabel("配置档案（运行前写回任务配置；留空=用任务当前配置）"))
        profile_combo = ComboBox()
        form.addWidget(profile_combo)

        def _reload_profiles(select=None):
            if select:
                carry = select
            elif (item or {}).get("task") == task_combo.currentText():
                carry = (item or {}).get("profile", "")   # 仍是原任务：回填原档案
            else:
                carry = ""                                # 切换了任务：旧档案对新任务无意义
            populate_profile_combo(profile_combo, task_combo.currentText(), carry,
                                   config_folder=self._config_folder)

        _reload_profiles()
        task_combo.currentTextChanged.connect(lambda _: _reload_profiles())
        self._task_combo = task_combo
        self._profile_combo = profile_combo

        form.addWidget(CaptionLabel(
            "间隔（秒）：本项执行完后等多久再开始下一项；0 = 立即；最后一项的间隔不生效"))
        interval_spin = SpinBox()
        interval_spin.setRange(0, 3600)
        interval_spin.setValue(bm.item_interval((item or {}).get("interval")))
        form.addWidget(interval_spin)
        self._interval_spin = interval_spin

    def result_item(self):
        # 占位还原：「（已删除）」档案保留原引用（运行前校验会拦截）、
        # 「（已移除）」任务还原原名（依赖校验按缺失任务拦截）
        profile = self._profile_combo.currentData() or ""
        return {"task": parse_task_combo(self._task_combo.currentText()),
                "profile": profile,
                "interval": self._interval_spin.value()}


class BatchTab(CustomTab):
    """批次编排页：可存多套批次；列表拖拽即改执行顺序，改动即时落盘。"""

    def __init__(self):
        super().__init__()
        self.icon = FluentIcon.PLAY
        self._batch_ids = []
        folder = self._config_folder()
        self._config_folder_bound = folder
        self.config = Config("BatchTab", {"last_batch": ""}, folder=folder)
        self._setup_ui()

    def _config_folder(self):
        return getattr(self.executor, 'config_folder', None) if self.executor is not None else None

    @property
    def executor(self):
        return getattr(self, '_executor', None)

    @executor.setter
    def executor(self, value):
        self._executor = value
        folder = self._config_folder()
        # MainWindow 在构造后才注入 executor：目录首次落定时重绑配置并按本实例重载批次
        if value is not None and folder != getattr(self, '_config_folder_bound', None):
            self._config_folder_bound = folder
            self.config = Config("BatchTab", {"last_batch": ""}, folder=folder)
            if hasattr(self, '_batch_combo') and hasattr(self, '_list'):
                self._reload_batches()
                self._reload_items()

    def _setup_ui(self):
        header = QWidget()
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(8)
        header_layout.addWidget(TitleLabel("一键多任务"))
        intro = BodyLabel(
            "把多个任务组成批次，点「运行此批次」后按列表顺序逐个执行（没有优先级，顺序即执行顺序）；"
            "每项可选配置档案，可保存多套批次随取随用。")
        intro.setWordWrap(True)
        header_layout.addWidget(intro)

        controls = QWidget()
        layout = QHBoxLayout(controls)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(CaptionLabel("批次"))
        self._batch_combo = ComboBox()
        self._batch_combo.setMinimumWidth(150)
        self._batch_combo.currentIndexChanged.connect(self._switch_batch)
        layout.addWidget(self._batch_combo)
        batch_add = TransparentToolButton(FluentIcon.ADD)
        batch_add.setToolTip("新建空批次")
        batch_add.clicked.connect(self._add_batch)
        batch_copy = TransparentToolButton(FluentIcon.COPY)
        batch_copy.setToolTip("复制当前批次（含全部任务项）")
        batch_copy.clicked.connect(self._copy_batch)
        batch_rename = TransparentToolButton(FluentIcon.EDIT)
        batch_rename.setToolTip("重命名当前批次")
        batch_rename.clicked.connect(self._rename_batch)
        batch_del = TransparentToolButton(FluentIcon.DELETE)
        batch_del.setToolTip("删除当前批次")
        batch_del.clicked.connect(self._delete_batch)
        for w in (batch_add, batch_copy, batch_rename, batch_del):
            layout.addWidget(w)
        layout.addStretch()
        run_btn = PrimaryPushButton(FluentIcon.PLAY, "运行此批次")
        run_btn.clicked.connect(self._run_batch)
        layout.addWidget(run_btn)
        header_layout.addWidget(controls)
        self.add_widget(header)

        self.add_widget(CaptionLabel(
            "拖动列表项调整顺序 = 执行顺序；双击编辑任务/档案/间隔。改动即时生效。"))

        self._list = ListWidget()
        # QListWidget 默认纵向 Expanding，会把页面其余元素间距离撑散；锁定为跟随内容
        self._list.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self._list.itemDoubleClicked.connect(
            lambda item: self._edit_item(self._list.row(item)))
        self._list.model().rowsMoved.connect(lambda *_: self._persist_order())
        self.add_widget(self._list)

        # 空批次占位卡：把「添加任务」做成页面正中不可能错过的大按钮
        self._empty_card = CardWidget()
        empty_lay = QVBoxLayout(self._empty_card)
        empty_lay.setContentsMargins(16, 28, 16, 28)
        empty_lay.setSpacing(10)
        empty_lay.setAlignment(Qt.AlignCenter)
        empty_tip = BodyLabel("这个批次还是空的")
        empty_tip.setAlignment(Qt.AlignCenter)
        empty_lay.addWidget(empty_tip)
        empty_add = PrimaryPushButton(FluentIcon.ADD, "添加第一个任务")
        empty_add.clicked.connect(self._add_item)
        empty_lay.addWidget(empty_add, 0, Qt.AlignCenter)
        empty_hint = CaptionLabel("先到各任务页把参数调好并存「配置档案」，这里选任务 + 档案即可")
        empty_hint.setAlignment(Qt.AlignCenter)
        empty_lay.addWidget(empty_hint)
        self.add_widget(self._empty_card)
        self._empty_card.setVisible(False)

        item_btns = QWidget()
        item_layout = QHBoxLayout(item_btns)
        item_layout.setContentsMargins(0, 0, 0, 0)
        item_layout.setSpacing(10)
        add_item = TransparentPushButton(FluentIcon.ADD, "添加任务")
        add_item.clicked.connect(self._add_item)
        item_layout.addWidget(add_item)
        edit_item = TransparentPushButton(FluentIcon.EDIT, "编辑所选")
        edit_item.clicked.connect(lambda: self._edit_item(self._selected_row()))
        item_layout.addWidget(edit_item)
        del_item = TransparentPushButton(FluentIcon.DELETE, "删除所选")
        del_item.clicked.connect(self._delete_selected)
        item_layout.addWidget(del_item)
        item_layout.addStretch()
        self.add_widget(item_btns)

        self._reload_batches()
        self._reload_items()

    def showEvent(self, event):
        """切回页面时按磁盘重新同步——配置备份导入可能整体替换了批次与 id。"""
        super().showEvent(event)
        self._reload_batches()
        self._reload_items()

    # ==================== 批次管理 ====================

    def _reload_batches(self):
        """批次下拉框同步磁盘数据（信号阻塞期间刷新，不触发切换）。"""
        data = bm.load_batches(config_folder=self._config_folder())
        self._batch_ids = [b["id"] for b in data["batches"]]
        combo = self._batch_combo
        combo.blockSignals(True)
        combo.clear()
        combo.addItems([b["name"] for b in data["batches"]])
        last = str(self.config.get("last_batch", "") or "")
        index = self._batch_ids.index(last) if last in self._batch_ids else 0
        combo.setCurrentIndex(index)
        combo.blockSignals(False)

    def _switch_batch(self, index):
        if 0 <= index < len(self._batch_ids):
            self.config["last_batch"] = self._batch_ids[index]
            self._reload_items()

    def _current_batch(self):
        """当前选中的批次 dict；下拉与磁盘不一致时返回 None。"""
        index = self._batch_combo.currentIndex()
        if index < 0 or index >= len(self._batch_ids):
            return None
        return bm.get_batch(self._batch_ids[index], config_folder=self._config_folder())

    def _add_batch(self):
        default = f"批次 {len(self._batch_ids) + 1}"
        name = _prompt_name(self, "新建批次（一套顺序执行的任务清单）", default)
        if not name:
            return
        try:
            batch = bm.add_batch(name, config_folder=self._config_folder())
        except (ValueError, RuntimeError, OSError) as e:
            # 批次名=档案名须唯一（重名新建/数据损坏在数据层抛错），对话框内提示不外抛
            InfoBar.warning("新建失败", str(e), duration=4000,
                            position=InfoBarPosition.TOP, parent=self)
            return
        self.config["last_batch"] = batch["id"]
        self._reload_batches()
        self._reload_items()

    def _copy_batch(self):
        source = self._current_batch()
        if source is None:
            return
        name = _prompt_name(self, f"复制批次「{source['name']}」为", f"{source['name']} 副本")
        if not name:
            return
        try:
            batch = bm.copy_batch(source["id"], name, config_folder=self._config_folder())
        except (ValueError, RuntimeError, OSError) as e:
            InfoBar.warning("复制失败", str(e), duration=4000,
                            position=InfoBarPosition.TOP, parent=self)
            return
        if batch is None:
            InfoBar.warning("复制失败", "批次数据读取失败，请重试", duration=2500,
                            position=InfoBarPosition.TOP, parent=self)
            return
        self.config["last_batch"] = batch["id"]
        self._reload_batches()
        self._reload_items()
        InfoBar.success("已复制", f"新批次「{batch['name']}」已创建", duration=2000,
                        position=InfoBarPosition.TOP, parent=self)

    def _rename_batch(self):
        batch = self._current_batch()
        if batch is None:
            return
        name = _prompt_name(self, "重命名批次", batch["name"])
        if not name or name == batch["name"]:
            return
        try:
            bm.rename_batch(batch["id"], name, config_folder=self._config_folder())
        except (ValueError, RuntimeError, OSError) as e:
            InfoBar.warning("重命名失败", str(e), duration=4000,
                            position=InfoBarPosition.TOP, parent=self)
            return
        self._reload_batches()

    def _delete_batch(self):
        batch = self._current_batch()
        if batch is None:
            return
        box = MessageBox("删除批次？", f"将删除批次「{batch['name']}」及其 {len(batch['items'])} 项任务。",
                         parent=self)
        box.yesButton.setText("删除")
        box.cancelButton.setText("取消")
        if box.exec() != QDialog.Accepted:
            return
        folder = self._config_folder()
        bm.delete_batch(batch["id"], config_folder=folder)
        self.config["last_batch"] = bm.load_batches(config_folder=folder)["batches"][0]["id"]
        self._reload_batches()
        self._reload_items()
        InfoBar.success("已删除", "批次与任务项一并清除", duration=2000,
                        position=InfoBarPosition.TOP, parent=self)

    # ==================== 任务项编排 ====================

    def _reload_items(self):
        """按磁盘批次重建列表（顺序即执行顺序）。"""
        self._list.blockSignals(True)
        self._list.clear()
        batch = self._current_batch()
        if batch:
            for i, item in enumerate(batch.get("items", []), start=1):
                text = f"{i}. {item.get('task', '')}"
                profile = str(item.get("profile") or "").strip()
                if profile:
                    text += f"　档案:{profile}"
                interval = bm.item_interval(item.get("interval"))
                if interval:
                    text += f"　间隔:{interval}秒"
                list_item = QListWidgetItem(text)
                list_item.setData(Qt.ItemDataRole.UserRole, dict(item))
                # 明确去掉可编辑标志：名称编辑走双击弹窗，拖拽只做排序
                list_item.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled | Qt.ItemIsDragEnabled)
                self._list.addItem(list_item)
        count = self._list.count()
        empty = count == 0
        self._list.setVisible(not empty)
        self._empty_card.setVisible(empty)
        if not empty:
            self._list.setFixedHeight(max(120, min(420, 36 * count + 16)))
        self._list.blockSignals(False)

    def _selected_row(self):
        row = self._list.currentRow()
        return row if row >= 0 else None

    @staticmethod
    def _item_data(list_item):
        """从列表项取任务项数据（拖拽后 UserRole 数据随项移动，顺序即新顺序）。"""
        return dict(list_item.data(Qt.ItemDataRole.UserRole) or {})

    def _persist_order(self):
        """拖拽/增删后把列表顺序整体写盘。"""
        batch = self._current_batch()
        if batch is None:
            return
        items = [self._item_data(self._list.item(i)) for i in range(self._list.count())]
        bm.set_items(batch["id"], items, config_folder=self._config_folder())
        # 不能在 rowsMoved 同步栈帧里 clear() 重建列表（Qt 视图尚未结束拖拽处理），
        # 延迟到下一轮事件循环重编序号文案
        QTimer.singleShot(0, self._reload_items)

    def _add_item(self):
        batch = self._current_batch()
        if batch is None:
            return
        folder = self._config_folder()
        dlg = _ItemEditor(parent=self, config_folder=folder)
        if dlg.exec() != QDialog.Accepted:
            return
        items = [self._item_data(self._list.item(i)) for i in range(self._list.count())]
        items.append(dlg.result_item())
        bm.set_items(batch["id"], items, config_folder=folder)
        self._reload_items()

    def _edit_item(self, row):
        if row is None or row < 0 or row >= self._list.count():
            if row is None:
                InfoBar.warning("请先选择一项", "在列表里选中要编辑的任务", duration=2000,
                                position=InfoBarPosition.TOP, parent=self)
            return
        batch = self._current_batch()
        if batch is None:
            return
        folder = self._config_folder()
        dlg = _ItemEditor(parent=self, item=self._item_data(self._list.item(row)), config_folder=folder)
        if dlg.exec() != QDialog.Accepted:
            return
        items = [self._item_data(self._list.item(i)) for i in range(self._list.count())]
        items[row] = dlg.result_item()
        bm.set_items(batch["id"], items, config_folder=folder)
        self._reload_items()

    def _delete_selected(self):
        row = self._selected_row()
        if row is None:
            InfoBar.warning("请先选择一项", "在列表里选中要删除的任务", duration=2000,
                            position=InfoBarPosition.TOP, parent=self)
            return
        batch = self._current_batch()
        if batch is None:
            return
        items = [self._item_data(self._list.item(i)) for i in range(self._list.count())]
        items.pop(row)
        bm.set_items(batch["id"], items, config_folder=self._config_folder())
        self._reload_items()

    # ==================== 运行 ====================

    def _run_batch(self):
        batch = self._current_batch()
        if batch is None:
            return
        if not batch.get("items"):
            InfoBar.warning("批次为空", "先添加至少一个任务再运行", duration=2500,
                            position=InfoBarPosition.TOP, parent=self)
            return
        # 启动前校验任务/档案引用：档案被删的项会让批次跑偏，直接拒绝并列出明细
        #（带批次名：项里套「一键多任务」时拦截引用自身的自环）
        problems = bm.find_batch_problems(batch["items"], config_folder=self._config_folder(),
                                          batch_name=batch.get("name", ""))
        if problems:
            InfoBar.warning("批次存在失效项，未启动", "；".join(problems[:4])
                            + ("…" if len(problems) > 4 else ""),
                            duration=6000, position=InfoBarPosition.TOP, parent=self)
            self._append_log_start_error(batch, problems)
            return
        from src.tasks.BatchRunnerTask import BatchRunnerTask
        executor = self.executor
        task = executor.get_task_by_class(BatchRunnerTask) if executor is not None else None
        if task is None:
            InfoBar.error("找不到执行引擎", "任务「一键多任务」未加载，请重启应用", duration=3000,
                          position=InfoBarPosition.TOP, parent=self)
            return
        # 经本页 executor 所属语境取启动控制器（同进程多实例隔离，不读全局 og）
        page_og = getattr(executor, 'og', None)
        app = getattr(page_og, 'app', None) if page_og is not None else None
        controller = getattr(app, 'start_controller', None) if app is not None else None
        if controller is None:
            InfoBar.error("找不到启动控制器", "应用未就绪，请稍后重试", duration=3000,
                          position=InfoBarPosition.TOP, parent=self)
            return
        if getattr(task, "running", False) or getattr(task, "enabled", False) \
                or controller.is_task_pending(task):
            InfoBar.warning("一键多任务正在执行", "等当前批次跑完（或停止它）再运行新批次",
                            duration=3000, position=InfoBarPosition.TOP, parent=self)
            return
        # id 精确匹配（兼容历史重名数据并避免改名窗口竞态，按名会错跑同名第一个）；
        # 与档案条「应用」同一对选择键
        task.config["_batch_id"] = batch["id"]
        task.config["_batch"] = batch["name"]
        self._append_log_start(batch)
        controller.start(task)
        InfoBar.success("已开始", f"批次「{batch['name']}」将按顺序执行 {len(batch['items'])} 项",
                        duration=2500, position=InfoBarPosition.TOP, parent=self)

    def _append_log_start_error(self, batch, problems):
        """启动被校验拦下时写一条可展开的完整明细日志。"""
        try:
            self.logger.warning(f"批次「{batch['name']}」存在失效项未启动：{'；'.join(problems)}")
        except Exception:
            pass

    def _append_log_start(self, batch):
        """把启动写进应用日志，便于与任务日志对照。"""
        try:
            self.logger.info(f"运行批次「{batch['name']}」共 {len(batch['items'])} 项："
                             + " → ".join(str(i.get("task", "")) for i in batch["items"]))
        except Exception:
            pass

    @property
    def name(self):
        return "一键多任务"
