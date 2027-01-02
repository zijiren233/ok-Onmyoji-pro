"""「多开助手」页：按名字管理多开窗口（列出 / 新建 / 打开 / 停止 / 改名 / 删除）。

每个总控窗里的实例 UI 都带这一页（custom_tabs），管理的是壳内全部实例：数据层
（目录/名字/回收站）在 src/instances.py，运行态在同进程壳的注册表里（不再轮询
进程与互斥量——本页属于哪个实例由 executor 的 config.instance_id 给出）。
"""
from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QDialog, QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget
from qfluentwidgets import (
    BodyLabel, CaptionLabel, CardWidget, FluentIcon, InfoBar, InfoBarPosition, LineEdit,
    MessageBox, PrimaryPushButton, PushButton, SubtitleLabel, TitleLabel,
    TransparentToolButton, themeColor,
)

from ok.gui.widget.CustomTab import CustomTab
from src import instances
from src.ui.common import prompt_name

REFRESH_MS = 1000

# 各运行状态的行内文案：(状态标签, 按钮文字)；按钮隐藏的状态文字为空
_STATE_TEXT = {
    'current': ('当前窗口', ''),
    'running': ('运行中', '切换过去'),
    'stopped': ('未启动', '启动'),
}


class MyTab(CustomTab):

    def __init__(self):
        super().__init__()
        self.icon = FluentIcon.FLAG
        self._current_id = None
        self._rows = {}        # {编号: 行内动态控件}
        self._setup_ui()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(REFRESH_MS)
        self._refresh()

    @property
    def current_id(self):
        # custom_tabs 由 MainWindow 在构造后注入 executor：按需读所属实例编号
        executor = self.executor
        if executor is not None and getattr(executor, 'config', None):
            return executor.config.get('instance_id', 1)
        return self._current_id if self._current_id is not None else 1

    @current_id.setter
    def current_id(self, value):
        self._current_id = value

    @property
    def executor(self):
        return getattr(self, '_executor', None)

    @executor.setter
    def executor(self, value):
        self._executor = value
        if value is not None and hasattr(self, '_rows') and self.isVisible():
            self._refresh()

    @property
    def name(self):
        return "多开助手"

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh()          # 切到本页立刻对一次账，不等下一个整秒

    def _shell(self):
        from src.shell import shell_app
        return shell_app.shell_window()

    def _states(self, insts):
        """各实例的运行状态：current=本页所属 / running=壳内已加载 / stopped=未加载。"""
        shell = self._shell()
        states = {}
        for inst in insts:
            if inst.id == self.current_id:
                state = 'current'
            elif shell is not None and shell._tracks.get(inst.id, {}).get('runtime') is not None:
                state = 'running'
            else:
                state = 'stopped'
            states[inst.id] = state
        return states

    def _setup_ui(self):
        header = QWidget()
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(8)
        header_layout.addWidget(TitleLabel("多开助手"))
        intro = BodyLabel("每个账号一个 Tab：数据与任务配置按窗口各自保存，都跑在同一个总控窗里。"
                          "双击桌面图标打开的就是总控窗，这里可以新建、切换、停止和删除窗口。")
        intro.setWordWrap(True)
        header_layout.addWidget(intro)

        controls = QWidget()
        row = QHBoxLayout(controls)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.name_edit = LineEdit()
        self.name_edit.setPlaceholderText("新窗口名称")
        self.name_edit.setMaxLength(instances.MAX_NAME_LEN)
        self.name_edit.returnPressed.connect(self._create)
        row.addWidget(self.name_edit, 1)
        self.create_btn = PrimaryPushButton(FluentIcon.ADD, "新建并打开")
        self.create_btn.clicked.connect(self._create)
        row.addWidget(self.create_btn)
        header_layout.addWidget(controls)
        self.add_widget(header)

        self._rows_host = QWidget()
        self._rows_layout = QVBoxLayout(self._rows_host)
        self._rows_layout.setContentsMargins(0, 4, 0, 4)
        self._rows_layout.setSpacing(6)
        self.add_widget(self._rows_host)

    # ---------- 列表渲染 ----------

    def _refresh(self):
        """每秒对账：实例有增删、改名（含别的 Tab 做的）就重建列表，否则只更新状态变了的行。"""
        try:
            insts = instances.list_instances()
            states = self._states(insts)
            rows = self._rows
            renamed = any(rows[inst.id]['inst'].name != inst.name for inst in insts if inst.id in rows)
            if set(states) != set(rows) or renamed:
                self._rebuild(insts, states)
                return
            for instance_id, state in states.items():
                self._apply(rows[instance_id], state)
        except Exception as e:       # 对账失败不能让定时器槽断掉，下一拍再试
            self.logger.error(f"多开列表刷新失败：{e}")

    def _tick(self):
        if self.isVisible():
            self._refresh()

    def _rebuild(self, insts, states):
        while self._rows_layout.count():
            item = self._rows_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._rows = {}
        for inst in insts:
            row = self._row(inst)
            self._rows[inst.id] = row
            self._rows_layout.addWidget(row['card'])
            self._apply(row, states[inst.id])

    def _row(self, inst):
        """一张实例行的全部控件；动态文字由 _apply 按运行状态填。"""
        card = CardWidget()
        # CardWidget 纵向默认可拉伸，会被页面布局撑高；锁定为跟随内容
        card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        layout = QHBoxLayout(card)
        layout.setContentsMargins(14, 8, 12, 8)
        layout.setSpacing(10)
        title = SubtitleLabel(inst.name)
        title.setToolTip(inst.name)
        layout.addWidget(title)
        status = CaptionLabel("")
        layout.addWidget(status)
        layout.addStretch()
        number = CaptionLabel(f"编号 {inst.id}")
        number.setToolTip(f"配置目录 {instances.config_folder(inst.id)}，日志 logs/{inst.id}/")
        layout.addWidget(number)
        open_btn = PushButton("")
        open_btn.clicked.connect(lambda _, i=inst.id: self._open(i))
        layout.addWidget(open_btn)
        stop_btn = PushButton("停止")
        stop_btn.clicked.connect(lambda _, i=inst.id: self._stop(i))
        layout.addWidget(stop_btn)
        rename_btn = TransparentToolButton(FluentIcon.EDIT)
        rename_btn.clicked.connect(lambda _, i=inst.id: self._rename(i))
        layout.addWidget(rename_btn)
        delete_btn = TransparentToolButton(FluentIcon.DELETE)
        delete_btn.clicked.connect(lambda _, i=inst.id: self._delete(i))
        delete_btn.setVisible(inst.id != 1)
        layout.addWidget(delete_btn)
        return {'inst': inst, 'card': card, 'title': title, 'status': status, 'open': open_btn,
                'stop': stop_btn, 'rename': rename_btn, 'delete': delete_btn, 'state': None}

    def _apply(self, row, state):
        """把运行状态落到行上：状态文字、按钮文字与可用性。状态没变则不动。"""
        if row['state'] == state:
            return
        row['state'] = state
        status_text, open_text = _STATE_TEXT[state]
        active = state != 'stopped'
        row['status'].setText(status_text)
        # 标签自带的主题感知配色（明暗各一）：手写样式表再清空会让暗色主题下的文字变黑
        if active:
            row['status'].setTextColor(themeColor(), themeColor())
        else:
            row['status'].setTextColor(QColor(0, 0, 0, 150), QColor(255, 255, 255, 150))
        row['open'].setText(open_text)
        row['open'].setVisible(bool(open_text))
        # 运行中的窗口改名后会即时换标题（壳内同步），随时可改
        row['rename'].setEnabled(True)
        row['rename'].setToolTip('改名')
        row['delete'].setEnabled(state == 'stopped')
        row['delete'].setToolTip('删除' if state == 'stopped' else '这个窗口正在运行，先停止再删除')
        row['stop'].setVisible(state == 'running')

    # ---------- 操作 ----------

    def _create(self):
        name = self.name_edit.text()
        try:
            inst = instances.create_instance(name)
        except ValueError as e:
            InfoBar.error("这个名字用不了", str(e), position=InfoBarPosition.TOP, duration=4000, parent=self)
            self.name_edit.setFocus()
            return
        except OSError as e:
            InfoBar.error("新建失败", str(e), position=InfoBarPosition.TOP, duration=5000, parent=self)
            return
        self.name_edit.clear()
        self.logger.info(f"新建实例 #{inst.id}：{inst.name}")
        shell = self._shell()
        if shell is not None:
            shell._add_instance(inst.id)
            shell.start_instance(inst.id)
            shell.focus_instance(inst.id)
        self._refresh()

    def _open(self, instance_id):
        shell = self._shell()
        if shell is None:
            return
        row = self._rows.get(instance_id)
        if shell._tracks.get(instance_id, {}).get('runtime') is not None:
            shell.focus_instance(instance_id)
            self.logger.info(f"切到实例 #{instance_id} 的 Tab")
        elif row is not None and row['state'] == 'stopped':
            shell.start_instance(instance_id)
            shell.focus_instance(instance_id)
            self.logger.info(f"启动实例 #{instance_id}")

    def _stop(self, instance_id):
        shell = self._shell()
        if shell is None:
            return
        shell.stop_instance(instance_id)
        self.logger.info(f"停止实例 #{instance_id}")
        self._refresh()

    def _rename(self, instance_id):
        row = self._rows[instance_id]
        current = row['inst'].name
        others = [i.name for i in instances.list_instances() if i.id != instance_id]

        def check(text):
            return instances.name_error(text, others, instance_id)

        name = prompt_name(self, f"给窗口「{current}」改个名字", current, validator=check)
        if not name or name == current:
            return
        try:
            inst = instances.rename_instance(instance_id, name)
        except (OSError, ValueError) as e:
            InfoBar.error("改名失败", str(e), position=InfoBarPosition.TOP, duration=4000, parent=self)
            return
        self.logger.info(f"实例 #{instance_id} 改名：{current} → {inst.name}")
        # 壳内即时同步：Dock 标题、占位页、运行中的窗口标题（gui_title）一起换
        shell = self._shell()
        if shell is not None:
            shell.refresh_name(instance_id)
        self._refresh()

    def _delete(self, instance_id):
        row = self._rows[instance_id]
        name = row['inst'].name
        box = MessageBox(f"删除窗口「{name}」？",
                         "它的全部设置（任务配置、计划任务、一键多任务批次、收藏）会一起放进回收站"
                         f"（回收站里按目录名「instance_{instance_id}」显示），"
                         "需要的话能从回收站找回。", parent=self)
        box.yesButton.setText("删除")
        box.cancelButton.setText("取消")
        if box.exec() != QDialog.Accepted:
            return
        try:
            done = instances.remove_instance(instance_id)
        except (OSError, ValueError) as e:
            InfoBar.error("删除失败", str(e), position=InfoBarPosition.TOP, duration=6000, parent=self)
            return
        if done:
            self.logger.info(f"删除实例 #{instance_id}：{name}（已进回收站）")
            InfoBar.success("已删除", f"窗口「{name}」的全部设置已放进回收站",
                            position=InfoBarPosition.TOP, duration=4000, parent=self)
            shell = self._shell()
            if shell is not None:
                shell._drop_instance_track(instance_id)
        else:
            InfoBar.error("删除失败", "目录还在原处，请先关掉正在使用它的程序再试",
                          position=InfoBarPosition.TOP, duration=6000, parent=self)
        self._refresh()
