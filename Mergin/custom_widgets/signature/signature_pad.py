# GPLv3 license
# Copyright Lutra Consulting Limited

"""Pad for drawing a signature, the dialog around it, and rendering the drawing to a small grayscale image."""

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QPainter, QPainterPath, QPen, QColor, QPolygonF, QImage
from qgis.PyQt.QtWidgets import QVBoxLayout, QDialog, QDialogButtonBox, QWidget, QSizePolicy

# pixels per widget pixel in the saved image (4 stays sharp when printed or zoomed, at a few tens of KB)
EXPORT_SCALE = 4
# the saved image never exceeds this many pixels; a larger pad is rendered at a lower scale instead
MAX_EXPORT_WIDTH = 2400
MAX_EXPORT_HEIGHT = 1100

# The edge pixels of the antialiased strokes make most of the file. Reducing them to a few gray levels shrinks the
# image to about a third and still looks the same at this resolution (1 bit shows visible steps, so not that).
GRAY_LEVELS = 4
_GRAY_TABLE = bytes(round(v / 255 * (GRAY_LEVELS - 1)) * 255 // (GRAY_LEVELS - 1) for v in range(256))


class SignaturePad(QWidget):
    """Simple canvas to draw a signature with a mouse, trackpad, tablet or touch screen."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._strokes = []  # list of QPolygonF
        self._drawing = False
        self.setMinimumSize(500, 220)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def is_empty(self):
        return not self._strokes

    def clear(self):
        self._strokes = []
        self.update()

    @staticmethod
    def _pos(event):
        # QMouseEvent.position() is Qt6 only, pos() is deprecated there
        return event.position() if hasattr(event, "position") else event.pos()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drawing = True
            pos = self._pos(event)
            self._strokes.append(QPolygonF([pos, pos]))
            self.update()

    def mouseMoveEvent(self, event):
        if self._drawing and self._strokes:
            self._strokes[-1].append(self._pos(event))
            self.update()

    def mouseReleaseEvent(self, event):
        self._drawing = False

    def _paint_strokes(self, painter):
        pen = QPen(QColor("black"), 3)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        for stroke in self._strokes:
            painter.drawPath(self._smooth(stroke))

    @staticmethod
    def _smooth(stroke):
        """Joins the points with curves through their midpoints, so strokes do not show straight segments."""
        path = QPainterPath(stroke.at(0))
        if stroke.size() < 3:
            path.lineTo(stroke.last())
            return path
        for i in range(1, stroke.size() - 1):
            mid = (stroke.at(i) + stroke.at(i + 1)) / 2
            path.quadTo(stroke.at(i), mid)
        path.lineTo(stroke.last())
        return path

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor("white"))
        if not self._strokes:
            painter.setPen(QColor("#b0b0b0"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Sign here")
        self._paint_strokes(painter)
        painter.end()

    def render_image(self):
        """
        Renders the signature at a fixed scale, independent of the screen's pixel ratio. The scale is lowered
        for big pads so the image stays within the maximum size, smaller pads give smaller images.
        """
        scale = min(
            EXPORT_SCALE,
            MAX_EXPORT_WIDTH / max(self.width(), 1),
            MAX_EXPORT_HEIGHT / max(self.height(), 1),
        )
        image = QImage(
            max(int(self.width() * scale), 1), max(int(self.height() * scale), 1), QImage.Format.Format_RGB32
        )
        image.fill(QColor("white"))
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(scale, scale)
        self._paint_strokes(painter)
        painter.end()
        # only black on white is drawn, so grayscale is enough, and reducing the number of levels saves much space
        gray = image.convertToFormat(QImage.Format.Format_Grayscale8)
        pixels = gray.constBits()
        pixels.setsize(gray.bytesPerLine() * gray.height())  # sizeInBytes() is not callable in PyQt < 5.15
        reduced = bytes(pixels).translate(_GRAY_TABLE)
        return QImage(reduced, gray.width(), gray.height(), gray.bytesPerLine(), QImage.Format.Format_Grayscale8).copy()


class SignatureDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Draw signature")
        layout = QVBoxLayout(self)
        self.pad = SignaturePad(self)
        layout.addWidget(self.pad)

        buttons = QDialogButtonBox(self)
        clear = buttons.addButton("Clear", QDialogButtonBox.ButtonRole.ResetRole)
        self.save_button = buttons.addButton(QDialogButtonBox.StandardButton.Save)
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        clear.clicked.connect(self.pad.clear)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def accept(self):
        if self.pad.is_empty():
            return
        super().accept()

    def image(self):
        return self.pad.render_image()
