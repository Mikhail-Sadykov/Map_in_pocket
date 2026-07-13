"""Вкладка 1: выбор места (поиск, координаты, метка на карте)."""

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QComboBox, QApplication, QCompleter,
)
from PySide6.QtCore import Signal, Qt, QTimer, QStringListModel, QLocale
from PySide6.QtGui import QDoubleValidator

from ui.map_view import MapView
from ui.widgets_combo import CenteredComboBox
from ui.workers import GeocodeWorker
from core import config

from PySide6.QtWidgets import QStyledItemDelegate, QStyle

class _CenteredItemDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        option.displayAlignment = Qt.AlignCenter
        super().paint(painter, option, index)

class PlaceTab(QWidget):
    """Выбор места. Излучает place_changed(lat, lon) при смене метки."""

    place_changed = Signal(float, float)

    def __init__(self):
        super().__init__()
        self._results = []
        self._worker = None
        self._marker_set = False
        # Только стили с валидным ключом: показывать недоступные бессмысленно —
        # у них и превью серое, и скачивание упадёт с MissingApiKeyError.
        self._providers = config.available_providers()
        self._provider_keys = list(self._providers.keys())
        # Кэш подсказок: нужен, чтобы по выбранной строке найти координаты.
        self._suggest_cache = []
        self._suggest_worker = None

        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(8)

        # ── Поиск ──
        search_row = QHBoxLayout()
        search_row.addWidget(QLabel("Населённый пункт:"))
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Например: Екатеринбург")
        self.search_edit.returnPressed.connect(self._do_search)
        search_row.addWidget(self.search_edit, 1)
        self.search_btn = QPushButton("Найти")
        self.search_btn.clicked.connect(self._do_search)
        search_row.addWidget(self.search_btn)
        root.addLayout(search_row)

        # ── Автодополнение населённых пунктов ──
        # У Nominatim нет отдельного autocomplete-эндпоинта, поэтому дёргаем
        # обычный /search. КРИТИЧНО: только через дебаунс. Без него запрос
        # уходил бы на каждую букву — это нарушение Usage Policy (лимит ~1
        # req/sec) и прямой путь к бану по IP.
        self._suggest_timer = QTimer(self)
        self._suggest_timer.setSingleShot(True)
        self._suggest_timer.setInterval(500)   # пауза после последней буквы
        self._suggest_timer.timeout.connect(self._fetch_suggestions)

        self._completer_model = QStringListModel(self)
        self._completer = QCompleter(self._completer_model, self)
        self._completer.setCaseSensitivity(Qt.CaseInsensitive)
        # Unfiltered: список уже отфильтрован сервером, повторно резать нечего.
        self._completer.setCompletionMode(QCompleter.UnfilteredPopupCompletion)
        self._completer.setMaxVisibleItems(8)
        self._completer.activated.connect(self._on_suggestion_picked)
        self.search_edit.setCompleter(self._completer)
        # textEdited, а не textChanged: срабатывает только на ввод человеком,
        # не на программный setText() — иначе load_settings() слал бы запрос.
        self.search_edit.textEdited.connect(self._on_search_typed)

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
        # Только цифры, 4 знака после точки, в допустимых диапазонах.
        # QLocale.C обязателен: иначе на русской Windows валидатор ждёт запятую
        # как десятичный разделитель и отвергает «56.8389».
        c_locale = QLocale(QLocale.C)

        lat_validator = QDoubleValidator(-90.0, 90.0, 4)
        lat_validator.setNotation(QDoubleValidator.StandardNotation)
        lat_validator.setLocale(c_locale)

        lon_validator = QDoubleValidator(-180.0, 180.0, 4)
        lon_validator.setNotation(QDoubleValidator.StandardNotation)
        lon_validator.setLocale(c_locale)

        # ── Координаты ──
        coord_row = QHBoxLayout()
        coord_row.addWidget(QLabel("Широта:"))
        self.lat_edit = QLineEdit("56.8389")
        self.lat_edit.setValidator(lat_validator)
        self.lat_edit.setFixedWidth(70)
        self.lat_edit.setAlignment(Qt.AlignCenter)
        self.lat_edit.returnPressed.connect(self._apply_coords)
        self.lat_edit.textEdited.connect(
            lambda t, e=self.lat_edit: self._fix_decimal_comma(t, e))
        coord_row.addWidget(self.lat_edit)
        coord_row.addWidget(QLabel("Долгота:"))
        self.lon_edit = QLineEdit("60.6057")
        self.lon_edit.setValidator(lon_validator)
        self.lon_edit.setFixedWidth(70)
        self.lon_edit.setAlignment(Qt.AlignCenter)
        self.lon_edit.returnPressed.connect(self._apply_coords)
        self.lon_edit.textEdited.connect(
            lambda t, e=self.lon_edit: self._fix_decimal_comma(t, e))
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
        style_row.addWidget(self.style_combo)
        style_row.addStretch(1)   # прижимаем поле влево, пустое место — справа
        root.addLayout(style_row)

        hint_row = QHBoxLayout()
        hint_row.setSpacing(12)
        hint = QLabel("Кликните по карте или введите координаты / название.")
        hint.setObjectName("Muted")
        # Разрешаем hint сжиматься (а не налезать на индикатор зума).
        from PySide6.QtWidgets import QSizePolicy
        hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        hint_row.addWidget(hint, 1)
        # Индикатор зума / масштаба — справа, синий и жирнее для заметности.
        self.zoom_label = QLabel("")
        self.zoom_label.setObjectName("ZoomHint")
        self.zoom_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        # Не даём индикатору сжиматься — он всегда виден целиком.
        self.zoom_label.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        hint_row.addWidget(self.zoom_label, 0)
        root.addLayout(hint_row)

        # ── Карта ──
        self.map = MapView()
        self.map.clicked.connect(self._on_map_click)
        self.map.ready.connect(self._on_map_ready)
        self.map.zoom_changed.connect(self._on_zoom_changed)
        root.addWidget(self.map, 1)

    def _on_zoom_changed(self, z):
        from core.geo import meters_per_pixel
        try:
            lat = float(self.lat_edit.text())
        except ValueError:
            lat = 56.84
        mpp = meters_per_pixel(z, lat)
        self.zoom_label.setText(f"Зум: {z}  ·  {mpp:.1f} м/пикс")

    # ── Смена стиля карты ──
    def _on_style_changed(self, idx):
        if 0 <= idx < len(self._provider_keys):
            self.map.set_style(self._provider_keys[idx])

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

    # ── Автодополнение ──
    def _on_search_typed(self, text):
        """Пользователь печатает → перезапуск дебаунса.
        Запрос уйдёт только после паузы в 500 мс, а не на каждую букву."""
        if len(text.strip()) < 3:
            self._suggest_timer.stop()
            self._suggest_cache = []
            self._completer_model.setStringList([])
            return
        # start() на уже запущенном таймере = рестарт отсчёта с нуля.
        self._suggest_timer.start()

    def _fetch_suggestions(self):
        """Дебаунс истёк → запрашиваем подсказки у геокодера."""
        query = self.search_edit.text().strip()
        if len(query) < 3:
            return
        # Результат предыдущего worker'а уже неактуален — отцепляем его,
        # иначе он может перезаписать подсказки более свежего запроса.
        if self._suggest_worker is not None:
            try:
                self._suggest_worker.done.disconnect()
                self._suggest_worker.failed.disconnect()
            except (RuntimeError, TypeError):
                pass
        self._suggest_worker = GeocodeWorker(query)
        self._suggest_worker.done.connect(self._fill_suggestions)
        # Ошибку глушим намеренно: подсказки — вспомогательная функция, ронять
        # из-за них UI незачем. Явный поиск по кнопке сообщит о проблеме сам.
        self._suggest_worker.failed.connect(lambda _msg: None)
        self._suggest_worker.start()

    def _fill_suggestions(self, results):
        """Заполняет выпадающий список подсказок."""
        self._suggest_cache = results or []
        names = [r.get("display_name", "") for r in self._suggest_cache
                 if r.get("display_name")]
        self._completer_model.setStringList(names)
        # Показываем popup, только если поле всё ещё в фокусе: пользователь мог
        # уйти на карту, пока летел запрос — всплывающий список поверх карты
        # выглядел бы как баг.
        if names and self.search_edit.hasFocus():
            self._completer.complete()

    def _on_suggestion_picked(self, text):
        """Пользователь выбрал подсказку → сразу ставим метку."""
        for item in self._suggest_cache:
            if item.get("display_name") != text:
                continue
            try:
                lat = float(item["lat"])
                lon = float(item["lon"])
            except (KeyError, ValueError, TypeError):
                return
            self._set_place(lat, lon, center=True)
            return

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

    def _apply_coords(self):
        try:
            lat = float(self.lat_edit.text())
            lon = float(self.lon_edit.text())
        except ValueError:
            return
        if not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
            return
        self._set_place(lat, lon, center=True)

    def _paste_coords(self):
        """Вставляет координаты из буфера обмена.

        Понимает распространённые форматы:
          «56.8389, 60.6057», «56.8389 60.6057», «56,8389 60,6057»
        (запятая как десятичный разделитель — как в Яндекс.Картах)."""
        import re
        text = (QApplication.clipboard().text() or "").strip()
        if not text:
            return
        # Числа с точкой ИЛИ с запятой в роли десятичного разделителя.
        nums = re.findall(r"[-+]?\d+(?:[.,]\d+)?", text)
        if len(nums) < 2:
            return
        try:
            lat = float(nums[0].replace(",", "."))
            lon = float(nums[1].replace(",", "."))
        except ValueError:
            return
        if not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
            return
        self._set_place(lat, lon, center=True)

    # ── Клик по карте ──
    def _on_map_click(self, lat, lon):
        self._set_place(lat, lon, center=False)

    # ── Общая установка места ──
    def _set_place(self, lat, lon, center=False):
        self.lat_edit.setText(f"{lat:.4f}")
        self.lon_edit.setText(f"{lon:.4f}")
        self.map.set_marker(lat, lon)
        if center:
            self.map.set_view(lat, lon)
        self._marker_set = True
        self.place_changed.emit(lat, lon)

    def has_marker(self):
        return self._marker_set

    def get_coords(self):
        try:
            return float(self.lat_edit.text()), float(self.lon_edit.text())
        except ValueError:
            return None

    # ── Сохранение настроек вкладки ──
    def save_settings(self, s):
        """Сохраняет введённый населённый пункт и выбранный стиль карты."""
        s.setValue("place/query", self.search_edit.text())
        s.setValue("place/style", self.style_combo.currentIndex())

    def load_settings(self, s):
        """Восстанавливает населённый пункт и стиль карты прошлой сессии."""
        query = s.value("place/query")
        if query:
            # setText() не эмитит textEdited → автодополнение не сработает
            # и лишнего запроса к геокодеру при старте не будет.
            self.search_edit.setText(str(query))
        style = s.value("place/style", type=int)
        if style is not None and 0 <= style < self.style_combo.count():
            self.style_combo.setCurrentIndex(style)
