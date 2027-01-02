"""「计划任务」面板：cron 可视化编排。

只负责编辑与展示，不执行任何任务——执行由后台触发任务「计划任务引擎」
（src/tasks/ScheduledTasksRunner.py）完成，双方只通过 src/scheduler_model.py
读写 configs/schedule.json（改行即时生效，面板每 3 秒刷新引擎写回的状态）。

行模型见 scheduler_model.default_row：任务 / 启用 / 行备注 / cron 计划 / 优先级 /
配置档案（可选，运行前写回任务配置）/ 下次与上次运行 / 上次结果。
"""

from datetime import date, datetime

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QSizePolicy, QVBoxLayout,
                               QWidget)
from qfluentwidgets import (
    BodyLabel, CaptionLabel, CardWidget, ComboBox, FluentIcon, InfoBar,
    InfoBarPosition, MessageBox, PrimaryPushButton, SubtitleLabel, SwitchButton,
    TitleLabel, TransparentPushButton, TransparentToolButton, themeColor,
)

from ok.gui.widget.CustomTab import CustomTab
from src import scheduler_model as sm
from src.ui.common import list_profile_names as _profile_names, prompt_name as _prompt_name
from src.ui.schedule_format import _STATUS_TEXT, _in_words, _when_words
from src.ui.schedule_row_editor import _RowEditor
from src.ui.schedule_timeline import TimelineViewMixin


