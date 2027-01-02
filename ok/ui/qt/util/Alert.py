from PySide6.QtWidgets import QMessageBox

from ok.core.events import communicate as _default_communicate


def show_alert(title, message, og=None):
    # Create a QMessageBox
    msg = QMessageBox()

    # Set the title and message
    msg.setWindowTitle(title)
    msg.setText(message)

    if og is None:
        from ok import og
    msg.setWindowIcon(getattr(getattr(og, 'app', None), 'icon', None))

    # Add a confirm button
    msg.setStandardButtons(QMessageBox.Ok)

    # Show the message box
    msg.exec()


def alert_info(message, tray=False, show_tab=None, communicate=None):
    (communicate or _default_communicate).notification.emit(message, None, False, tray, show_tab, None, None)


def alert_error(message, tray=False, show_tab=None, communicate=None):
    (communicate or _default_communicate).notification.emit(message, None, True, tray, show_tab, None, None)
