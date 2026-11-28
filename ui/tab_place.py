"""Вкладка 1: выбор места (поиск, координаты, метка на карте)."""

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QComboBox, QApplication, QFrame, QSizePolicy,
)
from PySide6.QtCore import Signal, Qt, QLocale, QTimer
from PySide6.QtGui import QDoubleValidator, QFont, QFontMetrics

from ui.map_view import MapView
from ui.widgets_combo import CenteredComboBox
from ui.style_dialog import make_style_row
from ui.workers import GeocodeWorker, ReverseGeocodeWorker
from core import config
from core import coords
from ui.widgets import Segmented

from PySide6.QtWidgets import QStyledItemDelegate, QStyle

# Знаков после точки в координатах. 5 знаков ≈ 1 метр на местности.
COORD_PRECISION = 5
SEARCH_PLACEHOLDER = "Например: Екатеринбург"

# Формат → (ширина поля, пример широты, пример долготы).
COORD_FORMATS = {
    coords.DECIMAL: (84, "56.83890", "60.60570"),
    coords.DEG_MIN: (156, "56°50.3340' N", "60°36.3420' E"),
    coords.DEG_MIN_SEC: (166, "56°50'20.04\" N", "60°36'20.52\" E"),
}


class _CenteredItemDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        option.displayAlignment = Qt.AlignCenter
        super().paint(painter, option, index)

