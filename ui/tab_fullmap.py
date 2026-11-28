"""Вкладка 2: полномасштабная карта (зум, масштаб, стиль, превью, оценка)."""

import os
import time

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QLineEdit,
    QPushButton, QComboBox, QSpinBox, QFrame, QFileDialog, QProgressBar,
    QMessageBox, QStyledItemDelegate, QSizePolicy,
)
from PySide6.QtCore import Qt, Signal, QSize, QTimer
from PySide6.QtGui import QIcon, QIntValidator

# Точность координат: 5 знаков ≈ 1 метр на местности.
# Должна совпадать с COORD_PRECISION во вкладке 1, иначе одно и то же место
# показывалось бы с разной точностью на разных вкладках.
COORD_PRECISION = 5

# Размер области (сторона квадрата, км). Максимум 999 — это ~1 млн тайлов
# на крупном зуме, дальше скачивание становится бессмысленным.
AREA_MIN_KM = 1
AREA_MAX_KM = 999

from core import config
from core.geo import (
    bbox_from_center, estimate_grid, meters_per_pixel,
    print_scale, zoom_for_scale, centered_grid,
)
from ui.map_view import MapView
from ui.widgets import Segmented
from ui.widgets_combo import CenteredComboBox
from ui.style_dialog import make_style_row
from ui.workers import DownloadWorker


class _CenteredItemDelegate(QStyledItemDelegate):
    """Центрирует текст пунктов в раскрытом списке комбобокса."""
    def paint(self, painter, option, index):
        option.displayAlignment = Qt.AlignCenter
        super().paint(painter, option, index)


