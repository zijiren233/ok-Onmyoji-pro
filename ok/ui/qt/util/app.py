import sys

from PySide6.QtCore import Qt, QTranslator, QCoreApplication
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication

from ok import Logger
from ok.ui.qt import resources
from ok.ui.qt.common.config import cfg

logger = Logger.get_logger(__name__)

_translator = None


def install_translator(app):
    """Replace the installed Qt translator with one for ``cfg.language``; returns the locale."""
    global _translator
    if _translator is not None:
        app.removeTranslator(_translator)
        _translator.deleteLater()
        _translator = None
    locale = cfg.language.value
    translator = QTranslator(app)
    if translator.load(locale.name(), ":/i18n"):
        app.installTranslator(translator)
        _translator = translator
        logger.info(f"translator install success {locale}, {QCoreApplication.translate('MainWindow', 'Debug')}")
    else:
        translator.deleteLater()
        logger.info(f"No translation available for {locale}, falling back to English/default.")
    return locale


def sync_system_accent():
    """把 Windows 强调色喂给 kit 主题（壳与各实例窗口共用同一来源，取不到不动）。

    MainWindow 自身也会在主题同步时刷新强调色；提前在进程初始化时设一次，是为了
    嵌入壳的占位页等「任何实例窗口存在之前」的 UI 也用系统强调色而不是默认紫。
    """
    from ok.ui.qt.kit import theme
    color = None
    try:
        from ok.rotypes.Windows.UI.ViewManagement import UIColorType, get_color_value
        value = get_color_value(UIColorType.Accent)
        color = QColor(value.red, value.green, value.blue)
    except (ImportError, OSError, TypeError, AttributeError):
        pass
    if color is None and sys.platform == 'win32':
        try:
            import ctypes
            from ctypes import wintypes

            colorization_color = wintypes.DWORD()
            opaque_blend = wintypes.BOOL()
            if ctypes.windll.dwmapi.DwmGetColorizationColor(
                    ctypes.byref(colorization_color), ctypes.byref(opaque_blend)) == 0:
                argb = colorization_color.value
                color = QColor((argb >> 16) & 0xff, (argb >> 8) & 0xff, argb & 0xff)
        except (AttributeError, OSError):
            pass
    if color is not None and color.isValid():
        theme.set_accent(color)


def init_app_config():
    logger.debug(f'resources.qt_resource_name {resources.qt_resource_name} theme {cfg.theme_mode}')

    # 同进程嵌入模式（ok.embedded.InstanceRuntime）会多次进来：QApplication 全进程只允许
    # 一个，重复调用复用现有实例；High-DPI 属性仅在首次建 QApplication 前设置一次。
    app = QApplication.instance()
    created = app is None
    if created:
        app = QApplication(sys.argv)
        app.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
        app.setAttribute(Qt.AA_EnableHighDpiScaling)
        app.setAttribute(Qt.AA_UseHighDpiPixmaps)
        app.setAttribute(Qt.AA_DontCreateNativeWidgetSiblings)

    locale = install_translator(app)

    from ok.ui.qt.kit import Theme, theme
    theme.set_theme(Theme(cfg.theme_mode))
    theme.set_backdrop(cfg.backdrop)
    sync_system_accent()
    return app, locale


def show_info_bar(window, message, title=None, error=False):
    """Show a toast in ``window``; errors stay a little longer."""
    from ok.ui.qt.kit.feedback import show_toast
    if title is not None:
        title = QCoreApplication.translate('app', title)
    message = QCoreApplication.translate('app', message)
    return show_toast(window, message, title, tone="danger" if error else "neutral",
                      duration=8000 if error else 5000)


def get_localized_app_config(config, key):
    locale = cfg.language.value.name()

    if config.get(locale):
        config_dict = config.get(locale)
    else:
        config_dict = config.get('default')
    if config_dict:
        return config_dict.get(key)
