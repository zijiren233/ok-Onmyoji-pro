# Compatibility shim for the old ok.device.capture module.
from ok.device.capture_methods import *  # noqa: F401,F403


def __getattr__(name):
    if name == "render_full":
        # render_full 已是各采集方法实例属性（BaseCaptureMethod 默认 False）；
        # 模块级兼容读取退回缺省值，真实取值走 capture_method.render_full
        return False
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
