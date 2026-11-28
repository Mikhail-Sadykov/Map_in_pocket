"""Добавление пользовательского стиля карты (кнопка «+» у списка стилей)."""

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel, QLineEdit,
    QPushButton, QSizePolicy,
)
from PySide6.QtCore import Qt, QPointF, QRectF
from PySide6.QtGui import QPainter, QPen, QColor, QPolygonF

from core import config
from ui.widgets_combo import CenteredComboBox


class _StyleButton(QPushButton):
    """«+» / «−» у списка стилей. Фон и рамка — из QSS (#StyleBtn), символ
    рисуется линиями: текстовый глиф шрифт ставит не по центру
    (тот же приём, что в widgets_zoom.ZoomButton)."""

    def __init__(self, kind, side, tooltip, slot):
        super().__init__()
        self._kind = kind                      # "+", "-" или "edit"
        self.setObjectName("StyleBtn")
        self.setProperty("side", side)         # single/left/right — скругление в QSS
        self.setToolTip(tooltip)
        self.setCursor(Qt.PointingHandCursor)
        # По высоте — как комбобокс в том же ряду.
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        self.clicked.connect(lambda _checked=False: slot())

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        color = QColor("#2f6fed" if self.isEnabled() else "#b0b7c6")
        p.setPen(QPen(color, 2, Qt.SolidLine, Qt.RoundCap))
        c = QPointF(self.width() / 2.0, self.height() / 2.0)
        if self._kind == "edit":
            self._paint_pencil(p, c, color)
            return
        arm = 5.0
        p.drawLine(c + QPointF(-arm, 0), c + QPointF(arm, 0))
        if self._kind == "+":
            p.drawLine(c + QPointF(0, -arm), c + QPointF(0, arm))

    @staticmethod
    def _paint_pencil(p, c, color):
        """Карандаш по диагонали, остриём влево-вниз (как ✎)."""
        p.setPen(QPen(color, 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.translate(c)
        p.rotate(-45)
        p.translate(1.5, 0)                    # центр — по всей длине с остриём
        p.drawRect(QRectF(-4, -2.2, 9, 4.4))   # корпус
        p.drawLine(QPointF(2.5, -2.2), QPointF(2.5, 2.2))   # ластик
        p.drawPolygon(QPolygonF([QPointF(-4, -2.2), QPointF(-7.5, 0),
                                 QPointF(-4, 2.2)]))        # остриё


def make_style_row(combo, keys, add_slot, edit_slot, remove_slot, stretch=1):
    """Ряд «комбобокс стиля, ✎, блок «+»/«−»» вплотную к списку.

    keys — список ключей стилей вкладки (тот же объект, что меняют
    add_style/remove_style), по нему ✎ и «−» активны только для своих стилей."""
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(0)
    row.addWidget(combo, stretch)
    row.addSpacing(4)
    # ✎ — отдельная кнопка, затем зазор и слитный блок «+»/«−».
    edit_btn = _StyleButton("edit", "single", "Изменить выбранный стиль",
                            edit_slot)
    row.addWidget(edit_btn)
    row.addSpacing(4)
    row.addWidget(_StyleButton("+", "left", "Добавить свой стиль карты",
                               add_slot))
    remove_btn = _StyleButton("-", "right", "Удалить выбранный стиль",
                              remove_slot)
    row.addWidget(remove_btn)

    def update(idx):
        custom = 0 <= idx < len(keys) and config.is_custom_provider(keys[idx])
        edit_btn.setEnabled(custom)
        remove_btn.setEnabled(custom)
        if custom:
            edit_btn.setToolTip("Изменить название и адрес стиля")
            remove_btn.setToolTip("Удалить выбранный стиль")
        else:
            edit_btn.setToolTip("Встроенный стиль изменить нельзя")
            remove_btn.setToolTip("Встроенный стиль удалить нельзя")
    combo.currentIndexChanged.connect(update)
    update(combo.currentIndex())
    return row


class AddStyleDialog(QDialog):
    """Готовый стиль из config.STYLE_PRESETS или свой URL-шаблон тайлов.
    Проверка — config.validate_tile_url."""

    MANUAL = "Свой адрес (вручную)"

    def __init__(self, parent=None, edit_key=None):
        """edit_key — ключ пользовательского стиля для редактирования
        (без списка готовых стилей); None — добавление нового."""
        super().__init__(parent)
        self._edit_key = edit_key
        self.setWindowTitle("Изменить стиль карты" if edit_key
                            else "Новый стиль карты")
        self.setMinimumWidth(560)

        root = QVBoxLayout(self)

        form = QFormLayout()
        self.preset_combo = CenteredComboBox()
        self.preset_combo.addItem(self.MANUAL)
        for name, _url, _attr in config.STYLE_PRESETS:
            self.preset_combo.addItem(name)
        self.preset_combo.currentIndexChanged.connect(self._on_preset)
        form.addRow("Стиль:", self.preset_combo)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Например: Мой стиль")
        form.addRow("Название:", self.name_edit)
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText("https://…/{z}/{x}/{y}.png")
        # Автомаска: вставили адрес тайла с цифрами → сразу шаблон {z}/{x}/{y}.
        # При наборе по символу не трогаем (недописанное число исказится) —
        # только при вставке и по завершении ввода.
        self._url_prev = ""
        self.url_edit.textEdited.connect(self._on_url_edited)
        self.url_edit.editingFinished.connect(self._apply_mask)
        form.addRow("Адрес тайлов:", self.url_edit)
        self.key_label = QLabel("API-ключ:")
        self.key_edit = QLineEdit()
        self.key_edit.setPlaceholderText("Ключ Stadia Maps (stadiamaps.com, бесплатно)")
        form.addRow(self.key_label, self.key_edit)
        root.addLayout(form)

        self.info = QLabel("")
        self.info.setObjectName("Muted")
        self.info.setWordWrap(True)
        root.addWidget(self.info)

        self.error_label = QLabel("")
        self.error_label.setStyleSheet("color:#d23b3b;")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        root.addWidget(self.error_label)
        for edit in (self.name_edit, self.url_edit, self.key_edit):
            edit.textEdited.connect(self.error_label.hide)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        cancel_btn = QPushButton("Отмена")
        cancel_btn.clicked.connect(self.reject)
        add_btn = QPushButton("Сохранить" if edit_key else "Добавить")
        add_btn.setObjectName("Accent")
        add_btn.setDefault(True)
        add_btn.clicked.connect(self._try_accept)
        bottom.addWidget(cancel_btn)
        bottom.addWidget(add_btn)
        root.addLayout(bottom)

        self._on_preset(0)
        if edit_key:
            name, url, _retina = config.PROVIDERS[edit_key]
            self.preset_combo.hide()
            form.labelForField(self.preset_combo).hide()
            self.name_edit.setText(name)
            self.url_edit.setText(url)
            self._url_prev = url
            self.info.setText(
                "Адрес в формате XYZ: {z}, {x}, {y}; {s} — поддомены a/b/c.\n"
                "API-ключ, если нужен, — прямо в адресе.")

    def _preset(self):
        """Выбранный готовый стиль (название, URL, копирайт) или None."""
        idx = self.preset_combo.currentIndex()
        return config.STYLE_PRESETS[idx - 1] if idx > 0 else None

    def _on_preset(self, _idx):
        preset = self._preset()
        self.error_label.hide()
        if preset is None:
            self.name_edit.clear()
            self.url_edit.clear()
            self.url_edit.setReadOnly(False)
            self.info.setText(
                "Укажите адрес тайлов в формате XYZ, например:\n"
                "https://tile.example.com/{z}/{x}/{y}.png\n"
                "{s} — поддомены a/b/c (необязательно).")
            needs_key = False
        else:
            name, url, attribution = preset
            self.name_edit.setText(name)
            self.url_edit.setText(url)
            self.url_edit.setReadOnly(True)
            needs_key = config.needs_api_key(url)
            self.info.setText(
                f"{attribution}. Соблюдайте правила использования сервиса: "
                "не скачивайте большие области за раз.")
        self.key_label.setVisible(needs_key)
        self.key_edit.setVisible(needs_key)
        self.adjustSize()

    def _on_url_edited(self, text):
        pasted = len(text) - len(self._url_prev) > 1
        self._url_prev = text
        if pasted:
            self._apply_mask()

    def _apply_mask(self):
        if self.url_edit.isReadOnly():
            return
        text = self.url_edit.text().strip()
        masked = config.mask_tile_url(text)
        if masked != text:
            self.url_edit.setText(masked)
            self.info.setText("Цифры тайла заменены на шаблон — проверьте адрес.")
        self._url_prev = self.url_edit.text()

    def name(self):
        return self.name_edit.text().strip()

    def url(self):
        """Итоговый URL: у готовых стилей {key} заменяется введённым ключом."""
        url = self.url_edit.text().strip()
        if self._preset() is not None and config.needs_api_key(url):
            url = url.replace("{key}", self.key_edit.text().strip())
        return url

    def attribution(self):
        preset = self._preset()
        return preset[2] if preset else None

    def _try_accept(self):
        self._apply_mask()
        preset = self._preset()
        if not self.name():
            error = "Введите название стиля"
        elif any(v[0] == self.name() for k, v in config.PROVIDERS.items()
                 if k != self._edit_key):
            error = "Стиль с таким названием уже есть"
        elif (preset and config.needs_api_key(preset[1])
                and not self.key_edit.text().strip()):
            error = "Введите API-ключ"
        else:
            error = config.validate_tile_url(self.url(), self._edit_key)
        if error:
            self.error_label.setText(error)
            self.error_label.show()
            return
        self.accept()
