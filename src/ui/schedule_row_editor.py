"""计划行编辑对话框：任务/档案选择 + cron 可视化构造 + 预览 + 优先级。

从 ScheduleTab 拆出的 MessageBoxBase 对话框；可视化模式的常量与 cron 生成
见 src/ui/schedule_format.py，「档案下拉/占位还原」共享工具见 src/ui/common.py。
"""
from PySide6.QtCore import QTime
from PySide6.QtWidgets import QDialog, QHBoxLayout, QVBoxLayout, QWidget
from qfluentwidgets import (
    CaptionLabel, CheckBox, ComboBox, FluentIcon, InfoBar, InfoBarPosition,
    LineEdit, MessageBox, MessageBoxBase, SpinBox, TimeEdit, TransparentPushButton,
)

from src import config_backup
from src import scheduler_model as sm
from src.globals import ALL_TASK_NAMES, TASK_MAP
from src.task_profiles import profile_store
from src.ui.common import (parse_task_combo, populate_profile_combo,
                           preserve_missing_task, prompt_name as _prompt_name,
                           sanitize_profile_default)
from src.ui.schedule_format import (_MODE_CUSTOM, _MODE_DAILY, _MODE_EVERY_HOUR,
                                    _MODE_EVERY_MIN, _MODE_MONTHLY, _MODE_WEEKLY,
                                    _MODES, _cron_from_mode, _single_step)


