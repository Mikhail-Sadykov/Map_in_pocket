"""Комбобокс с центрированным текстом — БЕЗ editable-режима.

Проблема: чтобы центрировать текст в обычном QComboBox, часто делают его
editable и центрируют lineEdit. Но editable-комбобокс не открывает список по
обычному клику (только по стрелке / удержанию), и попытки чинить это через
showPopup/eventFilter приводят к схлопыванию popup.

Решение: не трогаем editable. Наследуем QComboBox и сами рисуем текущий текст
по центру в paintEvent. Поведение мыши остаётся штатным: клик → список
открылся → выбрал → закрылся.
"""

from PySide6.QtWidgets import (
    QComboBox, QStyledItemDelegate, QStyle, QStyleOptionComboBox,
    QStylePainter,
)
from PySide6.QtCore import Qt


class CenteredItemDelegate(QStyledItemDelegate):
    """Центрирует текст пунктов в раскрытом списке."""

    def paint(self, painter, option, index):
        option.displayAlignment = Qt.AlignCenter
        super().paint(painter, option, index)


class CenteredComboBox(QComboBox):
    """QComboBox с текстом по центру (и в поле, и в раскрытом списке).

    Остаётся НЕредактируемым, поэтому клик открывает список штатно.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.PointingHandCursor)
        # Центрируем пункты раскрытого списка.
        self.setItemDelegate(CenteredItemDelegate(self))

    def addItem(self, *args, **kwargs):
        super().addItem(*args, **kwargs)
        # Центрируем выравнивание для нового пункта.
        self.setItemData(self.count() - 1, Qt.AlignCenter,
                         Qt.TextAlignmentRole)

    def paintEvent(self, event):
        """Рисуем рамку штатно, а текст — по центру."""
        painter = QStylePainter(self)
        painter.setPen(self.palette().color(self.foregroundRole()))

        opt = QStyleOptionComboBox()
        self.initStyleOption(opt)
        # Рисуем «корпус» комбобокса (рамку, стрелку) без текста.
        text = opt.currentText
        opt.currentText = ""
        painter.drawComplexControl(QStyle.CC_ComboBox, opt)

        # Область под текст и рисуем его по центру.
        text_rect = self.style().subControlRect(
            QStyle.CC_ComboBox, opt, QStyle.SC_ComboBoxEditField, self)
        painter.drawText(text_rect, Qt.AlignCenter, text)
