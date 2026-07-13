"""Кнопка зума в стиле Leaflet с ТОЧНЫМ центрированием символа.

Обычная QPushButton выравнивает текст по метрикам шрифта (с учётом выносных
элементов и внутренних отступов), из-за чего «+» и «−» визуально съезжают
вверх. Здесь символ рисуется вручную по центру видимой части глифа.
"""

from PySide6.QtWidgets import QPushButton
from PySide6.QtCore import Qt, QRect
from PySide6.QtGui import QPainter, QPen, QColor, QFont


class ZoomButton(QPushButton):
    """+/− с геометрически точным центром. Символы рисуются линиями,
    а не текстом — так они гарантированно по центру при любом шрифте."""

    def __init__(self, kind, parent=None):
        super().__init__(parent)
        self._kind = kind          # "+" или "-"
        self.setCursor(Qt.PointingHandCursor)
        self._hover = False

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        w, h = self.width(), self.height()
        # Фон и рамка (скругление задаётся снаружи через свойство).
        radius = self.property("cornerRadius") or 2
        top_round = bool(self.property("roundTop"))
        bot_round = bool(self.property("roundBottom"))

        bg = QColor("#f4f4f4") if self._hover else QColor("#ffffff")
        p.setPen(QPen(QColor("#ccc"), 2))
        p.setBrush(bg)

        rect = QRect(1, 1, w - 2, h - 2)
        # Рисуем прямоугольник со скруглением только нужных углов.
        path_rect = rect.adjusted(0, 0, 0, 0)
        if top_round and bot_round:
            p.drawRoundedRect(path_rect, radius, radius)
        elif top_round:
            p.drawRoundedRect(path_rect.adjusted(0, 0, 0, radius),
                              radius, radius)
            p.setPen(Qt.NoPen)
            p.drawRect(QRect(2, h - radius - 1, w - 4, radius))
            p.setPen(QPen(QColor("#ccc"), 2))
            p.drawLine(1, h - 1, w - 1, h - 1)
        elif bot_round:
            p.drawRoundedRect(path_rect.adjusted(0, -radius, 0, 0),
                              radius, radius)
            p.setPen(Qt.NoPen)
            p.drawRect(QRect(2, 1, w - 4, radius))
            p.setPen(QPen(QColor("#ccc"), 2))
            p.drawLine(1, 1, w - 1, 1)
        else:
            p.drawRect(path_rect)

        # Символ: рисуем ЛИНИЯМИ строго по геометрическому центру.
        # +0.5 компенсирует смещение из-за толщины рамки при растеризации.
        cx, cy = w / 2.0 + 0.5, h / 2.0 + 0.5
        arm = min(w, h) * 0.16          # половина длины штриха
        p.setPen(QPen(QColor("#333"), 2.35, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(int(cx - arm), int(cy), int(cx + arm), int(cy))   # горизонт
        if self._kind == "+":
            p.drawLine(int(cx), int(cy - arm), int(cx), int(cy + arm))  # верт.
