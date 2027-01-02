import os

from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QPixmap, QPainter, QPainterPath
from PySide6.QtWidgets import QWidget

from ok import og as _default_og


class ImageWidget(QWidget):
    cache = {}

    def __init__(self, image_path, parent=None, og=None):
        super().__init__(parent)
        self.og = og if og is not None else _default_og
        self.set_image_path(image_path)

    def set_image_path(self, image_path):
        if image_path in self.cache:
            self.image = self.cache[image_path]
        else:
            self.image = QPixmap(image_path)
            self.image = self.image.scaled(round(self.image.width() / 2),
                                           round(self.image.height() / 2),
                                           Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self.cache[image_path] = self.image

        self.setFixedSize(self.image.size())
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        path = QPainterPath()
        rect = QRectF(self.rect())
        radius = round(self.image.width() / 6)
        path.addRoundedRect(rect, radius, radius)
        painter.setClipPath(path)
        painter.drawPixmap(0, 0, self.image)

    @classmethod
    def check_exist(cls, image_path, og=None):
        ctx = og if og is not None else _default_og
        if image_path in cls.cache:
            return cls.cache.get(image_path)
        else:
            if os.path.exists(image_path):
                dpi = ctx.dpi_scaling
                image = QPixmap(image_path)
                image = image.scaled(round(image.width() / dpi),
                                     round(image.height() / dpi),
                                     Qt.KeepAspectRatio, Qt.SmoothTransformation)
                cls.cache[image_path] = image
            else:
                cls.cache[image_path] = False
