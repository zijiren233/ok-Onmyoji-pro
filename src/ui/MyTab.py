"""「多开助手」页：按名字管理多开窗口（列出 / 新建 / 打开 / 改名 / 删除）。

一实例一进程，配置落各自的 configs 目录、互不影响；编号只是目录名，给人看的是名字
（窗口标题「ok-Onmyoji · 名字」）。数据与运行锁在 src/instances.py，本页只管界面：
运行状态每秒从命名互斥量读一次——进程退出即自动变回「未启动」，不需要谁通知谁。
"""
import time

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
from src.config import config
from src.ui.common import prompt_name

REFRESH_MS = 1000
# 启动后这么长时间内退出才报「启动失败」；之后的退出是正常关闭或运行中出了别的事
LAUNCH_FAIL_WINDOW = 15

# 各运行状态的行内文案：(状态标签, 按钮文字)；按钮隐藏的状态文字为空
_STATE_TEXT = {
    'current': ('当前窗口', ''),
    'running': ('运行中', '切换过去'),
    'starting': ('启动中…', '启动中…'),
    'stopped': ('未启动', '打开'),
}


class MyTab(CustomTab):

    def __init__(self):
        super().__init__()
        self.icon = FluentIcon.FLAG
        self.current_id = config.get('instance_id', 1)
        self._procs = {}       # 本窗口启动的子进程 {编号: Popen}：用来发现「一启动就退出」
        self._proc_starts = {}  # 各自的启动时刻：区分启动失败与之后的正常关闭/异常退出
        self._rows = {}        # {编号: 行内动态控件}
        self._setup_ui()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(REFRESH_MS)
        self._refresh()

    @property
    def name(self):
        return "多开助手"

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh()          # 切到本页立刻对一次账，不等下一个整秒

    def _tick(self):
        """定时对账只在本页显示时做：实例名文件每秒读一遍没有意义，页面收在后面时不读盘。"""
        if self.isVisible():
            self._refresh()

    def _setup_ui(self):
        header = QWidget()
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(8)
        header_layout.addWidget(TitleLabel("多开助手"))
        intro = BodyLabel("每个账号使用独立窗口。设置、计划任务和日志按窗口保存。双击桌面图标打开的就是总控窗：全部窗口收进 Tab，可拖出成独立浮窗。")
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
        self.shell_btn = PushButton(FluentIcon.LAYOUT, "总控窗")
        self.shell_btn.setToolTip("单窗口多 Tab 管理全部窗口，Tab 可拖出成独立浮窗")
        self.shell_btn.clicked.connect(self._open_shell)
        row.addWidget(self.shell_btn)
        header_layout.addWidget(controls)
        self.add_widget(header)

        self._rows_host = QWidget()
        self._rows_layout = QVBoxLayout(self._rows_host)
        self._rows_layout.setContentsMargins(0, 4, 0, 4)
        self._rows_layout.setSpacing(6)
        self.add_widget(self._rows_host)

    # ---------- 列表渲染 ----------

    def _states(self, insts):
        """各实例的运行状态：current=本窗口 / running=别的进程在跑 / starting=正在启动 /
        stopped=未启动。"""
        states = {}
        for inst in insts:
            if inst.id == self.current_id:
                state = 'current'
            elif instances.is_instance_live(inst.id):
                state = 'running'
            elif inst.id in self._procs or instances.is_instance_running(inst.id):
                state = 'starting'       # 本窗口刚启动，或别的窗口正在启动（启动位被占）
            else:
                state = 'stopped'
            states[inst.id] = state
        return states

    def _refresh(self):
        """每秒对账：启动中的实例等到它拿到锁（或进程退出）就放掉启动位；实例有增删、
        改名（含别的窗口做的）就重建列表，否则只更新状态变了的行。"""
        try:
            for instance_id in list(self._procs):
                proc = self._procs[instance_id]
                code = proc.poll()
                if code is None and not instances.is_instance_live(instance_id):
                    continue
                del self._procs[instance_id]
                started = self._proc_starts.pop(instance_id, None)
                instances.end_starting(instance_id)
                if code not in (None, 0):
                    name = instances.load_instance_name(instance_id)
                    if code == 2:
                        # 守卫拦下的重复启动（极窄竞态：点开瞬间它被别处拉起），提示不同
                        InfoBar.warning("已经在运行", f"窗口「{name}」刚刚已在别处打开，"
                                        "请从任务栏切换过去",
                                        position=InfoBarPosition.TOP, duration=5000, parent=self)
                    elif started is not None and time.monotonic() - started < LAUNCH_FAIL_WINDOW:
                        self.logger.error(f"实例 #{instance_id} 启动后即退出，代码 {code}")
                        InfoBar.error("启动失败", f"窗口「{name}」打开后马上退出了（代码 {code}），"
                                      f"原因见 logs/{instance_id}/ok-script.log",
                                      position=InfoBarPosition.TOP, duration=8000, parent=self)
                    else:
                        # 跑了一阵之后才退出（正常关闭代码是 0，走不到这里）：不是启动失败
                        self.logger.info(f"实例 #{instance_id} 的窗口已退出（代码 {code}）")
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
        rename_btn = TransparentToolButton(FluentIcon.EDIT)
        rename_btn.clicked.connect(lambda _, i=inst.id: self._rename(i))
        layout.addWidget(rename_btn)
        delete_btn = TransparentToolButton(FluentIcon.DELETE)
        delete_btn.clicked.connect(lambda _, i=inst.id: self._delete(i))
        delete_btn.setVisible(inst.id != 1)
        layout.addWidget(delete_btn)
        return {'inst': inst, 'card': card, 'title': title, 'status': status, 'open': open_btn,
                'rename': rename_btn, 'delete': delete_btn, 'state': None}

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
        row['open'].setEnabled(state != 'starting')
        # 运行中的窗口标题还是旧名字，改了名会对不上：先关掉再改；本窗口自己改名是即时生效的
        locked = state in ('running', 'starting')
        row['rename'].setEnabled(not locked)
        row['rename'].setToolTip('改名' if not locked else '这个窗口正在运行，先关掉它再改名')
        row['delete'].setEnabled(state == 'stopped')
        row['delete'].setToolTip('删除' if state == 'stopped' else '这个窗口正在运行，先关掉它再删除')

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
        self._launch(inst)

    def _launch(self, inst):
        """启动一个未在运行的实例：先占启动位（别的窗口这期间不会重复启动），再拉起进程。"""
        if not instances.begin_starting(inst.id):
            InfoBar.warning("正在启动", f"窗口「{inst.name}」已经在打开了，稍等片刻",
                            position=InfoBarPosition.TOP, duration=3000, parent=self)
            return
        try:
            proc = instances.launch_instance(inst.id)
        except OSError as e:
            instances.end_starting(inst.id)
            InfoBar.error("启动失败", str(e), position=InfoBarPosition.TOP, duration=5000, parent=self)
            return
        self._procs[inst.id] = proc
        self._proc_starts[inst.id] = time.monotonic()
        self.logger.info(f"启动实例 #{inst.id}：{inst.name}")
        # 先对账：一启动就退出的直接报失败，不再报「正在打开」
        self._refresh()
        if inst.id in self._procs:
            InfoBar.success("正在打开", f"窗口「{inst.name}」正在启动…",
                            position=InfoBarPosition.TOP, duration=2500, parent=self)

    def _open_shell(self):
        """打开总控窗（单窗口多 Tab 管理全部窗口）；已在跑时它自己会激活既有窗口后退出。"""
        try:
            instances.launch_shell()
        except OSError as e:
            InfoBar.error("打开失败", str(e), position=InfoBarPosition.TOP, duration=5000, parent=self)
            return
        self.logger.info("打开总控窗")

    def _open(self, instance_id):
        row = self._rows[instance_id]
        # 点下去那一刻再核一次锁：行上的状态最多是一秒前的，别拿旧状态去起第二个进程；
        # 未运行时的重复启动由启动位互斥量仲裁（_launch 里占不到会提示「正在启动」）
        if instances.is_instance_live(instance_id):
            if instances.activate_instance(instance_id):
                self.logger.info(f"切到实例 #{instance_id} 的窗口")
            else:
                InfoBar.info("已在运行", f"窗口「{row['inst'].name}」已经在运行"
                                          "（可能还在启动），请从任务栏切换过去",
                             position=InfoBarPosition.TOP, duration=4000, parent=self)
        elif row['state'] == 'stopped':
            self._launch(row['inst'])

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
            # 对话框关掉之后的变数：名字被别的窗口抢注、它刚被启动（数据层按锁拒）、盘上出错
            InfoBar.error("改名失败", str(e), position=InfoBarPosition.TOP, duration=4000, parent=self)
            return
        self.logger.info(f"实例 #{instance_id} 改名：{current} → {inst.name}")
        if instance_id == self.current_id:
            self._retitle(inst.name)
        self._refresh()

    def _retitle(self, name):
        """本窗口自己改名：标题即时换新。框架只在启动时读一次 gui_title 来设窗口标题与
        标题栏，这两处手动改；启动条的按钮文字每秒重读 gui_title，改字典即可。"""
        from ok import og
        old = config.get('gui_title') or ''
        new = instances.window_title(name)
        window = getattr(og.app, 'main_window', None)
        if window is not None:
            full = window.windowTitle()
            if full.startswith(old):        # 标题后面还带着版本号等后缀，只换前半段
                window.setWindowTitle(new + full[len(old):])
            window.title_bar.set_title(new)
        config['gui_title'] = new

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
        else:
            InfoBar.error("删除失败", "目录还在原处，请先关掉正在使用它的程序再试",
                          position=InfoBarPosition.TOP, duration=6000, parent=self)
        self._refresh()
