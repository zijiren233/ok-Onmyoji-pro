from PySide6.QtCore import QEvent, QObject, QTimer, Qt
from PySide6.QtWidgets import QApplication, QAbstractButton, QScroller, QWidget
from shiboken6 import isValid


_FAKE_RELEASE_COORDINATE_LIMIT = -1_000_000
# 手势结束后 Synthetic 释放事件才进队列：摘过滤器前留出这段窗口。
_GUARD_LINGER_MS = 300


class _TouchScrollClickGuard(QObject):
    """Discard the synthetic mouse release belonging to a touch drag.

    The filter is application-level, so it is only installed while a touch
    gesture is active (see :func:`enable_touch_scrolling`): a permanently
    installed Python filter taxes every event of the process, and heavy
    relayouts deliver them by the hundreds of thousands.
    """

    def __init__(self, scroll_area, scroller):
        super().__init__(scroll_area)
        self.scroll_area = scroll_area
        self.scroller = scroller
        self.dragged = False
        self._active = True
        self._installed = False
        scroller.stateChanged.connect(self._on_state_changed)
        scroll_area.destroyed.connect(self._deactivate)

    def _deactivate(self):
        # QObject destroys its children after emitting destroyed().  Until this
        # guard is deleted, QApplication can still call its global event filter
        # for teardown events even though the scroll area's C++ object is gone.
        self._active = False
        self._uninstall()

    def _install(self):
        if self._active and not self._installed and isValid(self.scroll_area):
            QApplication.instance().installEventFilter(self)
            self._installed = True

    def _uninstall(self):
        if self._installed:
            self._installed = False
            if QApplication.instance() is not None:
                QApplication.instance().removeEventFilter(self)

    def _on_state_changed(self, state):
        if state in (QScroller.State.Dragging, QScroller.State.Scrolling):
            self.dragged = True
            self._install()
        elif state == QScroller.State.Idle and self._installed:
            # The synthetic release lands after the gesture ends; linger a
            # moment so it is still seen (and swallowed) by the filter.
            QTimer.singleShot(_GUARD_LINGER_MS, self._uninstall)

    def _is_content_widget(self, obj):
        content = self.scroll_area.widget()
        return (
            content is not None
            and isinstance(obj, QWidget)
            and (obj is content or content.isAncestorOf(obj))
        )

    @staticmethod
    def _is_scroller_fake_release(event):
        position = event.globalPosition()
        return (
            position.x() < _FAKE_RELEASE_COORDINATE_LIMIT
            and position.y() < _FAKE_RELEASE_COORDINATE_LIMIT
        )

    @staticmethod
    def _reset_pressed_state(widget):
        if isinstance(widget, QAbstractButton):
            widget.setDown(False)
        if hasattr(widget, "isPressed"):
            widget.isPressed = False
            widget.update()

    def eventFilter(self, obj, event):
        # This guard is an application-level filter, so every event of every
        # widget comes through here. Heavy relayouts (a dock being floated or
        # docked back, window resizes) flood the queue with geometry and paint
        # events; the type gate must come before any object/ancestor walk.
        event_type = event.type()
        if event_type not in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
            return False
        if (
            not self._active
            or not isValid(self.scroll_area)
            or not isValid(self.scroller)
        ):
            return False

        if not self._is_content_widget(obj):
            return False

        if event_type == QEvent.Type.MouseButtonPress:
            if self.scroller.state() in (
                QScroller.State.Dragging,
                QScroller.State.Scrolling,
            ):
                return True
            # This is a new click rather than the release from the old drag.
            self.dragged = False
        elif event_type == QEvent.Type.MouseButtonRelease and self.dragged:
            if self._is_scroller_fake_release(event):
                # QScroller normally sends this release far outside the
                # widget to cancel a click. Some custom widgets emit clicked
                # on every release, so consume it and reset them explicitly.
                self._reset_pressed_state(obj)
            else:
                self.dragged = False
            event.accept()
            return True

        return False


def enable_touch_scrolling(scroll_area):
    """Enable touch scrolling without activating children after a drag."""
    viewport = scroll_area.viewport()
    viewport.setAttribute(Qt.WA_AcceptTouchEvents, True)
    QScroller.grabGesture(
        viewport,
        QScroller.ScrollerGestureType.TouchGesture,
    )
    scroller = QScroller.scroller(viewport)
    guard = _TouchScrollClickGuard(scroll_area, scroller)
    scroll_area._touch_scroll_click_guard = guard
