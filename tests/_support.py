"""Shared setup for tests that use the installed ok-script framework."""

import atexit
from functools import cache
from importlib import import_module
from importlib.util import find_spec
import os
from pathlib import Path
import sys
from unittest import skipUnless


def _load_framework():
    need_path = find_spec("ok") is None or find_spec("pyappify") is None
    if need_path and (local_app_data := os.environ.get("LOCALAPPDATA")):
        installed = Path(local_app_data) / "ok-Onmyoji" / "data" / "apps" / "ok-Onmyoji" / "working"
        if (installed / "ok").is_dir() or (installed / "pyappify").is_dir():
            sys.path.append(str(installed))
    return import_module("ok") if find_spec("ok") else None


ok = _load_framework()
OK_AVAILABLE = ok is not None
requires_ok = skipUnless(OK_AVAILABLE, "需要 ok-script 框架")


@cache
def offscreen_app():
    """Keep Qt alive across test classes and shut it down before Python releases its wrappers."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])

    def shutdown():
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.shutdown()

    atexit.register(shutdown)
    return app
