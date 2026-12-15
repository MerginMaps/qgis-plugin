# GPLv3 license
# Copyright Lutra Consulting Limited

"""Preview of a saved signature in the attribute form."""

import os

from qgis.PyQt.QtCore import Qt, QSize, QDateTime
from qgis.PyQt.QtGui import QImage, QPixmap
from qgis.PyQt.QtWidgets import QLabel, QSizePolicy

PREVIEW_HEIGHT = 120


class SignaturePreview(QLabel):
    """
    Shows the saved signature image. The stock attachment preview downscales the (large) image with a fast, low
    quality filter which makes thin strokes break up, so the image is smoothly rescaled for the label size and screen
    here.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._image = None
        self.setFixedHeight(PREVIEW_HEIGHT)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        # ignore the pixmap size hint, otherwise the label would shrink with every refresh
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def set_path(self, path):
        """Shows the image, returns whether it was found and could be read."""
        image = QImage(path) if path and os.path.isfile(path) else None
        self._image = image if image is not None and not image.isNull() else None
        self._refresh()
        return self._image is not None

    def created(self):
        """
        Time the shown signature was created, from the "Creation Time" PNG text chunk, in local time. Invalid when
        there is no image or the image has no such chunk: the file time is not used, as syncing changes it.
        """
        if self._image is None:
            return QDateTime()
        created = QDateTime.fromString(self._image.text("Creation Time"), Qt.DateFormat.ISODate)
        return created.toLocalTime() if created.isValid() else QDateTime()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._refresh()

    def _refresh(self):
        if self._image is None:
            self.clear()
            return
        ratio = self.devicePixelRatioF()
        target = QSize(max(int(self.width() * ratio), 1), max(int(self.height() * ratio), 1))
        pixmap = QPixmap.fromImage(
            self._image.scaled(target, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        )
        pixmap.setDevicePixelRatio(ratio)
        self.setPixmap(pixmap)
