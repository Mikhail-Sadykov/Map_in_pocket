"""Превью листа с полями — показывает пропорции бумаги и области полей."""

from PySide6.QtWidgets import QWidget
from PySide6.QtCore import Qt, QRectF, QSize
from PySide6.QtGui import QPainter, QPen, QBrush, QColor


class PagePreview(QWidget):
    """Миниатюра листа: рамка страницы, поля и «контент» внутри.

    Пропорции отражают реальный формат (книжная/альбомная).
    Ширина/высота полей задаются в мм и показываются пропорционально.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(96, 128)
        self._w_mm = 210.0
        self._h_mm = 297.0
        self._margins = {"top": 7.0, "bottom": 7.0, "left": 7.0, "right": 7.0}

    def set_page(self, w_mm, h_mm, margins):
        """Обновляет формат листа и поля (в мм)."""
        self._w_mm = max(1.0, float(w_mm))
        self._h_mm = max(1.0, float(h_mm))
        self._margins = dict(margins)
        # Подстраиваем размер виджета под пропорции листа.
        max_side = 84
        ratio = self._w_mm / self._h_mm
        if ratio >= 1.0:            # альбомная
            w = max_side
            h = int(max_side / ratio)
        else:                       # книжная
            h = max_side
            w = int(max_side * ratio)
        self.setFixedSize(max(40, w), max(40, h))
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        rect = QRectF(1, 1, self.width() - 2, self.height() - 2)

        # Лист: белый фон, синяя рамка.
        p.setPen(QPen(QColor("#2f6fed"), 1.5))
        p.setBrush(QBrush(QColor("#ffffff")))
        p.drawRoundedRect(rect, 4, 4)

        # Область печати (лист минус поля) — пунктирная рамка.
        sx = rect.width() / self._w_mm
        sy = rect.height() / self._h_mm
        ml = self._margins.get("left", 0) * sx
        mr = self._margins.get("right", 0) * sx
        mt = self._margins.get("top", 0) * sy
        mb = self._margins.get("bottom", 0) * sy
        inner = QRectF(rect.left() + ml, rect.top() + mt,
                       max(1.0, rect.width() - ml - mr),
                       max(1.0, rect.height() - mt - mb))
        pen = QPen(QColor("#9db8f0"), 1, Qt.DashLine)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawRect(inner)

        # «Контент» внутри области печати: пара гор + строки текста.
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor("#dbe6fb")))
        cw, ch = inner.width(), inner.height()
        if cw > 12 and ch > 20:
            # Горы (два треугольника).
            from PySide6.QtGui import QPolygonF
            from PySide6.QtCore import QPointF
            base_y = inner.top() + ch * 0.52
            tri1 = QPolygonF([
                QPointF(inner.left() + cw * 0.12, base_y),
                QPointF(inner.left() + cw * 0.34, inner.top() + ch * 0.22),
                QPointF(inner.left() + cw * 0.56, base_y),
            ])
            tri2 = QPolygonF([
                QPointF(inner.left() + cw * 0.42, base_y),
                QPointF(inner.left() + cw * 0.64, inner.top() + ch * 0.30),
                QPointF(inner.left() + cw * 0.86, base_y),
            ])
            p.drawPolygon(tri1)
            p.drawPolygon(tri2)
            # Строки «текста».
            line_h = max(2.0, ch * 0.05)
            gap = line_h * 0.7
            y = base_y + gap * 2
            for i, frac in enumerate((0.76, 0.76, 0.76, 0.5)):
                if y + line_h > inner.bottom() - 2:
                    break
                p.drawRect(QRectF(inner.left() + cw * 0.12, y,
                                  cw * frac, line_h))
                y += line_h + gap