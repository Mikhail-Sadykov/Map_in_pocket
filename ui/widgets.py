"""Переиспользуемые виджеты: segmented control (группа кнопок-переключателей)."""

from PySide6.QtWidgets import QFrame, QHBoxLayout, QPushButton, QButtonGroup
from PySide6.QtCore import Signal


class Segmented(QFrame):
    """Группа кнопок-переключателей в общей рамке. Активная подсвечена.

    changed(value) — излучается при выборе. Значения задаются как
    список (label, value).
    """

    changed = Signal(object)

    def __init__(self, options, parent=None):
        super().__init__(parent)
        self.setObjectName("Segmented")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons = {}
        self._values = {}

        for i, (label, value) in enumerate(options):
            btn = QPushButton(label)
            btn.setObjectName("Seg")
            btn.setCheckable(True)
            btn.clicked.connect(lambda _=False, v=value: self._on_click(v))
            lay.addWidget(btn)
            self._group.addButton(btn, i)
            self._buttons[value] = btn
            self._values[i] = value

    def _on_click(self, value):
        self.changed.emit(value)

    def set_value(self, value, silent=False):
        """Программно выбрать значение."""
        btn = self._buttons.get(value)
        if btn:
            btn.setChecked(True)
            if not silent:
                self.changed.emit(value)

    def value(self):
        checked = self._group.checkedId()
        return self._values.get(checked)