class FullmapTab(QWidget):
    """Полномасштабная карта. Слушает координаты из вкладки 1.
    При перетаскивании метки на своей карте рассылает новые координаты
    обратно (сигнал place_changed) — чтобы обновились обе вкладки."""

    # Новые координаты после перетаскивания метки на этой вкладке.
    place_changed = Signal(float, float)
    add_style_requested = Signal()      # нажата «+» у списка стилей
    edit_style_requested = Signal()     # нажат ✎ у списка стилей
    remove_style_requested = Signal()   # нажата «−» у списка стилей

    def __init__(self):
        super().__init__()
        self._lat = 56.8389
        self._lon = 60.6057
        self._has_place = False
        self._zoom_guard = False
        self._worker = None
        # Только стили с валидным API-ключом (см. config.available_providers).
        self._providers = config.available_providers()
        self._provider_keys = list(self._providers.keys())

        root = QHBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(10)

        # ═══ Левая колонка: параметры ═══
        left = QVBoxLayout()
        left.setSpacing(8)

        params = QFrame()
        params.setObjectName("Card")
        pg = QGridLayout(params)
        pg.setContentsMargins(14, 14, 14, 14)
        pg.setHorizontalSpacing(10)
        pg.setVerticalSpacing(10)

        title = QLabel("Область")
        title.setObjectName("CardTitle")
        pg.addWidget(title, 0, 0, 1, 4)

        # Координаты из вкладки 1.
        coord_row = QHBoxLayout()
        coord_row.addWidget(QLabel("Широта:"))
        self.lat_value = QLabel("—")
        self.lat_value.setStyleSheet("color:#2f6fed; font-weight:600;")
        coord_row.addWidget(self.lat_value)
        coord_row.addSpacing(16)
        coord_row.addWidget(QLabel("Долгота:"))
        self.lon_value = QLabel("—")
        self.lon_value.setStyleSheet("color:#2f6fed; font-weight:600;")
        coord_row.addWidget(self.lon_value)
        coord_row.addSpacing(16)
        # Дебаунс перерисовки карты.
        # perim_edit шлёт textChanged на КАЖДЫЙ символ. Без дебаунса ввод «100»
        # давал три полных перерисовки: авто-зум под 1 км → set_view(z=15),
        # под 10 км → set_view(z=12), под 100 км → set_view(z=8). Каждый
        # set_view — залп запросов тайлов; первые два уже не нужны, но Leaflet
        # их не отменяет. Сервер видит всплеск, троттлит — и тайлы АКТУАЛЬНОГО
        # зума не доезжают. Отсюда белые квадраты именно на этой вкладке.
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(400)
        self._preview_timer.timeout.connect(self._apply_params)

        coord_row.addWidget(QLabel("Размер области (ШxВ км):"))
        self.perim_edit = QLineEdit("4")
        # Только целые числа 1–999: буквы не вводятся, 4-я цифра отсекается.
        self.perim_edit.setValidator(QIntValidator(AREA_MIN_KM, AREA_MAX_KM, self))
        self.perim_edit.setFixedWidth(56)   # под три цифры
        self.perim_edit.setAlignment(Qt.AlignCenter)
        self.perim_edit.textChanged.connect(self._on_params_changed)
        coord_row.addWidget(self.perim_edit)
        coord_row.addStretch(1)
        pg.addLayout(coord_row, 1, 0, 1, 4)

        # Подсказка: что означает синяя рамка на карте.
        # Плашка QFrame#HintPill — тот же вид, что на вкладках 1 и 4.
        # В отличие от вкладки 1, здесь колонка узкая, поэтому плашка тянется
        # по ширине карточки, а текст переносится (setWordWrap).
        hint_box = QFrame()
        hint_box.setObjectName("HintPill")
        hb = QHBoxLayout(hint_box)
        hb.setContentsMargins(14, 8, 14, 8)
        hint = QLabel("💡 Синей рамкой показана область для сохранения. "
                      "Метку можно перетащить прямо на карте.")
        hint.setStyleSheet("color:#2f6fed; font-weight:600;")
        hint.setWordWrap(True)
        hb.addWidget(hint)
        pg.addWidget(hint_box, 2, 0, 1, 4)

        left.addWidget(params)

        # ═══ Карточка «Параметры» ═══
        params2 = QFrame()
        params2.setObjectName("Card")
        pg2 = QGridLayout(params2)
        pg2.setContentsMargins(14, 14, 14, 14)
        pg2.setHorizontalSpacing(10)
        pg2.setVerticalSpacing(10)

        ptitle = QLabel("Параметры")
        ptitle.setObjectName("CardTitle")
        pg2.addWidget(ptitle, 0, 0, 1, 4)

        # Зум.
        pg2.addWidget(QLabel("Зум:"), 1, 0)
        zoom_row = QHBoxLayout()
        zoom_row.setSpacing(4)
        self.zoom_spin = QSpinBox()
        self.zoom_spin.setObjectName("ZoomBox")
        self.zoom_spin.setRange(1, 19)
        self.zoom_spin.setValue(15)
        self.zoom_spin.setFixedWidth(45)
        self.zoom_spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.zoom_spin.setAlignment(Qt.AlignCenter)
        self.zoom_spin.lineEdit().setAlignment(Qt.AlignCenter)
        self.zoom_spin.valueChanged.connect(self._on_zoom_spin)
        zoom_row.addWidget(self.zoom_spin)

        # Отдельные кнопки вверх/вниз с иконками-стрелками.
        icons_dir = os.path.join(os.path.dirname(__file__), "icons")
        step_col = QVBoxLayout()
        step_col.setSpacing(0)
        self.zoom_up = QPushButton()
        self.zoom_up.setObjectName("Stepper")
        self.zoom_up.setFixedSize(24, 18)
        self.zoom_up.setIcon(QIcon(os.path.join(icons_dir, "chevron_up.svg")))
        self.zoom_up.setIconSize(QSize(12, 7))
        self.zoom_up.clicked.connect(lambda: self.zoom_spin.stepBy(1))
        self.zoom_down = QPushButton()
        self.zoom_down.setObjectName("Stepper")
        self.zoom_down.setFixedSize(24, 18)
        self.zoom_down.setIcon(QIcon(os.path.join(icons_dir, "chevron_down.svg")))
        self.zoom_down.setIconSize(QSize(12, 7))
        self.zoom_down.clicked.connect(lambda: self.zoom_spin.stepBy(-1))
        step_col.addWidget(self.zoom_up)
        step_col.addWidget(self.zoom_down)
        zoom_row.addLayout(step_col)

        self.zoom_hint = QLabel("")
        self.zoom_hint.setObjectName("Muted")
        zoom_row.addSpacing(8)
        zoom_row.addWidget(self.zoom_hint)
        zoom_row.addStretch(1)
        pg2.addLayout(zoom_row, 1, 1, 1, 3)

        # Масштаб карты (задаёт детализацию = зум).
        pg2.addWidget(QLabel("Масштаб карты:"), 2, 0)
        self.scale_combo = CenteredComboBox()
        self.scale_combo.addItem("— выбрать —", None)
        for label, val in config.MAP_SCALE_PRESETS:
            self.scale_combo.addItem(label, val)
        self._center_combo(self.scale_combo)
        self.scale_combo.currentIndexChanged.connect(self._on_scale_selected)
        pg2.addWidget(self.scale_combo, 2, 1, 1, 2)

        # Стиль.
        pg2.addWidget(QLabel("Стиль:"), 3, 0)
        self.style_combo = CenteredComboBox()
        for v in self._providers.values():
            self.style_combo.addItem(v[0])
        self._center_combo(self.style_combo)
        self.style_combo.currentIndexChanged.connect(self._on_style_changed)
        pg2.addLayout(make_style_row(
            self.style_combo, self._provider_keys,
            self.add_style_requested.emit, self.edit_style_requested.emit,
            self.remove_style_requested.emit),
            3, 1, 1, 3)

        # Файл.
        pg2.addWidget(QLabel("Файл:"), 4, 0)
        self.file_edit = QLineEdit()
        self.file_edit.setReadOnly(True)
        self._file_full = os.path.join(config.OUTPUT_FULLMAP, "map.png")
        pg2.addWidget(self.file_edit, 4, 1, 1, 2)
        browse = QPushButton("Обзор")
        browse.clicked.connect(self._choose_file)
        pg2.addWidget(browse, 4, 3)

        # Формат файла.
        pg2.addWidget(QLabel("Формат файла:"), 5, 0)
        fmt_row = QHBoxLayout()
        self.seg_fmt = Segmented([("PNG", "png"), ("JPEG", "jpg"),
                                  ("PDF", "pdf")])
        self.seg_fmt.changed.connect(self._on_fmt_changed)
        fmt_row.addWidget(self.seg_fmt)
        fmt_row.addStretch(1)
        pg2.addLayout(fmt_row, 5, 1, 1, 3)

        left.addWidget(params2)

        # Строка под карточкой: слева живая оценка, справа Кэш / Прокси.
        info_row = QHBoxLayout()
        info_row.setContentsMargins(0, 0, 0, 0)
        self.info_label = QLabel("")
        self.info_label.setObjectName("ZoomHint")
        info_row.addWidget(self.info_label)
        info_row.addStretch(1)
        self.cache_btn = QPushButton("Кэш")
        self.cache_btn.clicked.connect(self._manage_cache)
        info_row.addWidget(self.cache_btn)
        self.proxy_btn = QPushButton("Прокси")
        self.proxy_btn.setToolTip("Если карта не скачивается, подключите прокси")
        self.proxy_btn.clicked.connect(self._manage_proxy)
        info_row.addWidget(self.proxy_btn)
        left.addLayout(info_row)

        # Растяжка толкает кнопки и прогресс в самый низ.
        left.addStretch(1)

        # Кнопки: Скачать + Отменить слева, Показать результат справа.
        # Отдельный контейнер, у прогресс-бара.
        self.actions_container = QWidget()
        btn_row = QHBoxLayout(self.actions_container)
        btn_row.setContentsMargins(0, 0, 0, 0)
        self.download_btn = QPushButton("Скачать карту")
        self.download_btn.setObjectName("Accent")
        btn_row.addWidget(self.download_btn)
        self.cancel_btn = QPushButton("Отменить")
        self.cancel_btn.setEnabled(False)
        btn_row.addWidget(self.cancel_btn)
        btn_row.addStretch(1)
        show_btn = QPushButton("Показать результат")
        show_btn.clicked.connect(self._open_results)
        btn_row.addWidget(show_btn)
        # Контейнер: кнопки + прогресс (spacing=5).
        bottom_box = QWidget()
        bottom_col = QVBoxLayout(bottom_box)
        bottom_col.setContentsMargins(0, 0, 0, 0)
        bottom_col.setSpacing(5)      # как на вкладке 3 (эталон)
        bottom_col.addWidget(self.actions_container)
        # Прогресс-бар, под ним — статус со счётчиком тайлов и оценкой времени.
        self.progress = QProgressBar()
        self.progress.setValue(0)
        self.progress.setTextVisible(True)
        self.progress.setFormat("%p%")
        bottom_col.addWidget(self.progress)
        self.progress_label = QLabel("")
        self.progress_label.setObjectName("ZoomHint")
        bottom_col.addWidget(self.progress_label)
        left.addWidget(bottom_box)

        # Левая колонка: фиксированная ширина — панель не сжимается
        # и подписи не обрезаются на широких мониторах.
        left_host = QWidget()
        left_host.setLayout(left)
        left_host.setFixedWidth(660)
        root.addWidget(left_host, 0)

        # ═══ Правая колонка: превью-карта ═══
        self.map = MapView()
        self.map.ready.connect(self._on_map_ready)
        self.map.zoom_changed.connect(self._on_map_zoom)
        # Клик / перетаскивание метки на этой карте → обновить координаты.
        self.map.clicked.connect(self._on_map_click)
        # Правая колонка: заголовок + карта (единообразно с вкладками 4–5).
        right = QVBoxLayout()
        right.setSpacing(4)          # минимальный отступ до карты
        preview_label = QLabel("Область скачивания")
        preview_label.setObjectName("CardTitle")
        right.addWidget(preview_label)
        right.addWidget(self.map, 1)
        root.addLayout(right, 1)

        self.download_btn.clicked.connect(self._start_download)
        self.cancel_btn.clicked.connect(self._cancel_download)
        self._set_file(self._file_full)   # показать путь сокращённо
        self._update_download_state()

    def _center_combo(self, combo):
        """Оставлено для совместимости: центровка теперь встроена в
        CenteredComboBox (см. ui/widgets_combo.py). Ничего не делает."""
        return

    # ── Перетаскивание / клик метки на карте вкладки 2 ──
    def _on_map_click(self, lat, lon):
        """Метку перетащили (или кликнули) на этой карте.
        Обновляем координаты и рамку БЕЗ ре-центрирования карты (чтобы вид
        не дёргался), затем рассылаем координаты наверх — обновятся обе вкладки."""
        self._lat = lat
        self._lon = lon
        self._has_place = True
        self.lat_value.setText(f"{lat:.{COORD_PRECISION}f}")
        self.lon_value.setText(f"{lon:.{COORD_PRECISION}f}")
        # Переставляем метку в точку клика и обновляем рамку области.
        if self.map._is_ready:
            self.map.set_marker(lat, lon)
            self._draw_area_rect()
        self._update_info()
        self._update_download_state()
        # Рассылаем наверх (main_window свяжет с вкладкой 1).
        self.place_changed.emit(lat, lon)

    # ── Приём координат из вкладки 1 ──
    def set_place(self, lat, lon):
        self._lat = lat
        self._lon = lon
        self._has_place = True
        self.lat_value.setText(f"{lat:.{COORD_PRECISION}f}")
        self.lon_value.setText(f"{lon:.{COORD_PRECISION}f}")
        self._update_preview()
        self._update_download_state()

    # ── Готовность карты ──
    def _on_map_ready(self):
        self._update_preview()

    def _side_to_radius(self):
        """Сторона квадрата (км) → «радиус» (полусторона, км) для bbox."""
        try:
            side = float(self.perim_edit.text().replace(",", "."))
        except ValueError:
            side = 4.0
        if side <= 0:
            side = 4.0
        return side / 2.0

    # ── Превью ──
    def _update_preview(self):
        if not self.map._is_ready:
            return
        self.map.set_view(self._lat, self._lon, self.zoom_spin.value())
        self.map.set_marker(self._lat, self._lon)
        self._draw_area_rect()
        self._update_info()

    def _draw_area_rect(self):
        """Рисует рамку по ТОЧНОЙ области, которая будет сохранена после обрезки
        по центру: гео-квадрат со стороной 2*radius вокруг метки. Именно эта
        область вырезается из склеенного блока тайлов, поэтому рамка совпадает
        со скачанным PNG, а метка — ровно в центре рамки."""
        radius = self._side_to_radius()
        bbox = bbox_from_center(self._lat, self._lon, radius)
        self.map.set_rect(bbox["lat_north"], bbox["lat_south"],
                          bbox["lon_west"], bbox["lon_east"])

    def _auto_zoom_for_side(self):
        """Подбирает зум так, чтобы сторона области целиком влезала в превью.
        Сторона 1 км → ~18, 40 км → ~13. Возвращает зум в диапазоне 1..19."""
        radius = self._side_to_radius()
        side_m = radius * 2 * 1000.0        # сторона области в метрах
        if side_m <= 0:
            return self.zoom_spin.value()
        target_px = 1000.0                  # целевая ширина области в пикселях
        best = 1
        for z in range(1, 20):
            mpp = meters_per_pixel(z, self._lat)
            side_px = side_m / mpp
            if side_px <= target_px:
                best = z
            else:
                break
        return max(1, min(19, best))

    def _on_params_changed(self):
        """Параметр изменён → перезапуск дебаунса.
        Перерисовка карты произойдёт, когда пользователь закончит ввод."""
        self._preview_timer.start()   # start() на активном таймере = рестарт

    def _apply_params(self):
        """Дебаунс истёк → пересчитываем зум и перерисовываем карту."""
        # Авто-подбор зума под новый размер области (перекрывает ручной).
        self._zoom_guard = True
        self.zoom_spin.setValue(self._auto_zoom_for_side())
        self._zoom_guard = False
        self._update_preview()

    # ── Зум: двусторонняя связь ──
    def _on_zoom_spin(self):
        if self._zoom_guard:
            return
        self._zoom_guard = True
        if self.map._is_ready:
            self.map.set_view(self._lat, self._lon, self.zoom_spin.value())
        self._zoom_guard = False
        self._sync_scale_from_zoom()   # подсветить масштаб (или снять выбор)
        self._update_info()

    def _on_map_zoom(self, z):
        if self._zoom_guard:
            return
        self._zoom_guard = True
        self.zoom_spin.setValue(z)
        self._zoom_guard = False
        self._sync_scale_from_zoom()   # подсветить масштаб (или снять выбор)
        self._update_info()

    # ── Масштаб карты ↔ зум (двусторонняя связь) ──
    def _on_scale_selected(self, idx):
        """Выбран масштаб → подбираем зум и двигаем карту.
        Зум ставим под гвардом (чтобы не сработал _sync_scale_from_zoom
        и не сбросил выбор), поэтому карту обновляем явно."""
        if self._zoom_guard:
            return
        val = self.scale_combo.currentData()
        if val is None:
            return
        z = max(1, min(19, zoom_for_scale(val, self._lat, config.DEFAULT_DPI)))
        self._zoom_guard = True
        self.zoom_spin.setValue(z)
        if self.map._is_ready:
            self.map.set_view(self._lat, self._lon, z)
        self._zoom_guard = False
        self._update_info()

    def _sync_scale_from_zoom(self):
        """Зум изменился → показываем соответствующий масштаб.
        Если точного пресета нет — «— выбрать —» (зум можно крутить свободно)."""
        if self._zoom_guard:
            return
        zoom = self.zoom_spin.value()
        match = None
        for i in range(1, self.scale_combo.count()):     # 0 — «— выбрать —»
            val = self.scale_combo.itemData(i)
            if val is None:
                continue
            if zoom_for_scale(val, self._lat, config.DEFAULT_DPI) == zoom:
                match = i
                break
        self._zoom_guard = True
        self.scale_combo.setCurrentIndex(match if match is not None else 0)
        self._zoom_guard = False

    def add_style(self, key):
        """Новый пользовательский стиль: в конец списка, карте — новый конфиг."""
        self._providers[key] = config.PROVIDERS[key]
        self._provider_keys.append(key)
        self.style_combo.addItem(config.PROVIDERS[key][0])
        self.map.refresh_styles()

    def update_style(self, key):
        """Изменены название/адрес пользовательского стиля."""
        idx = self._provider_keys.index(key)
        self._providers[key] = config.PROVIDERS[key]
        self.style_combo.setItemText(idx, config.PROVIDERS[key][0])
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

    def _on_style_changed(self, idx):
        if 0 <= idx < len(self._provider_keys):
            self.map.set_style(self._provider_keys[idx])

    # ── Оценка ──
    def _update_info(self):
        radius = self._side_to_radius()
        zoom = self.zoom_spin.value()
        _, _, _, _, cols, rows, _ = centered_grid(self._lat, self._lon,
                                                  radius, zoom)
        total = cols * rows
        mpp = meters_per_pixel(zoom, self._lat)
        scale = print_scale(zoom, self._lat, config.DEFAULT_DPI)
        size_mb = total * 20 / 1024
        hint = config.ZOOM_HINTS.get(zoom, f"~{mpp:.1f} м/пикс")
        self.zoom_hint.setText(hint)
        self.info_label.setText(
            f"Тайлов: {total}  ·  ~{size_mb:.0f} МБ  ·  "
            f"масштаб ≈ 1:{int(scale):,}".replace(",", " "))

    def _update_download_state(self):
        ok = self._has_place and self._worker is None
        self.download_btn.setEnabled(ok)

    # ── Файл ──
    def _next_free_path(self, path):
        """Возвращает путь с автоинкрементным номером: map_001.png, map_002.png…
        Берёт папку, базовое имя И РАСШИРЕНИЕ из path."""
        folder = os.path.dirname(path) or config.OUTPUT_FULLMAP
        os.makedirs(folder, exist_ok=True)
        base, ext = os.path.splitext(os.path.basename(path))
        ext = ext or ".png"
        # Отрезаем уже имеющийся хвост _NNN, чтобы не плодить map_001_002.
        import re
        base = re.sub(r"_\d+$", "", base) or "map"
        n = 1
        while True:
            candidate = os.path.join(folder, f"{base}_{n:03d}{ext}")
            if not os.path.exists(candidate):
                return candidate
            n += 1

    def _set_file(self, path):
        """Показывает путь от папки results (всё до неё — многоточием).
        Полный путь — в тултипе. Пример: …\\results\\fullmap\\map_003.png"""
        self._file_full = path
        norm = path.replace("/", os.sep).replace("\\", os.sep)
        parts = norm.split(os.sep)
        try:
            i = [p.lower() for p in parts].index("results")
            shown = "…" + os.sep + os.sep.join(parts[i:])
        except ValueError:
            shown = ("…" + os.sep + os.sep.join(parts[-2:])
                     if len(parts) > 2 else path)
        self.file_edit.setText(shown)
        self.file_edit.setToolTip(path)

    def _current_file(self):
        """Полный путь к файлу (не сокращённый)."""
        return (getattr(self, "_file_full", "")
                or os.path.join(config.OUTPUT_FULLMAP, "map.png"))

    def _current_fmt(self):
        """Выбранный формат файла: png / jpg / pdf."""
        return self.seg_fmt.value() if hasattr(self, "seg_fmt") else "png"

    def _on_fmt_changed(self, fmt):
        """Смена формата → меняем расширение в пути файла."""
        base = os.path.splitext(self._current_file())[0]
        ext = "jpg" if fmt == "jpg" else fmt
        self._set_file(f"{base}.{ext}")

    def _choose_file(self):
        filters = {
            "png": "PNG (*.png)",
            "jpg": "JPEG (*.jpg *.jpeg)",
            "pdf": "PDF (*.pdf)",
        }
        path, _ = QFileDialog.getSaveFileName(
            self, "Сохранить карту", self._current_file(),
            filters.get(self._current_fmt(), "PNG (*.png)"))
        if path:
            self._set_file(path)

    def _manage_cache(self):
        from ui.tab_helpers import manage_cache
        manage_cache(self)

    def _manage_proxy(self):
        from ui.proxy_dialog import ProxyDialog
        ProxyDialog(self).exec()

    def _open_results(self):
        from ui.tab_helpers import open_folder
        folder = os.path.dirname(self._current_file()) or config.OUTPUT_FULLMAP
        open_folder(folder)

    # ── Скачивание ──
    def _current_provider(self):
        idx = self.style_combo.currentIndex()
        key = self._provider_keys[max(0, idx)]
        _name, url, retina = self._providers[key]
        return url, retina

    def _start_download(self):
        if self._worker is not None:
            return
        if not self._has_place:
            QMessageBox.information(self, "Скачивание",
                                    "Сначала выберите место на вкладке 1.")
            return

        path = self._current_file().strip()
        if not path:
            QMessageBox.warning(self, "Скачивание", "Укажите файл для сохранения.")
            return
        fmt = self._current_fmt()
        # Итоговое имя — в выбранном формате.
        ext = "." + ("jpg" if fmt == "jpg" else fmt)
        path = os.path.splitext(path)[0] + ext
        # Автоинкремент: каждый результат — новое имя (map_001, map_002…).
        path = self._next_free_path(path)
        self._set_file(path)

        radius = self._side_to_radius()
        zoom = self.zoom_spin.value()
        x_min, x_max, y_min, y_max, cols, rows, _ = centered_grid(
            self._lat, self._lon, radius, zoom)
        url, retina = self._current_provider()

        total = cols * rows
        if total > 400:
            from ui.tab_helpers import ask_yes_no
            if not ask_yes_no(
                    self, "Много тайлов",
                    f"Будет скачано {total} тайлов. Это может занять время "
                    f"и нагрузить сервер OSM.\n\nПродолжить?"):
                return

        job = {
            "x_min": x_min, "x_max": x_max, "y_min": y_min, "y_max": y_max,
            "zoom": zoom, "retina": retina, "url": url,
            # Воркер умеет только PNG — качаем в PNG, конвертируем
            # в выбранный формат уже в _on_finished.
            "path": os.path.splitext(path)[0] + ".png",
            # Точная обрезка по центру: метка окажется ровно в середине PNG.
            "crop_center": (self._lat, self._lon, radius),
        }
        self._worker = DownloadWorker([job])
        self._worker.progress.connect(self._on_progress)
        self._worker.finished.connect(self._on_finished)
        self._worker.cancelled.connect(self._on_cancelled)
        self._worker.failed.connect(self._on_failed)
        self._worker.blocked.connect(self._on_blocked)
        self._worker.tile_error.connect(lambda m: None)  # можно логировать

        self._set_downloading(True)
        self._dl_start_ts = time.monotonic()
        self.progress.setRange(0, total)
        self.progress.setValue(0)
        self.progress_label.setText("Подготовка…")
        self._worker.start()

    def _cancel_download(self):
        if self._worker is not None:
            self._worker.cancel()
            self.progress_label.setText("Отмена…")
            self.cancel_btn.setEnabled(False)

    def _on_progress(self, done, total, status):
        self.progress.setRange(0, total)
        self.progress.setValue(done)
        pct = int(done * 100 / total) if total else 0
        text = f"Скачано {done} из {total} тайлов ({pct}%)"
        # Оценка оставшегося времени по фактической скорости.
        elapsed = time.monotonic() - getattr(self, "_dl_start_ts", time.monotonic())
        if done > 0 and elapsed > 1.0 and done < total:
            rate = done / elapsed                 # тайлов в секунду
            if rate > 0:
                remaining = (total - done) / rate
                text += f"  ·  осталось ~{self._fmt_eta(remaining)}"
        self.progress_label.setText(text)

    @staticmethod
    def _fmt_eta(seconds):
        """Секунды → человекочитаемая оценка: '45 с', '3 мин', '1 ч 12 мин'."""
        seconds = int(seconds)
        if seconds < 60:
            return f"{seconds} с"
        if seconds < 3600:
            m = seconds // 60
            return f"{m} мин"
        h = seconds // 3600
        m = (seconds % 3600) // 60
        return f"{h} ч {m} мин" if m else f"{h} ч"

    def _on_finished(self, saved):
        self._set_downloading(False)
        self.progress.setValue(self.progress.maximum())
        self._cleanup_worker()
        result_path = saved[0] if saved else ""
        if not result_path:
            self.progress_label.setText("Готово")
            return
        # Скачивание пишет PNG. Если выбран другой формат — конвертируем
        # и удаляем промежуточный PNG.
        fmt = self._current_fmt()
        if fmt != "png":
            try:
                result_path = self._convert_result(result_path, fmt)
            except Exception as e:
                QMessageBox.warning(
                    self, "Конвертация",
                    f"Карта скачана, но не удалось сохранить в {fmt.upper()}:\n"
                    f"{e}\n\nОставлен PNG.")
        self.progress_label.setText("Готово")
        self._set_file(result_path)
        from ui.tab_helpers import open_file
        open_file(result_path)

    def _convert_result(self, png_path, fmt):
        """PNG → JPEG/PDF. Возвращает путь итогового файла."""
        from PIL import Image
        out_path = os.path.splitext(png_path)[0] + (
            ".jpg" if fmt == "jpg" else ".pdf")
        with Image.open(png_path) as im:
            im = im.convert("RGB")   # JPEG/PDF не поддерживают альфа-канал
            if fmt == "jpg":
                im.save(out_path, "JPEG", quality=92, optimize=True)
            else:
                im.save(out_path, "PDF", resolution=float(config.DEFAULT_DPI))
        try:
            os.remove(png_path)      # промежуточный PNG больше не нужен
        except OSError:
            pass
        return out_path

    def _on_cancelled(self):
        self._set_downloading(False)
        self.progress.setValue(0)
        self.progress_label.setText("Отменено")
        self._cleanup_worker()

    def _on_failed(self, msg):
        self._set_downloading(False)
        self.progress_label.setText("Ошибка")
        self._cleanup_worker()
        QMessageBox.critical(self, "Ошибка скачивания", msg)

    def _on_blocked(self, code):
        self._set_downloading(False)
        self.progress_label.setText(f"Доступ заблокирован (HTTP {code})")
        self._cleanup_worker()
        QMessageBox.warning(
            self, "Доступ заблокирован",
            f"Сервер карт заблокировал доступ (HTTP {code}).\n\n"
            f"Скачивание остановлено. Попробуйте включить или выключить VPN "
            f"(либо сменить IP-адрес) и повторите попытку.\n\n"
            f"Если блокировка повторяется — сделайте паузу на несколько минут "
            f"или выберите другой стиль карты.")

    def _set_downloading(self, active):
        self.download_btn.setEnabled(not active and self._has_place)
        self.cancel_btn.setEnabled(active)
        self.cache_btn.setEnabled(not active)

    def _cleanup_worker(self):
        if self._worker is not None:
            self._worker.wait()
            self._worker = None
    # ── Настройки (QSettings) ──
    def save_settings(self, s):
        s.setValue("fullmap/perimeter", self.perim_edit.text())
        s.setValue("fullmap/zoom", self.zoom_spin.value())
        s.setValue("fullmap/style", self.style_combo.currentIndex())
        s.setValue("fullmap/fmt", self._current_fmt())
        s.setValue("fullmap/scale", self.scale_combo.currentIndex())
        s.setValue("fullmap/file", self._current_file())

    def load_settings(self, s):
        fmt = s.value("fullmap/fmt")
        if fmt:
            self.seg_fmt.set_value(str(fmt), silent=True)
        perim = s.value("fullmap/perimeter")
        if perim:
            self.perim_edit.setText(str(perim))
        zoom = s.value("fullmap/zoom", type=int)
        if zoom:
            self.zoom_spin.setValue(zoom)
        style = s.value("fullmap/style", type=int)
        if style is not None and 0 <= style < self.style_combo.count():
            self.style_combo.setCurrentIndex(style)
        scale = s.value("fullmap/scale", type=int)
        if scale is not None and 0 <= scale < self.scale_combo.count():
            # Восстанавливаем без пересчёта зума (сигнал заглушаем): зум уже
            # восстановлен выше своим сохранённым значением.
            self.scale_combo.blockSignals(True)
            self.scale_combo.setCurrentIndex(scale)
            self.scale_combo.blockSignals(False)
        path = s.value("fullmap/file")
        if path:
            self._set_file(str(path))