class PlaceTab(QWidget):
    """Выбор места. Излучает place_changed(lat, lon) при смене метки."""

    place_changed = Signal(float, float)
    add_style_requested = Signal()      # нажата «+» у списка стилей
    edit_style_requested = Signal()     # нажат ✎ у списка стилей
    remove_style_requested = Signal()   # нажата «−» у списка стилей

    def __init__(self):
        super().__init__()
        self._results = []
        self._worker = None
        self._marker_set = False
        # Только стили с валидным ключом: показывать недоступные бессмысленно —
        # у них и превью серое, и скачивание упадёт с MissingApiKeyError.
        self._providers = config.available_providers()
        self._provider_keys = list(self._providers.keys())

        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(8)

        # ── Поиск ──
        search_row = QHBoxLayout()
        search_row.addWidget(QLabel("Населённый пункт:"))
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText(SEARCH_PLACEHOLDER)
        self.search_edit.returnPressed.connect(self._do_search)
        search_row.addWidget(self.search_edit, 1)
        self.search_btn = QPushButton("Найти")
        self.search_btn.clicked.connect(self._do_search)
        search_row.addWidget(self.search_btn)
        root.addLayout(search_row)

        # ── Результаты (скрыты до первого поиска) ──
        self.results_row = QHBoxLayout()
        self.results_label = QLabel("Результаты:")
        self.results_combo = QComboBox()
        self.results_combo.currentIndexChanged.connect(self._on_result_selected)
        self.results_row.addWidget(self.results_label)
        self.results_row.addWidget(self.results_combo, 1)
        self.results_widget = QWidget()
        self.results_widget.setLayout(self.results_row)
        self.results_widget.hide()
        root.addWidget(self.results_widget)

        # ── Валидаторы координат ──
        # Только цифры, 5 знаков после точки, в допустимых диапазонах.
        # 5-й знак — это ~1 метр на местности; 4-го (~11 м) не хватало для
        # точного позиционирования на крупных зумах.
        # QLocale.C обязателен: иначе на русской Windows валидатор ждёт запятую
        # как десятичный разделитель и отвергает «56.83891».
        c_locale = QLocale(QLocale.C)

        lat_validator = QDoubleValidator(-90.0, 90.0, COORD_PRECISION)
        lat_validator.setNotation(QDoubleValidator.StandardNotation)
        lat_validator.setLocale(c_locale)

        lon_validator = QDoubleValidator(-180.0, 180.0, COORD_PRECISION)
        lon_validator.setNotation(QDoubleValidator.StandardNotation)
        lon_validator.setLocale(c_locale)

        # ── Координаты ──
        # Ввод применяется сам после паузы: без неё карта прыгала бы
        # на каждую набранную цифру.
        self._coord_timer = QTimer(self)
        self._coord_timer.setSingleShot(True)
        self._coord_timer.setInterval(700)
        self._coord_timer.timeout.connect(self._apply_typed_coords)

        # Обратный поиск (координаты → название). Пауза перед запросом держит
        # нас в лимите Nominatim: не чаще одного запроса в секунду.
        self._name_target = None       # координаты, для которых ждём название
        self._name_worker = None
        self._name_timer = QTimer(self)
        self._name_timer.setSingleShot(True)
        self._name_timer.setInterval(1000)
        self._name_timer.timeout.connect(self._request_name)

        self._coord_format = coords.DECIMAL
        self._coords = None            # последнее заданное место без округления
        self._validators = (lat_validator, lon_validator)

        # ── Переключатель формата ──
        format_row = QHBoxLayout()
        format_row.addWidget(QLabel("Формат координат:"))
        self.format_switch = Segmented([
            ("Десятичный", coords.DECIMAL),
            ("Градусы, минуты", coords.DEG_MIN),
            ("Градусы, мин, сек", coords.DEG_MIN_SEC),
        ])
        self.format_switch.set_value(coords.DECIMAL, silent=True)
        self.format_switch.changed.connect(self._set_coord_format)
        # Выбранная кнопка пишется жирным — оставляем под это запас ширины.
        for btn in self.format_switch.findChildren(QPushButton):
            btn.ensurePolished()           # чтобы шрифт был уже из style.qss
            bold = QFont(btn.font())
            bold.setWeight(QFont.Bold)
            # 32 — padding из #Seg, 6 — margin, остальное — запас.
            btn.setMinimumWidth(
                QFontMetrics(bold).horizontalAdvance(btn.text()) + 48)
        format_row.addWidget(self.format_switch)
        self.format_hint = QLabel("")
        self.format_hint.setObjectName("Muted")
        format_row.addWidget(self.format_hint)
        format_row.addStretch(1)
        root.addLayout(format_row)

        coord_row = QHBoxLayout()
        coord_row.addWidget(QLabel("Широта:"))
        self.lat_edit = QLineEdit("56.83890")
        self.lat_edit.setValidator(lat_validator)
        self.lat_edit.setFixedWidth(84)
        self.lat_edit.setAlignment(Qt.AlignCenter)
        self.lat_edit.returnPressed.connect(self._apply_coords)
        self.lat_edit.textEdited.connect(
            lambda t, e=self.lat_edit: self._fix_decimal_comma(t, e))
        self.lat_edit.textEdited.connect(lambda _t: self._coord_timer.start())
        coord_row.addWidget(self.lat_edit)
        coord_row.addWidget(QLabel("Долгота:"))
        self.lon_edit = QLineEdit("60.60570")
        self.lon_edit.setValidator(lon_validator)
        self.lon_edit.setFixedWidth(84)
        self.lon_edit.setAlignment(Qt.AlignCenter)
        self.lon_edit.returnPressed.connect(self._apply_coords)
        self.lon_edit.textEdited.connect(
            lambda t, e=self.lon_edit: self._fix_decimal_comma(t, e))
        self.lon_edit.textEdited.connect(lambda _t: self._coord_timer.start())
        coord_row.addWidget(self.lon_edit)
        go_btn = QPushButton("Перейти")
        go_btn.clicked.connect(self._apply_coords)
        coord_row.addWidget(go_btn)
        paste_btn = QPushButton("Вставить из буфера")
        paste_btn.clicked.connect(self._paste_coords)
        coord_row.addWidget(paste_btn)
        coord_row.addStretch(1)
        root.addLayout(coord_row)

        # ── Выбор стиля карты (под координатами) ──
        style_row = QHBoxLayout()
        style_row.addWidget(QLabel("Карта:"))
        self.style_combo = CenteredComboBox()
        self.style_combo.setObjectName("MapStyleCombo")
        for v in self._providers.values():
            self.style_combo.addItem(v[0])
        # Ширина поля — под самое длинное название плюс запас на стрелку.
        fm = self.style_combo.fontMetrics()
        longest = max((v[0] for v in self._providers.values()), key=len, default="")
        self.style_combo.setFixedWidth(fm.horizontalAdvance(longest) + 60)
        self.style_combo.currentIndexChanged.connect(self._on_style_changed)
        style_row.addLayout(make_style_row(
            self.style_combo, self._provider_keys,
            self.add_style_requested.emit, self.edit_style_requested.emit,
            self.remove_style_requested.emit,
            stretch=0))
        style_row.addStretch(1)   # прижимаем поле влево, пустое место — справа
        proxy_hint = QLabel("Если карта не скачивается, подключите прокси")
        proxy_hint.setObjectName("Muted")
        style_row.addWidget(proxy_hint)
        proxy_btn = QPushButton("Прокси")
        proxy_btn.setToolTip("Если карта не скачивается, подключите прокси")
        proxy_btn.clicked.connect(self._manage_proxy)
        style_row.addWidget(proxy_btn)
        root.addLayout(style_row)

        # ── Подсказка + индикатор зума ──
        # Плашка в стиле вкладки «Печать» (QFrame#HintPill): голубой фон,
        # скруглённая рамка, синий жирный текст с эмодзи.
        hint_row = QHBoxLayout()
        hint_row.setSpacing(12)

        hint_box = QFrame()
        hint_box.setObjectName("HintPill")
        # Fixed по горизонтали: плашка должна быть по ширине текста, а не
        # растягиваться на всё окно (иначе на широком экране это простыня).
        hint_box.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        hb = QHBoxLayout(hint_box)
        hb.setContentsMargins(14, 8, 14, 8)
        hint = QLabel("💡 Кликните по карте или введите координаты / название.")
        hint.setStyleSheet("color:#2f6fed; font-weight:600;")
        hb.addWidget(hint)
        hint_row.addWidget(hint_box, 0)

        # Пустота между плашкой и индикатором зума.
        hint_row.addStretch(1)

        # Индикатор зума / масштаба — справа, синий и жирнее для заметности.
        self.zoom_label = QLabel("")
        self.zoom_label.setObjectName("ZoomHint")
        self.zoom_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        # Не даём индикатору сжиматься — он всегда виден целиком.
        self.zoom_label.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        hint_row.addWidget(self.zoom_label, 0)
        root.addLayout(hint_row)

        load_note = QLabel("В первый раз карты подгружаются дольше.")
        load_note.setObjectName("Muted")
        root.addWidget(load_note)

        # ── Карта ──
        self.map = MapView()
        self.map.clicked.connect(self._on_map_click)
        self.map.ready.connect(self._on_map_ready)
        self.map.zoom_changed.connect(self._on_zoom_changed)
        root.addWidget(self.map, 1)

    def _on_zoom_changed(self, z):
        from core.geo import meters_per_pixel
        lat = coords.parse_coord(self.lat_edit.text(), True)
        if lat is None:
            lat = 56.84
        mpp = meters_per_pixel(z, lat)
        self.zoom_label.setText(f"Зум: {z}  ·  {mpp:.1f} м/пикс")

    def _manage_proxy(self):
        from ui.proxy_dialog import ProxyDialog
        ProxyDialog(self).exec()

    # ── Смена стиля карты ──
    def _on_style_changed(self, idx):
        if 0 <= idx < len(self._provider_keys):
            self.map.set_style(self._provider_keys[idx])

    def add_style(self, key):
        """Новый пользовательский стиль: в конец списка, карте — новый конфиг."""
        name = config.PROVIDERS[key][0]
        self._providers[key] = config.PROVIDERS[key]
        self._provider_keys.append(key)
        self.style_combo.addItem(name)
        fm = self.style_combo.fontMetrics()
        self.style_combo.setFixedWidth(max(self.style_combo.width(),
                                           fm.horizontalAdvance(name) + 60))
        self.map.refresh_styles()

    def update_style(self, key):
        """Изменены название/адрес пользовательского стиля."""
        idx = self._provider_keys.index(key)
        self._providers[key] = config.PROVIDERS[key]
        name = config.PROVIDERS[key][0]
        self.style_combo.setItemText(idx, name)
        fm = self.style_combo.fontMetrics()
        self.style_combo.setFixedWidth(max(self.style_combo.width(),
                                           fm.horizontalAdvance(name) + 60))
        self.map.refresh_styles()
        # Слой на карте построен по старому адресу — пересоздаём выбранный.
        if idx == self.style_combo.currentIndex() and self.map._is_ready:
            self.map.set_style(key)

    def remove_style(self, key):
        """Удаление пользовательского стиля из списка и превью карты."""
        idx = self._provider_keys.index(key)
        self._provider_keys.pop(idx)
        self._providers.pop(key, None)
        self.style_combo.removeItem(idx)
        self.map.refresh_styles()

    # ── Готовность карты ──
    def _on_map_ready(self):
        # Применяем выбранный стиль (если пользователь сменил до загрузки).
        idx = self.style_combo.currentIndex()
        if 0 <= idx < len(self._provider_keys):
            self.map.set_style(self._provider_keys[idx])
        try:
            lat = float(self.lat_edit.text())
            lon = float(self.lon_edit.text())
            self.map.set_view(lat, lon, 13)
        except ValueError:
            pass

    # ── Поиск ──
    def _do_search(self):
        query = self.search_edit.text().strip()
        if not query:
            return
        self.search_btn.setEnabled(False)
        self.search_btn.setText("Поиск…")
        self._worker = GeocodeWorker(query)
        self._worker.done.connect(self._fill_results)
        self._worker.failed.connect(self._search_failed)
        self._worker.start()

    def _search_failed(self, msg):
        self.search_btn.setEnabled(True)
        self.search_btn.setText("Найти")

    def _fill_results(self, results):
        self.search_btn.setEnabled(True)
        self.search_btn.setText("Найти")
        self._results = results
        self.results_widget.show()
        self.results_combo.blockSignals(True)
        self.results_combo.clear()
        if not results:
            self.results_combo.addItem("Ничего не найдено")
            self.results_combo.blockSignals(False)
            return
        for r in results:
            self.results_combo.addItem(r.get("display_name", "?"))
        self.results_combo.blockSignals(False)
        self.results_combo.setCurrentIndex(0)
        self._apply_result(0)

    def _on_result_selected(self, idx):
        if 0 <= idx < len(self._results):
            self._apply_result(idx)

    def _apply_result(self, idx):
        if not (0 <= idx < len(self._results)):
            return
        item = self._results[idx]
        try:
            lat = float(item["lat"])
            lon = float(item["lon"])
        except (KeyError, ValueError, TypeError):
            return
        self._cancel_name_lookup()
        self._set_place(lat, lon, center=True)

    # ── Координаты ──
    @staticmethod
    def _fix_decimal_comma(text, edit):
        """Меняет запятую на точку прямо при вводе.

        Валидатор настроен на локаль C (разделитель — точка), поэтому «56,83»
        застревает в состоянии Intermediate и координата не применяется.
        А запятую пользователь набирает легко: на русской раскладке это тот же
        Shift+«/», и в Яндекс.Картах координаты копируются именно с запятой."""
        if "," not in text:
            return
        pos = edit.cursorPosition()
        edit.setText(text.replace(",", "."))
        edit.setCursorPosition(pos)

    def _apply_typed_coords(self):
        """Применяет координаты во время ввода, не переписывая поля."""
        self._apply_coords(rewrite=False)

    def _apply_coords(self, _checked=False, rewrite=True):
        place = self._read_fields()
        if place is None:
            return
        lat, lon = place
        self._set_place(lat, lon, center=True, rewrite=rewrite)
        self._lookup_name(lat, lon)

    def _paste_coords(self):
        """Вставляет координаты из буфера обмена.

        Понимает все три формата и распространённые записи:
          «56.8389, 60.6057», «56,8389 60,6057» (как в Яндекс.Картах),
          «56°50'20"N 60°36'20"E»."""
        place = coords.parse_pair(QApplication.clipboard().text() or "")
        if place is None:
            return
        lat, lon = place
        self._set_place(lat, lon, center=True)
        self._lookup_name(lat, lon)

    # ── Клик по карте ──
    def _on_map_click(self, lat, lon):
        self._set_place(lat, lon, center=False)
        self._lookup_name(lat, lon)

    # ── Формат координат ──
    def _read_fields(self):
        """(lat, lon) из полей или None, если значение неполное/неверное."""
        lat = coords.parse_coord(self.lat_edit.text(), True)
        lon = coords.parse_coord(self.lon_edit.text(), False)
        return None if lat is None or lon is None else (lat, lon)

    def _write_fields(self, lat, lon):
        for edit, value, is_lat in ((self.lat_edit, lat, True),
                                    (self.lon_edit, lon, False)):
            edit.setText(coords.format_coord(
                value, self._coord_format, is_lat, COORD_PRECISION))

    def _set_coord_format(self, fmt):
        """Переключает формат полей, пересчитывая уже введённое значение."""
        if fmt not in COORD_FORMATS:
            fmt = coords.DECIMAL
        # Введённое, но ещё не применённое — применяем до смены формата.
        if self._coord_timer.isActive():
            self._coord_timer.stop()
            self._apply_coords(rewrite=False)
        place = self._read_fields()
        # Берём неокруглённое значение, чтобы переключения не накапливали
        # погрешность.
        if place and self._coords and all(
                abs(a - b) < 1e-5 for a, b in zip(place, self._coords)):
            place = self._coords

        self._coord_format = fmt
        self.format_switch.set_value(fmt, silent=True)
        width, lat_example, lon_example = COORD_FORMATS[fmt]
        decimal = fmt == coords.DECIMAL
        for edit, validator, example in zip(
                (self.lat_edit, self.lon_edit), self._validators,
                (lat_example, lon_example)):
            # Числовой валидатор годится только для десятичной записи.
            edit.setValidator(validator if decimal else None)
            edit.setFixedWidth(width)
            edit.setPlaceholderText(example)
        self.format_hint.setText(
            "" if decimal else
            "Вместо ° ' \" можно пробелы")
        if place:
            self._write_fields(*place)

    # ── Название по координатам ──
    def _lookup_name(self, lat, lon):
        """Ставит в очередь определение названия для строки поиска."""
        self._name_target = (lat, lon)
        # Старое название к новым координатам не относится — убираем сразу.
        self.search_edit.clear()
        self.search_edit.setPlaceholderText("Определяю населённый пункт…")
        self.results_widget.hide()
        self._name_timer.start()

    def _cancel_name_lookup(self):
        self._name_timer.stop()
        self._name_target = None
        self.search_edit.setPlaceholderText(SEARCH_PLACEHOLDER)

    def _request_name(self):
        if self._name_target is None:
            return
        # Пока идёт прошлый запрос, ждём: потоки не должны накладываться.
        if self._name_worker is not None and self._name_worker.isRunning():
            self._name_timer.start()
            return
        self._name_worker = ReverseGeocodeWorker(*self._name_target)
        self._name_worker.done.connect(self._show_name)
        self._name_worker.failed.connect(self._name_failed)
        self._name_worker.start()

    def _show_name(self, lat, lon, name):
        if (lat, lon) != self._name_target:
            return                     # ответ на уже неактуальные координаты
        self._name_target = None
        # Если пользователь успел начать печатать название — не затираем.
        if not self.search_edit.text():
            self.search_edit.setText(name)
            self.search_edit.setCursorPosition(0)
        self.search_edit.setPlaceholderText(
            SEARCH_PLACEHOLDER if name else "Населённый пункт не найден")

    def _name_failed(self, lat, lon):
        if (lat, lon) != self._name_target:
            return
        self._name_target = None
        self.search_edit.setPlaceholderText(
            "Не удалось определить населённый пункт")

    # ── Общая установка места ──
    def _set_place(self, lat, lon, center=False, rewrite=True):
        # Место задано — отложенное применение ввода больше не нужно.
        self._coord_timer.stop()
        # Формат должен совпадать с точностью валидатора, иначе клик по карте
        # округлял бы координату грубее, чем разрешено вводить руками.
        # rewrite=False — пользователь ещё печатает, текст и курсор не трогаем.
        self._coords = (lat, lon)
        if rewrite:
            self._write_fields(lat, lon)
        self.map.set_marker(lat, lon)
        if center:
            self.map.set_view(lat, lon)
        self._marker_set = True
        self.place_changed.emit(lat, lon)

    def has_marker(self):
        return self._marker_set

    def get_coords(self):
        return self._read_fields()

    # ── Сохранение настроек вкладки ──
    def save_settings(self, s):
        """Сохраняет введённый населённый пункт и выбранный стиль карты."""
        s.setValue("place/query", self.search_edit.text())
        s.setValue("place/style", self.style_combo.currentIndex())
        s.setValue("place/coord_format", self._coord_format)

    def load_settings(self, s):
        """Восстанавливает населённый пункт и стиль карты прошлой сессии."""
        self._set_coord_format(
            s.value("place/coord_format", coords.DECIMAL, type=str))
        query = s.value("place/query")
        if query:
            # Только подставляем текст. Поиск НЕ запускается: обращения к
            # геокодеру идут строго по Enter или кнопке «Найти».
            self.search_edit.setText(str(query))
        style = s.value("place/style", type=int)
        if style is not None and 0 <= style < self.style_combo.count():
            self.style_combo.setCurrentIndex(style)