class _RowEditor(MessageBoxBase):
    """调度行编辑对话框：任务/档案选择 + cron 可视化构造 + 预览 + 优先级。"""

    def __init__(self, parent=None, row=None):
        super().__init__(parent)
        self.setWindowTitle("编辑计划" if row else "新增计划")
        self.yesButton.setText("保存")
        self.cancelButton.setText("取消")
        self._row = row
        self._widgets = {}

        form = QVBoxLayout()
        form.setSpacing(8)
        self._parent_tab = parent

        # ── 任务 ──
        form.addWidget(CaptionLabel("任务（可重复添加同一任务，用不同档案与计划做多时段排班）"))
        task_combo = ComboBox()
        task_combo.addItems(ALL_TASK_NAMES)
        if row:
            # 原任务已不在可选清单（失效/已移除）：占位保留，绝不静默落到第一项
            preserve_missing_task(task_combo, row.get("task", ""))
        form.addWidget(task_combo)
        self._widgets["task"] = task_combo

        # ── 行备注 ──
        form.addWidget(CaptionLabel("备注（可选，用于区分同一任务的多行计划）"))
        remark = LineEdit()
        remark.setMaxLength(20)
        remark.setPlaceholderText("如：上午刷 1 小时 / 下午刷 100 次")
        if row:
            remark.setText(str(row.get("remark", "")))
        form.addWidget(remark)
        self._widgets["remark"] = remark

        # ── 配置档案 ──
        profile_caption = CaptionLabel(
            "配置档案（运行前写回任务配置；留空=用任务当前配置。"
            "同一任务多行时，给每行配不同档案即可实现不同参数，如 1 小时 / 100 次）")
        profile_caption.setWordWrap(True)       # 说明较长，避免被对话框宽度截断
        form.addWidget(profile_caption)
        profile_combo = ComboBox()
        form.addWidget(profile_combo)
        self._widgets["profile"] = profile_combo
        self._reload_profiles()
        task_combo.currentTextChanged.connect(lambda _: self._reload_profiles())

        profile_btns = QHBoxLayout()
        save_profile = TransparentPushButton("当前配置存为档案")
        save_profile.setIcon(FluentIcon.SAVE)   # ToolButton 带 text 会图标文字重叠，用 PushButton
        save_profile.clicked.connect(self._save_current_profile)
        profile_btns.addWidget(save_profile)
        copy_profile = TransparentPushButton("复制所选档案")
        copy_profile.setIcon(FluentIcon.COPY)
        copy_profile.clicked.connect(self._duplicate_profile)
        profile_btns.addWidget(copy_profile)
        profile_btns.addStretch()
        form.addLayout(profile_btns)

        # ── 计划模式与参数 ──
        form.addWidget(CaptionLabel("计划模式（选择后自动生成 cron，也可在下方直接手写）"))
        mode_combo = ComboBox()
        mode_combo.addItems(list(_MODES))
        form.addWidget(mode_combo)
        self._widgets["mode"] = mode_combo

        params = QHBoxLayout()
        params.setSpacing(14)
        self._param_pairs = {}
        step_min = SpinBox()
        step_min.setRange(1, 59)                # 5 段 cron 分钟域 0-59：≥60 会被解析成每小时
        step_min.setValue(30)
        step_min.setFixedWidth(120)             # qfluentwidgets 右侧两枚按钮+边距占 71px+5px=76px，需给数字留足宽度
        self._param_pairs["step_min"] = self._pair("N 分钟", step_min)
        params.addWidget(self._param_pairs["step_min"])
        self._widgets["step_min"] = step_min

        step_hour = SpinBox()
        step_hour.setRange(1, 23)               # 5 段 cron 小时域 0-23：≥24 会被解析成每天 0 点
        step_hour.setValue(1)
        step_hour.setFixedWidth(120)
        self._param_pairs["step_hour"] = self._pair("N 小时", step_hour)
        params.addWidget(self._param_pairs["step_hour"])
        self._widgets["step_hour"] = step_hour

        minute_of_hour = SpinBox()
        minute_of_hour.setRange(0, 59)
        minute_of_hour.setValue(0)
        minute_of_hour.setFixedWidth(120)
        self._param_pairs["hour_minute"] = self._pair("第几分", minute_of_hour)
        params.addWidget(self._param_pairs["hour_minute"])
        self._widgets["hour_minute"] = minute_of_hour

        daily_time = TimeEdit()
        daily_time.setDisplayFormat("HH:mm")
        daily_time.setTime(QTime(8, 0))
        daily_time.setFixedWidth(140)           # HH:mm 文本比两位数字更宽
        self._param_pairs["daily_time"] = self._pair("时刻", daily_time)
        params.addWidget(self._param_pairs["daily_time"])
        self._widgets["daily_time"] = daily_time

        dom = SpinBox()
        dom.setRange(1, 31)
        dom.setValue(1)
        dom.setFixedWidth(120)
        self._param_pairs["dom"] = self._pair("每月几号", dom)
        params.addWidget(self._param_pairs["dom"])
        self._widgets["dom"] = dom
        params.addStretch()
        form.addLayout(params)

        week_row = QHBoxLayout()
        week_row.setSpacing(4)
        weekdays = []
        for i, name in enumerate(sm.WEEKDAY_NAMES[1:], start=1):
            cb = CheckBox(name)
            cb.setChecked(i in (1, 5))
            weekdays.append(cb)
            week_row.addWidget(cb)
        week_row.addStretch()
        self._widgets["weekdays"] = weekdays
        form.addLayout(week_row)

        # 参数变化 → 重新生成 cron（自定义模式不生成）
        mode_combo.currentIndexChanged.connect(lambda _: self._sync_mode_widgets())
        for w in (step_min, step_hour, minute_of_hour, dom):
            w.valueChanged.connect(self._sync_cron)
        daily_time.timeChanged.connect(self._sync_cron)
        for cb in weekdays:
            cb.stateChanged.connect(self._sync_cron)

        # ── cron 原文 ──
        form.addWidget(CaptionLabel("cron（分 时 日 月 周；周 1-7=周一~周日）"))
        cron_edit = LineEdit()
        form.addWidget(cron_edit)
        self._widgets["cron"] = cron_edit
        cron_edit.textEdited.connect(self._refresh_preview)

        self._desc_label = CaptionLabel("")
        form.addWidget(self._desc_label)
        self._preview_label = CaptionLabel("")
        form.addWidget(self._preview_label)

        # ── 优先级与启用 ──
        bottom = QHBoxLayout()
        bottom.setSpacing(14)
        priority = SpinBox()
        priority.setRange(1, 99)
        priority.setValue((row or {}).get("priority", 20))
        priority.setFixedWidth(120)
        bottom.addWidget(self._pair("优先级（数字小者先跑）", priority))
        self._widgets["priority"] = priority
        enabled = CheckBox("保存后立即启用")
        enabled.setChecked(bool((row or {}).get("enabled", True)))
        bottom.addWidget(enabled)
        bottom.addStretch()
        self._widgets["enabled"] = enabled
        form.addLayout(bottom)

        self.viewLayout.addLayout(form)

        # 已有行 → 反推最接近的可视化模式
        self._mode = None
        if row:
            cron_edit.setText(row.get("cron", "0 8 * * *"))
            self._detect_mode(row.get("cron", ""))
        else:
            mode_combo.setCurrentIndex(2)       # 默认「每天」，生成 08:00
        self._refresh_preview()

    @staticmethod
    def _pair(label, widget):
        """横向「标签 + 控件」对：参数行的紧凑对齐单元。"""
        box = QWidget()
        layout = QHBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(CaptionLabel(label))
        layout.addWidget(widget)
        return box

    def _config_folder(self):
        """从宿主页所属 executor 取实例配置目录，无宿主时回退默认目录。"""
        parent = self._parent_tab
        executor = getattr(parent, "executor", None) if parent is not None else None
        return getattr(executor, "config_folder", None) if executor is not None else None

    def _reload_profiles(self, select=None):
        combo = self._widgets["profile"]
        row = self._row or {}
        if select:
            carry = select
        elif row.get("task") == self._widgets["task"].currentText():
            carry = row.get("profile", "")   # 仍是原任务：回填原档案
        else:
            carry = ""                        # 切换了任务：旧档案对新任务无意义，不带
        populate_profile_combo(combo, self._widgets["task"].currentText(), carry,
                               config_folder=self._config_folder())

    def _profiles(self):
        folder = self._config_folder()
        if not folder:
            from ok.util.config import Config
            folder = Config.config_folder or "configs"
        return profile_store(self._widgets["task"].currentText(), folder)

    def _confirm_profile_name(self, name):
        """重名时确认覆盖，并使用原档案的拼写。取消时返回 None。"""
        existing = self._profiles().existing_name(name)
        if existing is not None:
            box = MessageBox("覆盖档案？", f"档案「{existing}」已存在，用新内容覆盖它？", parent=self)
            box.yesButton.setText("覆盖保存")
            box.cancelButton.setText("取消")
            if box.exec() != QDialog.Accepted:
                return None
            return existing
        return name

    def _save_current_profile(self):
        """把该任务「当前配置」快照为新档案（与任务页「配置档案」保存同语义）。"""
        task_name = self._widgets["task"].currentText()
        config = self._live_task_config(task_name)
        if config is None:
            InfoBar.warning("读不到任务当前配置", "请先到任务页配置并保存一次该任务，再来存档案",
                            duration=3000, position=InfoBarPosition.TOP, parent=self)
            return
        name = _prompt_name(self, f"把「{task_name}」当前配置存为档案",
                            sanitize_profile_default(f"{task_name} 档案 1"))
        if not name:
            return
        name = self._confirm_profile_name(name)
        if name is None:
            return
        try:
            self._profiles().save(name, config)
        except (ValueError, OSError, RuntimeError) as e:
            # 批次后端在未选批次/数据损坏时抛错（任务页档案条同口径），对话框内提示不外抛
            InfoBar.warning("保存失败", str(e), duration=4000,
                            position=InfoBarPosition.TOP, parent=self)
            return
        self._reload_profiles(select=name)

    def _duplicate_profile(self):
        """以所选档案为底复制一份新档案（先复制，再回任务页应用后改参数）。"""
        combo = self._widgets["profile"]
        source = combo.currentData()
        if not source:
            InfoBar.warning("请先选择一个档案", "复制前需在下拉框里选中要复制的档案",
                            duration=2500, position=InfoBarPosition.TOP, parent=self)
            return
        if source != combo.currentText():
            InfoBar.warning("所选档案已被删除", "占位项不能作为复制底稿，请重新选择有效档案",
                            duration=2500, position=InfoBarPosition.TOP, parent=self)
            return
        name = _prompt_name(self, f"复制档案「{source}」为", f"{source} 副本")
        if not name:
            return
        name = self._confirm_profile_name(name)
        if name is None:
            return
        data = self._profiles().load(source)
        if data is None:
            InfoBar.warning("复制失败", f"档案「{source}」读取失败", duration=2500,
                            position=InfoBarPosition.TOP, parent=self)
            return
        try:
            self._profiles().save(name, data)
        except (ValueError, OSError, RuntimeError) as e:
            InfoBar.warning("复制失败", str(e), duration=4000,
                            position=InfoBarPosition.TOP, parent=self)
            return
        self._reload_profiles(select=name)

    def _live_task_config(self, task_name):
        """任务页该任务的实时配置；实例不存在时退回已保存的配置文件快照。"""
        cls = TASK_MAP.get(task_name)
        if cls is None:
            return None
        executor = getattr(self._parent_tab, "executor", None) if self._parent_tab else None
        task = executor.get_task_by_class(cls) if executor else None
        if task is not None and getattr(task, "config", None) is not None:
            return dict(task.config)
        # 实例不存在 → 读盘快照（复用配置备份数据层的同一套读取口径）
        return config_backup.read_task_user_config(cls.__name__, config_folder=self._config_folder())

    def _detect_mode(self, cron):
        """按 cron 形态挑可视化模式；识别不了落在「自定义」。

        步进模式必须严格等于完整步进序列（如 */30 → [0,30]），区间/局部步进
        （如 0 8-12 * * *）一律落「自定义」，否则点开编辑会被 _sync_cron 静默改写。
        """
        fields = sm.parse_cron(cron)
        if fields is None:
            self._widgets["mode"].setCurrentText(_MODE_CUSTOM)
            return
        minutes, hours, doms, months, dows = fields
        def star(i):
            return sm._is_star(fields[i], i)
        step_min = _single_step(minutes)
        if star(1) and star(2) and star(3) and star(4) and step_min \
                and minutes == list(range(0, 60, step_min)):
            # */N 分钟
            self._widgets["mode"].setCurrentText(_MODE_EVERY_MIN)
            self._widgets["step_min"].setValue(step_min)
        elif star(2) and star(3) and star(4) and len(minutes) == 1 and hours == \
                list(range(0, 24, _single_step(hours) or 1)) and _single_step(hours):
            self._widgets["mode"].setCurrentText(_MODE_EVERY_HOUR)
            self._widgets["hour_minute"].setValue(minutes[0])
            self._widgets["step_hour"].setValue(_single_step(hours))
        elif star(2) and star(3) and len(hours) == 1 and len(minutes) == 1:
            if star(4):
                self._widgets["mode"].setCurrentText(_MODE_DAILY)
            else:
                self._widgets["mode"].setCurrentText(_MODE_WEEKLY)
                for i, cb in enumerate(self._widgets["weekdays"], start=1):
                    cb.setChecked(i in dows)
            self._widgets["daily_time"].setTime(QTime(hours[0], minutes[0]))
        elif star(3) and star(4) and len(doms) == 1 and len(hours) == 1 and len(minutes) == 1:
            self._widgets["mode"].setCurrentText(_MODE_MONTHLY)
            self._widgets["dom"].setValue(doms[0])
            self._widgets["daily_time"].setTime(QTime(hours[0], minutes[0]))
        else:
            self._widgets["mode"].setCurrentText(_MODE_CUSTOM)
        self._sync_mode_widgets()
        self._sync_cron()

    def _sync_mode_widgets(self):
        """只显示当前模式相关的参数组（隐藏整个「标签+控件」外壳，避免标签残留占位）。"""
        mode = self._widgets["mode"].currentText()
        self._mode = mode
        visible = {
            "step_min": mode == _MODE_EVERY_MIN,
            "step_hour": mode == _MODE_EVERY_HOUR,
            "hour_minute": mode == _MODE_EVERY_HOUR,
            "daily_time": mode in (_MODE_DAILY, _MODE_WEEKLY, _MODE_MONTHLY),
            "dom": mode == _MODE_MONTHLY,
        }
        for key, on in visible.items():
            self._param_pairs[key].setVisible(on)
        for cb in self._widgets["weekdays"]:
            cb.setVisible(mode == _MODE_WEEKLY)
        self._sync_cron()

    def _sync_cron(self):
        if self._mode != _MODE_CUSTOM:
            cron = _cron_from_mode(self._mode, self._widgets)
            if cron:
                self._widgets["cron"].setText(cron)
        self._refresh_preview()

    def _refresh_preview(self):
        cron = self._widgets["cron"].text()
        error = sm.validate_cron(cron)
        if error:
            self._desc_label.setText(f"✗ {error}")
            self._preview_label.setText("")
            return
        self._desc_label.setText(f"✓ {sm.cron_describe(cron)}")
        times = sm.cron_preview(cron, 5)
        self._preview_label.setText(
            "接下来：" + "；".join(sm.fmt_time(t) for t in times) if times else "")

    def validate(self):
        """保存前拦截：cron 必须合法且未来确实会触发（否则引擎会把它停摆）。"""
        cron = " ".join(self._widgets["cron"].text().split())
        error = sm.validate_cron(cron)
        if error:
            InfoBar.warning("计划不合法", error, duration=3000,
                            position=InfoBarPosition.TOP, parent=self)
            return False
        if sm.cron_next(cron) is None:
            InfoBar.warning("计划永不触发", "该 cron 在未来 5 年内没有任何触发时刻（如 2 月 31 日），请修改",
                            duration=3500, position=InfoBarPosition.TOP, parent=self)
            return False
        return True

    def result_row(self):
        cron = " ".join(self._widgets["cron"].text().split())
        # 占位还原：「（已删除）」档案保留原引用（行卡片/引擎会继续标缺失）、
        # 「（已移除）」任务还原原名（依赖校验/引擎按缺失任务跳过）
        profile = self._widgets["profile"].currentData() or ""
        enabled = self._widgets["enabled"].isChecked()
        nxt = sm.compute_next_run({"cron": cron})
        row = {
            "task": parse_task_combo(self._widgets["task"].currentText()),
            "remark": self._widgets["remark"].text().strip(),
            "cron": cron,
            "priority": self._widgets["priority"].value(),
            "enabled": enabled,
            "profile": profile,
            # 永不触发的 cron 不预写排期（引擎触发时会停摆并提示）
            "next_run": sm.fmt_time(nxt) if enabled and nxt else "",
        }
        if self._row:
            row["id"] = self._row.get("id")
        return row
