"""计划任务和批次编辑器共用的任务选择、档案选择和命名控件。"""
import re

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QDialog
from qfluentwidgets import CaptionLabel, LineEdit, MessageBoxBase, SubtitleLabel

from src.task_profiles import profile_store

DELETED_SUFFIX = "（已删除）"   # 配置档案占位后缀
REMOVED_SUFFIX = "（已移除）"   # 任务占位后缀
# 与 task_profiles.valid_profile_name 同口径的合法字符（中文/字母/数字/空格/_-()）
_NAME_KEEP_RE = re.compile(r"[^0-9A-Za-z \u4e00-\u9fff_\-()]")


class _NamePrompt(MessageBoxBase):
    """单行名称输入对话框。

    标题要自己画：MessageBoxBase 是盖住父窗口的无边框弹窗，setWindowTitle 设的窗口
    标题用户看不到——不画出来，弹出的就只有一个没有说明的输入框。
    """

    def __init__(self, parent=None, title="", default="", validator=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.validator = validator
        self.yesButton.setText("确定")
        self.cancelButton.setText("取消")
        if title:
            self.viewLayout.addWidget(SubtitleLabel(title))
        self.edit = LineEdit()
        self.edit.setText(default)
        self.viewLayout.addWidget(self.edit)
        self.error_label = CaptionLabel("")
        self.error_label.setWordWrap(True)
        self.error_label.setTextColor(QColor('#c42b1c'), QColor('#ff99a4'))
        self.error_label.hide()
        self.viewLayout.addWidget(self.error_label)

    def validate(self):
        """点「确定」时校验：不合法留在框里，把原因显示出来（validator 出异常按不合法处理，
        原因显示出来——静默 accept 会把坏名字存下去）。"""
        try:
            reason = self.validator(self.edit.text().strip()) if self.validator else None
        except Exception as e:
            reason = f'校验出错（{e}），请换一个名字'
        self.error_label.setText(reason or "")
        self.error_label.setVisible(bool(reason))
        return not reason


def prompt_name(parent, title, default="", validator=None):
    """弹出名称输入；取消或空白返回 None。validator(文本) 返回 None 表示合法、否则返回
    不合法的原因（点「确定」时不关框，原因显示在输入框下面）。"""
    dlg = _NamePrompt(parent, title, default, validator)
    if dlg.exec() == QDialog.Accepted:
        return dlg.edit.text().strip() or None
    return None


def list_profile_names(task_name, config_folder=None):
    """列出任务可用的配置档案名（批次任务的档案=批次名）；框架目录未就绪时返回空表。"""
    if not task_name:
        return []
    if not config_folder:
        from ok.util.config import Config
        config_folder = Config.config_folder or "configs"
    return profile_store(task_name, config_folder).list()


def sanitize_profile_default(name, fallback="我的档案"):
    """清洗默认档案名：去掉 valid_profile_name 不接受的字符（如任务名里的「、」），
    清洗后为空用 fallback。"""
    cleaned = _NAME_KEEP_RE.sub("", name or "").strip()
    return cleaned[:40] or fallback


def populate_profile_combo(combo, task_name, carry="", config_folder=None):
    """把实际档案名保存在 userData 中。已删除档案保留引用，并在显示名上注明。"""
    combo.blockSignals(True)
    combo.clear()
    combo.addItem("不使用档案（当前配置）", userData="")
    names = (list_profile_names(task_name, config_folder=config_folder)
             if config_folder else list_profile_names(task_name))
    for name in names:
        combo.addItem(name, userData=name)
    if carry and carry not in names:
        combo.addItem(f"{carry}{DELETED_SUFFIX}", userData=carry)
        combo.setCurrentIndex(combo.count() - 1)
    elif carry in names:
        combo.setCurrentIndex(names.index(carry) + 1)
    combo.blockSignals(False)


def preserve_missing_task(combo, task):
    """把原任务回填选中；已不在可选清单时以「{任务}（已移除）」占位保留。

    返回原任务是否仍在可选清单（False=占位态，保存前应经 parse_task_combo 还原）。"""
    if not task:
        return False
    items = [combo.itemText(i) for i in range(combo.count())]
    if task in items:
        combo.setCurrentText(task)
        return True
    combo.addItem(f"{task}{REMOVED_SUFFIX}")
    combo.setCurrentIndex(combo.count() - 1)
    return False


def parse_task_combo(text):
    """下拉任务文本还原：已移除占位 → 原任务名。"""
    if text.endswith(REMOVED_SUFFIX):
        return text[: -len(REMOVED_SUFFIX)]
    return text