class ScheduleTab(TimelineViewMixin, CustomTab):
    _CARD_FIELDS = ('id', 'enabled', 'task', 'remark', 'cron', 'priority', 'profile')

    def __init__(self):
        super().__init__()
        self.icon = FluentIcon.CALENDAR
        self._config_folder = self._resolve_config_folder()
        self._row_cards = {}
        self._card_values = []
        self._plan_ids = []
        self._plan_sig = None
        self._rebuilding = False
        self._setup_ui()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh)
        self._timer.start(3000)

    def _resolve_config_folder(self):
        return getattr(self.executor, 'config_folder', None) if self.executor is not None else None

    @property
    def executor(self):
        return getattr(self, '_executor', None)

    @executor.setter
    def executor(self, value):
        self._executor = value
        folder = self._resolve_config_folder()
        # MainWindow 在构造后才注入 executor：目录首次落定时按本实例重载方案与行
        if value is not None and folder != getattr(self, '_config_folder', None):
            self._config_folder = folder
            if hasattr(self, '_plan_combo') and hasattr(self, '_rows_layout'):
                self._plan_sig = None
                self._reload_plans()
                self._rebuild()

    def _setup_ui(self):
        header = QWidget()
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(8)
        header_layout.addWidget(TitleLabel("计划任务"))
        intro = BodyLabel(
            "启用「计划任务引擎」后，当前方案会按时运行。同时到期时，优先级数字较小的任务先运行。")
        intro.setWordWrap(True)
        header_layout.addWidget(intro)

        controls = QWidget()
        layout = QHBoxLayout(controls)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(CaptionLabel("方案"))
        self._plan_combo = ComboBox()
        self._plan_combo.setMinimumWidth(150)
        self._plan_combo.currentIndexChanged.connect(self._switch_plan)
        layout.addWidget(self._plan_combo)
        plan_add = TransparentToolButton(FluentIcon.ADD)
        plan_add.setToolTip("新建空方案")
        plan_add.clicked.connect(self._add_plan)
        plan_copy = TransparentToolButton(FluentIcon.COPY)
        plan_copy.setToolTip("复制当前方案（含全部计划行）")
        plan_copy.clicked.connect(self._copy_plan)
        plan_rename = TransparentToolButton(FluentIcon.EDIT)
        plan_rename.setToolTip("重命名当前方案")
        plan_rename.clicked.connect(self._rename_plan)
        plan_del = TransparentToolButton(FluentIcon.DELETE)
        plan_del.setToolTip("删除当前方案")
        plan_del.clicked.connect(self._delete_plan)
        for w in (plan_add, plan_copy, plan_rename, plan_del):
            layout.addWidget(w)
        layout.addStretch()
        self._engine_label = CaptionLabel("引擎状态：读取中…")
        layout.addWidget(self._engine_label)
        add_btn = PrimaryPushButton("新增计划")
        add_btn.clicked.connect(self._add_row)
        layout.addWidget(add_btn)
        header_layout.addWidget(controls)

        # 视图切换 + 日期导航 + 批量运行
        view_bar = QWidget()
        layout2 = QHBoxLayout(view_bar)
        layout2.setContentsMargins(0, 0, 0, 0)
        layout2.setSpacing(6)
        self._view_combo = ComboBox()
        self._view_combo.addItems(["计划行", "今日时间线", "本周总览"])
        self._view_combo.setCurrentIndex(0)
        self._view_combo.setFixedWidth(140)
        self._view_combo.currentIndexChanged.connect(self._switch_view)
        layout2.addWidget(self._view_combo)
        self._nav_prev = TransparentToolButton(FluentIcon.CARE_LEFT_SOLID)
        self._nav_prev.setToolTip("前一天 / 上一周")
        self._nav_prev.clicked.connect(lambda: self._shift_timeline(-1))
        self._nav_today = TransparentPushButton("今天")
        self._nav_today.clicked.connect(self._reset_timeline)
        self._nav_next = TransparentToolButton(FluentIcon.CARE_RIGHT_SOLID)
        self._nav_next.setToolTip("后一天 / 下一周")
        self._nav_next.clicked.connect(lambda: self._shift_timeline(1))
        for w in (self._nav_prev, self._nav_today, self._nav_next):
            layout2.addWidget(w)
            w.setVisible(False)
        layout2.addStretch()
        run_all = TransparentPushButton("运行全部启用行")
        run_all.setIcon(FluentIcon.PLAY)
        run_all.clicked.connect(self._run_all_enabled)
        layout2.addWidget(run_all)
        header_layout.addWidget(view_bar)
        self.add_widget(header)

        # 「接下来」条：下一个要跑什么、什么时候、还有多久（_refresh 每轮刷新倒计时）
        self._next_card = CardWidget()
        # CardWidget 纵向默认可拉伸，会被页面布局撑高一倍多；锁定为跟随内容
        self._next_card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        next_layout = QHBoxLayout(self._next_card)
        next_layout.setContentsMargins(14, 8, 14, 8)
        next_layout.setSpacing(10)
        next_tag = CaptionLabel("接下来")
        next_tag.setStyleSheet("color:" + themeColor().name() + ";font-weight:600;")
        next_layout.addWidget(next_tag)
        self._next_main = BodyLabel("")
        next_layout.addWidget(self._next_main)
        next_layout.addStretch()
        self._next_more = CaptionLabel("")
        self._next_more.setStyleSheet("color:" + themeColor().name())
        next_layout.addWidget(self._next_more)
        self.add_widget(self._next_card)

        # 行列表直接铺在页面上：Tab 基类本身就是滚动区，再套一层定高内嵌滚动
        # 只会让空状态撑出一个大空框、行数多时出现双滚动条
        self._rows_host = QWidget()
        self._rows_layout = QVBoxLayout(self._rows_host)
        self._rows_layout.setContentsMargins(0, 4, 0, 4)
        self._rows_layout.setSpacing(6)
        self.add_widget(self._rows_host)

        # ── 时间线视图容器（今日轴 / 本周列） ──
        self._timeline_host = QWidget()
        self._timeline_layout = QVBoxLayout(self._timeline_host)
        self._timeline_layout.setContentsMargins(0, 4, 0, 4)
        self.add_widget(self._timeline_host)
        self._timeline_host.setVisible(False)
        self._tl_date = date.today()
        self._tl_week = self._monday_of(date.today())
        self._tl_sig = None

        self._reload_plans()
        self._rebuild()
        self._refresh()


    # ---------- 行渲染 ----------

    def _rebuild(self):
        self._rebuilding = True
        try:
            self._row_cards = {}
            while self._rows_layout.count():
                item = self._rows_layout.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
            rows = sm.plan_rows(config_folder=self._config_folder)
            self._card_values = [tuple(row[key] for key in self._CARD_FIELDS) for row in rows]
            if not rows:
                # 空状态只给一行轻提示，不套卡片不撑高度
                hint = CaptionLabel("这个方案还没有计划——点右上角「新增计划」创建第一行；"
                                    "再到「任务」页开启「计划任务引擎」后才会自动执行。")
                hint.setWordWrap(True)
                self._rows_layout.addWidget(hint)
            for row in rows:
                self._rows_layout.addWidget(self._row_card(row))
            # 行结构变化（增删改）后，时间线视图下次显示/刷新时重绘
            self._tl_sig = None
        finally:
            self._rebuilding = False
        if self._view_combo.currentIndex() != 0 and self._timeline_host.isVisible():
            self._render_timeline()
        # 立即同步「接下来」条与行状态，不等 3 秒定时器
        self._refresh()

    def _row_card(self, row):
        """构建一张行卡片；动态字段状态登记到 self._row_cards 供 _refresh 刷新。"""
        card = CardWidget()
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 10, 12, 10)
        layout.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(10)
        switch = SwitchButton()
        switch.setOnText("启")
        switch.setOffText("停")
        switch.setChecked(bool(row.get("enabled")))
        switch.checkedChanged.connect(lambda on, rid=row.get("id"): self._toggle_row(rid, bool(on)))
        top.addWidget(switch)
        remark = str(row.get("remark") or "").strip()
        title = SubtitleLabel(remark or row.get("task", ""))
        title.setWordWrap(False)
        title.setMaximumWidth(340)
        title.setToolTip(row.get("task", ""))
        top.addWidget(title)
        if remark:
            task_label = CaptionLabel(row.get("task", ""))
            task_label.setMaximumWidth(200)
            top.addWidget(task_label)
        profile = str(row.get("profile") or "").strip()
        if profile:
            profile_label = CaptionLabel(f"档案：{profile}")
            profile_label.setMaximumWidth(220)
            profile_label.setToolTip(profile)
            top.addWidget(profile_label)
        top.addWidget(CaptionLabel(f"优先级 {row.get('priority', 20)}"))
        top.addStretch()
        run_btn = TransparentToolButton(FluentIcon.PLAY)
        run_btn.setToolTip("立即运行这一行")
        run_btn.clicked.connect(lambda _, rid=row.get("id"): self._run_row(rid))
        top.addWidget(run_btn)
        edit_btn = TransparentToolButton(FluentIcon.EDIT)
        edit_btn.setToolTip("编辑")
        edit_btn.clicked.connect(lambda _, rid=row.get("id"): self._edit_row(rid))
        top.addWidget(edit_btn)
        del_btn = TransparentToolButton(FluentIcon.DELETE)
        del_btn.setToolTip("删除")
        del_btn.clicked.connect(lambda _, rid=row.get("id"): self._delete_row(rid))
        top.addWidget(del_btn)
        layout.addLayout(top)

        bottom = QHBoxLayout()
        bottom.setSpacing(12)
        desc = CaptionLabel(sm.cron_describe(row.get("cron", "")))
        desc.setStyleSheet("color:" + themeColor().name())
        desc.setMaximumWidth(300)
        bottom.addWidget(desc)
        bottom.addStretch()
        schedule_info = CaptionLabel("")
        schedule_info.setMaximumWidth(360)
        bottom.addWidget(schedule_info)
        result_info = CaptionLabel("")
        bottom.addWidget(result_info)
        layout.addLayout(bottom)

        self._row_cards[row.get("id")] = {
            "switch": switch, "desc": desc, "schedule": schedule_info,
            "result": result_info, "row": row,
        }
        return card

    # ---------- 方案操作 ----------

    def _reload_plans(self):
        """方案下拉框同步磁盘数据（信号阻塞期间刷新，不触发切换）。"""
        data = sm.load_schedule(config_folder=self._config_folder)
        self._plan_ids = [p["id"] for p in data["plans"]]
        combo = self._plan_combo
        combo.blockSignals(True)
        combo.clear()
        combo.addItems([p["name"] for p in data["plans"]])
        active = data["active_id"]
        if active in self._plan_ids:
            combo.setCurrentIndex(self._plan_ids.index(active))
        combo.blockSignals(False)

    def _switch_plan(self, index):
        """切到所选方案：启用行 next_run 从现在重算（set_active_plan 内置）。"""
        if index < 0 or index >= len(self._plan_ids):
            return
        plan_id = self._plan_ids[index]
        data = sm.load_schedule(config_folder=self._config_folder)
        if plan_id == data.get("active_id"):
            return
        name = next((p["name"] for p in data["plans"] if p["id"] == plan_id), "")
        sm.set_active_plan(plan_id, config_folder=self._config_folder)
        self._rebuild()
        InfoBar.success(f"已切换到「{name}」", "该方案启用行的下次触发已从当前时间重新计算",
                        duration=2500, position=InfoBarPosition.TOP, parent=self)

    def _add_plan(self):
        default = f"方案 {len(self._plan_ids) + 1}"
        name = _prompt_name(self, "新建方案（一套独立的计划行）", default)
        if not name:
            return
        plan = sm.add_plan(name, config_folder=self._config_folder)
        sm.set_active_plan(plan["id"], config_folder=self._config_folder)
        self._reload_plans()
        self._rebuild()

    def _copy_plan(self):
        source = sm.active_plan(config_folder=self._config_folder)
        name = _prompt_name(self, f"复制方案「{source['name']}」为", f"{source['name']} 副本")
        if not name:
            return
        plan = sm.copy_plan(source["id"], name, config_folder=self._config_folder)
        if plan is None:
            InfoBar.warning("复制失败", "方案数据读取失败，请重试", duration=2500,
                            position=InfoBarPosition.TOP, parent=self)
            return
        sm.set_active_plan(plan["id"], config_folder=self._config_folder)
        self._reload_plans()
        self._rebuild()
        InfoBar.success("已复制", f"新方案「{plan['name']}」已创建并设为生效", duration=2500,
                        position=InfoBarPosition.TOP, parent=self)

    def _rename_plan(self):
        plan = sm.active_plan(config_folder=self._config_folder)
        name = _prompt_name(self, "重命名方案", plan["name"])
        if not name or name == plan["name"]:
            return
        sm.rename_plan(plan["id"], name, config_folder=self._config_folder)
        self._reload_plans()

    def _delete_plan(self):
        plan = sm.active_plan(config_folder=self._config_folder)
        box = MessageBox("删除方案？", f"将删除方案「{plan['name']}」及其 {len(plan['rows'])} 行计划。",
                         parent=self)
        box.yesButton.setText("删除")
        box.cancelButton.setText("取消")
        if box.exec() != QDialog.Accepted:
            return
        sm.delete_plan(plan["id"], config_folder=self._config_folder)
        self._reload_plans()
        self._rebuild()
        InfoBar.success("已删除", "计划与运行状态一并清除", duration=2000,
                        position=InfoBarPosition.TOP, parent=self)

    # ---------- 行操作 ----------

    def _toggle_row(self, row_id, on):
        row = self._row_by_id(row_id)
        if row is None:
            # 行已被外部改变（备份导入/切方案）：放弃本次开关，等 3 秒刷新重建
            return
        patch = {"enabled": bool(on)}
        if on:
            nxt = sm.compute_next_run(row)
            patch["next_run"] = sm.fmt_time(nxt) if nxt else ""   # 永不触发的 cron 保持停摆
        sm.update_row(row_id, patch, config_folder=self._config_folder)
        self._refresh()

    def _run_row(self, row_id):
        row = self._row_by_id(row_id)
        if row is None:
            return                    # 行已被外部改变（备份导入/切方案）：无事可做
        if not row.get("enabled"):
            InfoBar.warning("该行未启用", "先打开行开关再立即运行", duration=2000,
                            position=InfoBarPosition.TOP, parent=self)
            return
        sm.run_now(row_id, config_folder=self._config_folder)
        if not self._engine_on():
            InfoBar.warning("计划任务引擎未开启", "请到「任务」页开启后台触发任务「计划任务引擎」",
                            duration=3000, position=InfoBarPosition.TOP, parent=self)
        else:
            InfoBar.success("已触发", "引擎将在一秒内运行该行", duration=1500,
                            position=InfoBarPosition.TOP, parent=self)

    def _run_all_enabled(self):
        if not any(r.get("enabled") for r in sm.plan_rows(config_folder=self._config_folder)):
            InfoBar.warning("没有启用中的计划", "先打开至少一行的开关再立即运行", duration=2500,
                            position=InfoBarPosition.TOP, parent=self)
            return
        sm.run_now(config_folder=self._config_folder)
        if not self._engine_on():
            InfoBar.warning("计划任务引擎未开启", "请到「任务」页开启后台触发任务「计划任务引擎」",
                            duration=3000, position=InfoBarPosition.TOP, parent=self)
        else:
            InfoBar.success("已触发", "全部启用行将按优先级依次运行", duration=1500,
                            position=InfoBarPosition.TOP, parent=self)

    def _add_row(self):
        dlg = _RowEditor(parent=self)
        if dlg.exec() == QDialog.Accepted:
            sm.add_row(dlg.result_row(), config_folder=self._config_folder)
            self._rebuild()

    def _edit_row(self, row_id):
        row = self._row_by_id(row_id)
        if not row:
            return
        dlg = _RowEditor(parent=self, row=row)
        if dlg.exec() == QDialog.Accepted:
            sm.update_row(row_id, dlg.result_row(), config_folder=self._config_folder)
            self._rebuild()

    def _delete_row(self, row_id):
        row = self._row_by_id(row_id)
        task = (row or {}).get("task", "")
        box = MessageBox("删除计划？", f"将删除「{task}」这一行调度计划。", parent=self)
        box.yesButton.setText("删除")
        box.cancelButton.setText("取消")
        if box.exec() == QDialog.Accepted:
            sm.delete_row(row_id, config_folder=self._config_folder)
            self._rebuild()

    # ---------- 刷新 ----------

    def _upcoming_fires(self, count=3):
        """生效方案启用行接下来的运行，排序对齐引擎真实执行顺序。

        已到期（引擎开启即跑）排最前，内部按 (优先级, 行序)；未到期按
        (时刻, 优先级, 行序)。停摆行（next_run 为空 = cron 永不触发）不展示，
        以免伪造倒计时误导。
        """
        now = datetime.now()
        expired, upcoming = [], []
        for index, row in enumerate(sm.plan_rows(config_folder=self._config_folder)):
            if not row.get("enabled") or not row.get("task"):
                continue
            nxt = sm.parse_time(row.get("next_run", ""))
            if nxt is None:
                continue                        # 未排期/停摆：不伪造「接下来」
            priority = self._as_priority(row)
            entry = (priority, index)
            (expired if nxt <= now else upcoming).append((nxt, entry, row))
        expired.sort(key=lambda pair: pair[1])                # (优先级, 行序)
        upcoming.sort(key=lambda pair: (pair[0], pair[1]))    # (时刻, (优先级, 行序))
        ordered = [(nxt, row) for nxt, _entry, row in expired + upcoming]
        return ordered[:count]

    @staticmethod
    def _as_priority(row):
        try:
            return int(row.get("priority", 20))
        except (TypeError, ValueError):
            return 20

    def _update_next_strip(self, now):
        """「接下来」条：下一个任务/时刻/倒计时 + 之后的队列。"""
        fires = self._upcoming_fires(3)
        if not fires:
            self._next_main.setText("没有启用中的计划")
            self._next_more.setText("")
            return
        nxt, row = fires[0]
        name = (row.get("remark") or "").strip() or row.get("task", "")
        if nxt <= now:
            head = f"{name} —— 已到期，引擎开启后立即执行"
        else:
            head = f"{name} · {_when_words(nxt, now)}（{_in_words(nxt, now)}）"
        self._next_main.setText(head)
        self._next_main.setToolTip(row.get("task", ""))
        rest = " · ".join(
            f"{_when_words(t, now)} {(r.get('remark') or '').strip() or r.get('task', '')}"
            for t, r in fires[1:])
        self._next_more.setText(("之后 " + rest) if rest else "")
        self._next_more.setToolTip(rest)

    def _row_by_id(self, row_id):
        for row in sm.plan_rows(config_folder=self._config_folder):
            if row.get("id") == row_id:
                return row
        return None

    def _engine_on(self):
        task = self.executor.get_task_by_class(self._engine_cls()) if self.executor else None
        return bool(task is not None and getattr(task, "_enabled", False))

    @staticmethod
    def _engine_cls():
        from src.tasks.ScheduledTasksRunner import ScheduledTasksRunner
        return ScheduledTasksRunner

    def _refresh(self):
        if not self.isVisible():
            return
        self._profile_cache = {}   # 本轮档案名缓存（跨轮重读，避免备份导入后陈旧）
        now = datetime.now()
        # 引擎状态
        on = self._engine_on()
        self._engine_label.setText(
            "引擎状态：运行中（按计划自动执行）" if on
            else "引擎状态：已停止（到「任务」页开启「计划任务引擎」才会执行）")
        self._update_next_strip(now)
        # 方案列表/生效方案变化（备份导入等）→ 同步顶部下拉框（签名含方案名：重命名也要刷新下拉）
        data = sm.load_schedule(config_folder=self._config_folder)
        plan_sig = (tuple((p["id"], p.get("name")) for p in data["plans"]), data["active_id"])
        if plan_sig != self._plan_sig:
            self._plan_sig = plan_sig
            self._reload_plans()
        # 行状态：结构变化则整表重建，否则只刷新引擎写回的动态字段
        rows = sm.plan_rows(data, config_folder=self._config_folder)
        if [tuple(row[key] for key in self._CARD_FIELDS) for row in rows] != self._card_values:
            if not self._rebuilding:            # _rebuild 尾部的 _refresh 不许反向再重建
                self._rebuild()
            return
        for row in rows:
            card = self._row_cards[row["id"]]
            if row.get("enabled"):
                nxt = sm.parse_time(row.get("next_run", ""))
                if nxt is None:
                    schedule_text = "下次 未排期"
                elif nxt <= now:
                    schedule_text = "下次 已到期（引擎开启后立即执行）"
                else:
                    schedule_text = f"下次 {_when_words(nxt, now)}（{_in_words(nxt, now)}）"
            else:
                schedule_text = "停用中"
            parts = [schedule_text]
            if row.get("last_run"):
                parts.append(f"上次 {row['last_run']}")
            # 档案被删时在行上即时标出，让用户在触发前就能发现（档案名列表同轮按任务缓存）
            profile = str(row.get("profile") or "").strip()
            task_name = row.get("task", "")
            cache = self._profile_cache
            if profile and task_name not in cache:
                cache[task_name] = _profile_names(task_name, config_folder=self._config_folder)
            if profile and profile not in cache[task_name]:
                parts.append("档案不存在，触发时将跳过")
            card["schedule"].setText(" · ".join(parts))
            if row.get("last_run") or row.get("last_status"):
                status = _STATUS_TEXT.get(row.get("last_status", ""), "—")
                message = row.get("last_message") or ""
                card["result"].setText(f"上次结果：{status}" + (f"（{message}）" if message else ""))
            else:
                card["result"].setText("从未运行")
        # 时间线视图跟随引擎写回的数据变化重绘
        if self._view_combo.currentIndex() != 0 and self._timeline_host.isVisible():
            sig = tuple((r["id"], r.get("last_run"), r.get("next_run"), r.get("last_status")) for r in rows)
            if sig != self._tl_sig:
                self._tl_sig = sig
                self._render_timeline()

    @property
    def name(self):
        return "计划任务"
