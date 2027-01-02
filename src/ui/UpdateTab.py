import datetime
import os
import subprocess
import sys

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import QApplication, QGridLayout, QHBoxLayout, QVBoxLayout, QWidget
from qfluentwidgets import (
    BodyLabel,
    CardWidget,
    CheckBox,
    ComboBox,
    FluentIcon,
    IndeterminateProgressBar,
    InfoBar,
    InfoBarPosition,
    LineEdit,
    MessageBox,
    PlainTextEdit,
    PrimaryPushButton,
    PushButton,
    SubtitleLabel,
    TitleLabel,
)

from ok import Config
from ok.gui.widget.CustomTab import CustomTab


class _Worker(QThread):
    finished_msg = Signal(bool, str, object)

    def __init__(self, fn, *args, parent=None, **kwargs):
        super().__init__(parent)
        self._fn = fn
        self._args = args
        self._kwargs = kwargs

    def run(self):
        try:
            res = self._fn(*self._args, **self._kwargs)
            self.finished_msg.emit(True, "完成", res)
        except Exception as e:
            self.finished_msg.emit(False, str(e), None)


class UpdateTab(CustomTab):
    """GUI 内置仓库/分支/Tag/Commit 切换与一键自动更新页签。"""

    _DEFAULT_CONFIG = {
        # 空 = 跟随系统代理（deploy 的 urllib 默认行为，读环境变量 + Windows 系统设置）；
        # 不把环境变量快照进配置，避免系统代理变化后界面还停留在旧值
        "proxy": "",
        "mirror": "",
        "auto_check_on_startup": True,
        "install_deps": False,
        "china_pypi": True,
    }

    def __init__(self):
        super().__init__()
        self.icon = FluentIcon.UPDATE
        self._worker = None
        self._root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        self._deploy = self._import_deploy()

        folder = self._config_folder()
        self._config_folder_bound = folder
        self.config = Config("UpdateTab", dict(self._DEFAULT_CONFIG), folder=folder)

        default_repo = getattr(self._deploy, "DEFAULT_REPO", "zijiren233/ok-Onmyoji-pro")
        default_branch = getattr(self._deploy, "DEFAULT_BRANCH", "full-fixed")
        if self._deploy:
            self._deploy.migrate_launcher_repo(self._root)
            state = self._deploy.load_state(self._root)
        else:
            state = {"repo": default_repo, "ref_type": "branch", "ref": default_branch, "commit": "", "updated_at": ""}

        self.add_widget(TitleLabel("版本与更新"))
        desc = BodyLabel("更新或切换版本时会保留配置、日志和截图。更新后重启应用即可生效。")
        desc.setWordWrap(True)
        self.add_widget(desc)

        # ---- 卡片 1：当前版本状态 ----
        status_card = CardWidget()
        status_lay = QVBoxLayout(status_card)
        status_lay.setContentsMargins(16, 12, 16, 12)
        status_lay.setSpacing(6)
        self.status_label = BodyLabel("")
        self.status_label.setWordWrap(True)
        status_lay.addWidget(self.status_label)
        self.progress_bar = IndeterminateProgressBar()
        self.progress_bar.setVisible(False)
        status_lay.addWidget(self.progress_bar)
        self.add_widget(status_card)
        self._refresh_status_label(state)

        # ---- 卡片 2：仓库与目标版本 ----
        repo_card = CardWidget()
        grid = QGridLayout(repo_card)
        grid.setContentsMargins(16, 14, 16, 14)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(1, 1)

        lbl_repo = BodyLabel("GitHub 仓库")
        lbl_repo.setFixedWidth(96)
        self.repo_edit = LineEdit()
        self.repo_edit.setText(state.get("repo", default_repo))
        self.repo_edit.setPlaceholderText("owner/repo 或 https://github.com/owner/repo")
        self.repo_edit.textChanged.connect(self._on_repo_changed)
        grid.addWidget(lbl_repo, 0, 0)
        grid.addWidget(self.repo_edit, 0, 1, 1, 2)

        lbl_ref = BodyLabel("目标版本")
        lbl_ref.setFixedWidth(96)
        ref_row = QHBoxLayout()
        ref_row.setSpacing(8)
        self.type_combo = ComboBox()
        self.type_combo.addItems(["branch", "tag", "commit"])
        self.type_combo.setFixedWidth(100)
        cur_type = state.get("ref_type", "branch")
        if cur_type in ("branch", "tag", "commit"):
            self.type_combo.setCurrentText(cur_type)
        ref_row.addWidget(self.type_combo)

        self.ref_edit = LineEdit()
        self.ref_edit.setText(state.get("ref", default_branch))
        self.ref_edit.setPlaceholderText("如 full-fixed / v1.5.0 / commit SHA")
        ref_row.addWidget(self.ref_edit, 1)

        self.fetch_btn = PushButton(FluentIcon.SYNC, "拉取远程列表")
        self.fetch_btn.clicked.connect(self._on_fetch_refs)
        ref_row.addWidget(self.fetch_btn)
        grid.addWidget(lbl_ref, 1, 0)
        grid.addLayout(ref_row, 1, 1, 1, 2)

        lbl_pick = BodyLabel("远程可选")
        lbl_pick.setFixedWidth(96)
        self.ref_combo = ComboBox()
        self.ref_combo.setPlaceholderText("点击「拉取远程列表」后可在此快速选择")
        self.ref_combo.textActivated.connect(self._on_pick_ref)
        grid.addWidget(lbl_pick, 2, 0)
        grid.addWidget(self.ref_combo, 2, 1, 1, 2)
        self.add_widget(repo_card)

        # ---- 卡片 3：网络与自动更新选项 ----
        opt_card = CardWidget()
        opt_grid = QGridLayout(opt_card)
        opt_grid.setContentsMargins(16, 14, 16, 14)
        opt_grid.setHorizontalSpacing(10)
        opt_grid.setVerticalSpacing(10)
        opt_grid.setColumnStretch(1, 1)

        lbl_proxy = BodyLabel("HTTP(S) 代理")
        lbl_proxy.setFixedWidth(96)
        self.proxy_edit = LineEdit()
        self.proxy_edit.setText(self.config.get("proxy", ""))
        self.proxy_edit.setPlaceholderText("留空 = 跟随系统代理（Clash 等系统代理自动生效）；自定义如 http://127.0.0.1:7897")
        self.proxy_edit.editingFinished.connect(self._save_prefs)
        opt_grid.addWidget(lbl_proxy, 0, 0)
        opt_grid.addWidget(self.proxy_edit, 0, 1)

        lbl_mirror = BodyLabel("GitHub 镜像")
        lbl_mirror.setFixedWidth(96)
        self.mirror_edit = LineEdit()
        self.mirror_edit.setText(self.config.get("mirror", ""))
        self.mirror_edit.setPlaceholderText("可选，如 https://gh-proxy.com/（留空直连）")
        self.mirror_edit.editingFinished.connect(self._save_prefs)
        opt_grid.addWidget(lbl_mirror, 1, 0)
        opt_grid.addWidget(self.mirror_edit, 1, 1)

        sw_row = QHBoxLayout()
        sw_row.setSpacing(20)

        self.auto_check_sw = CheckBox("启动时检查更新")
        self.auto_check_sw.setChecked(bool(self.config.get("auto_check_on_startup", True)))
        self.auto_check_sw.stateChanged.connect(self._save_prefs)
        sw_row.addWidget(self.auto_check_sw)

        self.deps_sw = CheckBox("更新后同步依赖")
        self.deps_sw.setChecked(bool(self.config.get("install_deps", False)))
        self.deps_sw.stateChanged.connect(self._save_prefs)
        sw_row.addWidget(self.deps_sw)

        self.china_sw = CheckBox("阿里云 PyPI 镜像")
        self.china_sw.setChecked(bool(self.config.get("china_pypi", True)))
        self.china_sw.stateChanged.connect(self._save_prefs)
        sw_row.addWidget(self.china_sw)
        sw_row.addStretch()
        opt_grid.addLayout(sw_row, 2, 0, 1, 2)
        self.add_widget(opt_card)

        # ---- 操作按钮区 ----
        btn_widget = QWidget()
        btn_row = QHBoxLayout(btn_widget)
        btn_row.setContentsMargins(0, 4, 0, 4)
        btn_row.setSpacing(10)

        self.check_btn = PrimaryPushButton(FluentIcon.UPDATE, "检查并更新")
        self.check_btn.clicked.connect(lambda: self._on_update(force=False))
        btn_row.addWidget(self.check_btn)

        self.force_btn = PushButton(FluentIcon.DOWNLOAD, "强制重新部署")
        self.force_btn.clicked.connect(self._on_force_update)
        btn_row.addWidget(self.force_btn)

        self.deps_btn = PushButton(FluentIcon.LIBRARY, "仅安装依赖")
        self.deps_btn.clicked.connect(self._on_install_deps)
        btn_row.addWidget(self.deps_btn)

        self.restart_btn = PushButton(FluentIcon.POWER_BUTTON, "重启生效")
        self.restart_btn.setToolTip("将关闭总控窗并重启")
        self.restart_btn.clicked.connect(self._on_restart)
        btn_row.addWidget(self.restart_btn)
        btn_row.addStretch()
        self.add_widget(btn_widget)

        # ---- 卡片 4：可滚动时间戳日志 ----
        log_card = CardWidget()
        log_lay = QVBoxLayout(log_card)
        log_lay.setContentsMargins(16, 12, 16, 12)
        log_lay.setSpacing(6)
        log_hdr = QHBoxLayout()
        log_hdr.addWidget(SubtitleLabel("操作日志"))
        log_hdr.addStretch()
        clear_btn = PushButton("清空")
        clear_btn.clicked.connect(lambda: self.log_box.clear())
        log_hdr.addWidget(clear_btn)
        log_lay.addLayout(log_hdr)

        self.log_box = PlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setFixedHeight(140)
        log_lay.addWidget(self.log_box)
        self.add_widget(log_card)

        self._append_log(f"就绪（网络：{self._proxy_label()}）。")
        if self.config.get("auto_check_on_startup", True) and self._deploy:
            QTimer.singleShot(2500, self, self._startup_check)

    def _config_folder(self):
        return getattr(self.executor, 'config_folder', None) if self.executor is not None else None

    @property
    def executor(self):
        return getattr(self, '_executor', None)

    @executor.setter
    def executor(self, value):
        self._executor = value
        folder = self._config_folder()
        # MainWindow 在构造后才注入 executor：目录首次落定时按本实例重绑偏好配置
        if value is not None and folder != getattr(self, '_config_folder_bound', None):
            self._config_folder_bound = folder
            self._rebind_config(folder)

    def _rebind_config(self, folder):
        self.config = Config("UpdateTab", dict(self._DEFAULT_CONFIG), folder=folder)
        if not hasattr(self, 'proxy_edit'):
            return
        widgets = (self.proxy_edit, self.mirror_edit, self.auto_check_sw, self.deps_sw, self.china_sw)
        for w in widgets:
            w.blockSignals(True)
        try:
            self.proxy_edit.setText(self.config.get("proxy", ""))
            self.mirror_edit.setText(self.config.get("mirror", ""))
            self.auto_check_sw.setChecked(bool(self.config.get("auto_check_on_startup", True)))
            self.deps_sw.setChecked(bool(self.config.get("install_deps", False)))
            self.china_sw.setChecked(bool(self.config.get("china_pypi", True)))
        finally:
            for w in widgets:
                w.blockSignals(False)

    @property
    def name(self):
        return "版本与更新"

    def _import_deploy(self):
        try:
            if self._root not in sys.path:
                sys.path.insert(0, self._root)
            import deploy as _dep
            return _dep
        except Exception as e:
            self.logger.warning(f"UpdateTab 导入 deploy.py 失败：{e}")
            return None

    def _append_log(self, msg):
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        self.log_box.appendPlainText(f"[{ts}] {msg}")

    def _save_prefs(self, *_):
        self.config["proxy"] = self.proxy_edit.text().strip()
        self.config["mirror"] = self.mirror_edit.text().strip()
        self.config["auto_check_on_startup"] = self.auto_check_sw.isChecked()
        self.config["install_deps"] = self.deps_sw.isChecked()
        self.config["china_pypi"] = self.china_sw.isChecked()

    def _proxy_label(self):
        """当前代理来源的中文描述（就绪日志与更新日志共用一套口径）。"""
        custom = self.proxy_edit.text().strip()
        return f"自定义代理 {custom}" if custom else "跟随系统代理"

    def _refresh_status_label(self, state):
        sha = (state.get("commit") or "")[:12]
        sha_txt = f" [{sha}]" if sha else ""
        upd = state.get("updated_at") or "未记录"
        self.status_label.setText(
            f"当前版本：{state.get('repo', '')} @ {state.get('ref_type', 'branch')}:{state.get('ref', '')}{sha_txt}  |  更新时间：{upd}"
        )

    def _set_busy(self, busy, msg=""):
        for w in (self.fetch_btn, self.check_btn, self.force_btn, self.deps_btn,
                  self.restart_btn, self.repo_edit, self.type_combo, self.ref_edit,
                  self.ref_combo, self.proxy_edit, self.mirror_edit):
            w.setEnabled(not busy)
        self.progress_bar.setVisible(busy)
        if msg:
            self._append_log(msg)

    def _start_worker(self, fn, callback, *args, **kwargs):
        if self._worker and self._worker.isRunning():
            self._append_log("已有操作正在进行，请稍候。")
            return False
        # 不设 parent：退出时运行中的 QThread 若挂在部件树上会随部件树析构，
        # 可能触发 qFatal；靠 finished→deleteLater 自清理，关窗时也不等待线程
        w = _Worker(fn, *args, **kwargs)
        self._worker = w
        w.finished_msg.connect(callback)
        w.finished.connect(w.deleteLater)
        w.finished.connect(self._clear_worker)
        w.start()
        return True

    def _clear_worker(self):
        """worker 结束后清引用（具名槽绑定 self：窗口销毁时 Qt 自动断连，避免野回调）。"""
        self._worker = None

    def _on_repo_changed(self, _text):
        self.ref_combo.blockSignals(True)
        self.ref_combo.clear()
        self.ref_combo.blockSignals(False)

    def _on_pick_ref(self, text):
        if text and ":" in text:
            t, r = text.split(":", 1)
            if t in ("branch", "tag"):
                self.type_combo.setCurrentText(t)
                self.ref_edit.setText(r)

    def _startup_check(self):
        if not self._deploy:
            return
        state = self._deploy.load_state(self._root)
        repo = state.get("repo", "")
        ref = state.get("ref", "")
        local_sha = state.get("commit", "")
        if not repo or not ref or not local_sha:
            return
        proxy = self.proxy_edit.text().strip() or None
        mirror = self.mirror_edit.text().strip() or None
        # 与手动入口同一机制：先占住 worker 名额，成功后才禁用控件，
        # 防止启动检查期间用户并发触发其他操作
        if self._start_worker(self._deploy.resolve_ref, self._after_startup_check,
                              repo, state.get("ref_type", "branch"), ref, proxy=proxy, mirror=mirror):
            self._set_busy(True, "正在检查更新...")

    def _after_startup_check(self, ok, _msg, remote_sha):
        self._set_busy(False)
        if not ok or not remote_sha or not self._deploy:
            return
        state = self._deploy.load_state(self._root)
        if state.get("commit") and remote_sha != state.get("commit"):
            self._append_log(f"检测到新提交 {remote_sha[:12]}（本地 {state['commit'][:12]}），可点击「检查并更新」升级。")
            InfoBar.info(
                title="发现新版本",
                content=f"{state.get('ref')} 有新提交 {remote_sha[:12]}，可在「版本与更新」页签一键更新。",
                orient=Qt.Horizontal,
                isClosable=True,
                position=InfoBarPosition.TOP_RIGHT,
                duration=6000,
                parent=self,
            )

    def _on_fetch_refs(self):
        if not self._deploy:
            self._append_log("未找到 deploy.py 模块。")
            return
        self._save_prefs()
        repo = self.repo_edit.text().strip()
        if not repo:
            self._append_log(f"请先填写 GitHub 仓库（如 {self._deploy.DEFAULT_REPO}）。")
            return
        proxy = self.proxy_edit.text().strip() or None
        # 先占住 worker 名额再进入忙碌态：被拒绝时绝不能把页面永久锁在忙碌
        if self._start_worker(self._deploy.list_remote_refs, self._after_fetch_refs, repo, proxy=proxy):
            self._set_busy(True, f"正在拉取 {repo} 的分支与 Tag 列表...")

    def _after_fetch_refs(self, ok, msg, res):
        self._set_busy(False)
        if not ok or not res:
            self._append_log(f"拉取失败：{msg}")
            return
        branches, tags = res
        if not branches and not tags:
            self._append_log("未获取到任何分支或 Tag（请检查仓库名或网络/代理设置）。")
            return
        items = [f"branch:{b}" for b in branches] + [f"tag:{t}" for t in tags]
        self.ref_combo.blockSignals(True)
        self.ref_combo.clear()
        self.ref_combo.addItems(items)
        self.ref_combo.setCurrentIndex(-1)
        self.ref_combo.blockSignals(False)
        self._append_log(f"拉取成功：共 {len(branches)} 个分支、{len(tags)} 个 Tag，可在上方下拉框快速选择。")

    def _on_force_update(self):
        box = MessageBox(
            "确认强制重新部署",
            "将无视本地版本号直接重新下载并覆盖代码文件（configs / logs / screenshots 会保留），是否继续？",
            self.window(),
        )
        if box.exec():
            self._on_update(force=True)

    def _on_update(self, force=False):
        if not self._deploy:
            self._append_log("未找到 deploy.py 模块。")
            return
        self._save_prefs()
        repo = self.repo_edit.text().strip()
        ref_type = self.type_combo.currentText()
        ref = self.ref_edit.text().strip()
        proxy = self.proxy_edit.text().strip() or None
        mirror = self.mirror_edit.text().strip()
        do_deps = self.deps_sw.isChecked()
        china = self.china_sw.isChecked()
        if not repo or not ref:
            self._append_log("请先填写仓库与目标分支/Tag/Commit。")
            return

        def _task():
            updated = self._deploy.deploy_ref(
                self._root, repo, ref_type, ref, proxy=proxy, mirror=mirror, force=force
            )
            if updated and do_deps:
                self._deploy.install_deps(self._root, china=china, proxy=proxy)
            return updated

        action = "强制部署" if force else "检查并更新"
        # 先占住 worker 名额再进入忙碌态：被拒绝时保持页面可操作
        if self._start_worker(_task, self._after_update):
            self._set_busy(True, f"正在{action} {repo} @ {ref_type}:{ref} ...")

    def _after_update(self, ok, msg, updated):
        self._set_busy(False)
        if not ok:
            self._append_log(f"更新失败：{msg}")
            InfoBar.error("更新失败", msg, position=InfoBarPosition.TOP_RIGHT, duration=5000, parent=self)
            return
        if updated is None:
            message = "无法确认远端版本，请检查网络、代理和目标版本后重试。"
            self._append_log(message)
            InfoBar.warning("版本检查失败", message, position=InfoBarPosition.TOP_RIGHT, duration=5000, parent=self)
            return
        state = self._deploy.load_state(self._root)
        self._refresh_status_label(state)
        if updated:
            self._append_log("更新完成！请点击「重启生效」（将关闭总控窗并重启）以加载最新代码。")
            InfoBar.success("更新完成", "请点击「重启生效」加载最新代码（将关闭总控窗并重启）。",
                            position=InfoBarPosition.TOP_RIGHT, duration=5000, parent=self)
        else:
            self._append_log("当前已是最新版本，无需更新。")
            InfoBar.info("已是最新", "当前版本与远程一致，无需更新。", position=InfoBarPosition.TOP_RIGHT, duration=3000, parent=self)

    def _on_install_deps(self):
        if not self._deploy:
            self._append_log("未找到 deploy.py 模块。")
            return
        self._save_prefs()
        china = self.china_sw.isChecked()
        proxy = self.proxy_edit.text().strip() or None
        # 先占住 worker 名额再进入忙碌态：被拒绝时保持页面可操作
        if self._start_worker(self._deploy.install_deps, self._after_deps, self._root,
                              china=china, proxy=proxy):
            self._set_busy(True, f"正在安装/更新依赖（{'阿里云镜像' if china else '官方 PyPI'}）...")

    def _after_deps(self, ok, msg, _res):
        self._set_busy(False)
        if ok:
            self._append_log("依赖安装完成。")
            InfoBar.success("依赖安装完成", "Python 依赖已更新。", position=InfoBarPosition.TOP_RIGHT, duration=4000, parent=self)
        else:
            self._append_log(f"依赖安装失败：{msg}")
            InfoBar.error("依赖安装失败", msg, position=InfoBarPosition.TOP_RIGHT, duration=5000, parent=self)

    def _on_restart(self):
        if self._worker and self._worker.isRunning():
            self._append_log("后台任务正在执行，请等待完成后再重启。")
            return
        self._save_prefs()
        # 壳级重启：优先调总控窗重启入口；总控窗未提供时保存布局，无参裸启动拉起新壳再退出
        try:
            from src.shell import shell_app
            shell = shell_app.shell_window()
        except Exception:
            shell = None
        if shell is not None:
            restart_fn = getattr(shell, "restart", None)
            if callable(restart_fn):
                restart_fn()
                return
            save_layout = getattr(shell, "save_layout", None)
            if callable(save_layout):
                save_layout()
        main_py = os.path.join(self._root, "main.py")
        if not os.path.exists(main_py):
            self._append_log("未找到 main.py，请手动重启程序。")
            return
        # 无参裸启动进入总控窗，不再透传旧进程参数；沿用伪装解释器名
        try:
            from src.instances import ensure_disguised_exe
            exe = ensure_disguised_exe() or sys.executable
        except Exception:
            exe = sys.executable
        args = [exe, main_py]
        subprocess.Popen(args, cwd=self._root,
                         creationflags=subprocess.CREATE_NO_WINDOW
                         if sys.platform == "win32" else 0)
        app = QApplication.instance()
        if app:
            app.quit()
        else:
            os._exit(0)
