"""Click-through window that draws a price on every recognised item."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .scan import Found
from .win import place_on_top


def colour(divine: float | None) -> QColor:
    if divine is None:
        return QColor("#9a9a9a")
    if divine >= 10:
        return QColor("#ff6ad5")
    if divine >= 1:
        return QColor("#ffd34d")
    return QColor("#ffffff") if divine >= 0.04 else QColor("#b8b8b8")   # 0.04 div is about 1 chaos


def draw(painter: QPainter, items: list[Found], unit: str) -> None:
    """Paints in pixels of the scanned image."""
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    for item in items:
        text = item.label(unit)
        height = max(14.0, item.cell * 0.34)
        font = QFont("Segoe UI")
        font.setBold(True)
        font.setPixelSize(max(11, round(height * 0.8)))
        width = QFontMetricsF(font).horizontalAdvance(text) + 6
        if width > item.w:   # keep long prices inside the cell
            font.setPixelSize(max(9, int(font.pixelSize() * item.w / width)))
            width = min(item.w, QFontMetricsF(font).horizontalAdvance(text) + 6)
        box = QRectF(item.x + (item.w - width) / 2, item.y + item.h - height - 1, width, height)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 215))
        painter.drawRoundedRect(box, 3, 3)
        shade = colour(item.cheapest.divine)
        if (item.cheapest.divine or 0) >= 1:
            painter.setPen(QPen(shade, 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(QRectF(item.x + 1, item.y + 1, item.w - 2, item.h - 2))
        painter.setFont(font)
        painter.setPen(shade)
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)


class Overlay(QWidget):
    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool | Qt.WindowType.WindowTransparentForInput
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self._items: list[Found] = []
        self._unit, self._message = "auto", ""
        self._timer = QTimer(self, singleShot=True)
        self._timer.timeout.connect(self.hide)

    def show_items(self, area, items: list[Found], unit: str, message: str, seconds: int) -> None:
        self._items, self._unit, self._message = items, unit, message
        self.show()
        place_on_top(int(self.winId()), *area)
        self.update()
        self._timer.stop()
        if seconds:
            self._timer.start(seconds * 1000)

    def set_unit(self, unit: str) -> None:
        self._unit = unit
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        ratio = self.devicePixelRatioF()
        painter.scale(1 / ratio, 1 / ratio)
        draw(painter, self._items, self._unit)
        if self._message:
            font = QFont("Segoe UI")
            font.setPixelSize(20)
            painter.setFont(font)
            width = QFontMetricsF(font).horizontalAdvance(self._message) + 28
            box = QRectF((self.width() * ratio - width) / 2, 24, width, 38)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, 210))
            painter.drawRoundedRect(box, 6, 6)
            painter.setPen(QColor("#ffffff"))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, self._message)
