"""Вкладка 3: сетка фрагментов (деление области на квадраты A1, B1…)."""

import os
import time

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QLineEdit,
    QPushButton, QComboBox, QCheckBox, QFrame, QFileDialog, QProgressBar,
    QMessageBox, QSpinBox,
)
from PySide6.QtCore import Qt, Signal, QSize, QTimer
from PySide6.QtGui import QIcon, QIntValidator

# Пределы размеров (сторона квадрата, км).
# Область — до 999 км; фрагмент — до 99 км (больше не имеет смысла: фрагмент
# должен быть заметно меньше области, иначе сетка вырождается в один квадрат).
AREA_MIN_KM = 1
AREA_MAX_KM = 999
FRAG_MIN_KM = 1
FRAG_MAX_KM = 99

from core import config
from core.grid import (build_grid_centers, fragment_png_path, col_label,
                       grid_center_deg)
from core.geo import tile2deg, meters_per_pixel
from ui.map_view import MapView
from ui.widgets_combo import CenteredComboBox
from ui.style_dialog import make_style_row
from ui.workers import DownloadWorker


class GridTab(QWidget):
    """Сетка фрагментов. Слушает координаты из вкладки 1.
    При клике по своей карте рассылает новые координаты обратно."""

    # Новые координаты после клика по карте этой вкладки.
    place_changed = Signal(float, float)
    add_style_requested = Signal()      # нажата «+» у списка стилей
    edit_style_requested = Signal()     # нажат ✎ у списка стилей
    remove_style_requested = Signal()   # нажата «−» у списка стилей

    def __init__(self):
        super().__init__()
        self._lat = 56.8389
        self._lon = 60.6057
        self._has_place = False
        self._grid_shown = False
        self._zoom_guard = False
        self._worker = None
        # Только стили с валидным API-ключом (см. config.available_providers).
        self._providers = config.available_providers()
        self._provider_keys = list(self._providers.keys())
        self._style_key = self._provider_keys[0]
        self._palette_keys = list(config.OVERLAY_PALETTE.keys())

        root = QHBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(10)

        # ═══ Левая колонка ═══
        left = QVBoxLayout()
        left.setSpacing(8)

        # Карточка параметров.
        card = QFrame()
        card.setObjectName("Card")
        cg = QGridLayout(card)
        cg.setContentsMargins(14, 14, 14, 14)
        cg.setHorizontalSpacing(10)
        cg.setVerticalSpacing(10)

        title = QLabel("Параметры сетки")
        title.setObjectName("CardTitle")
        cg.addWidget(title, 0, 0, 1, 3)

        # Дебаунс пересчёта сетки.
        # Поля шлют textChanged на КАЖДЫЙ символ, а _on_size_changed делает
        # авто-подбор зума и полный пересчёт сетки с перерисовкой карты. Ввод
        # «100» давал три пересчёта подряд (1 → 10 → 100), каждый с залпом
        # запросов тайлов. Лишние залпы никто не отменяет — сервер видит
        # всплеск и троттлит, тайлы актуального зума не доезжают.
        self._size_timer = QTimer(self)
        self._size_timer.setSingleShot(True)
        self._size_timer.setInterval(400)
        self._size_timer.timeout.connect(self._apply_size)

        # Размер области (сторона квадрата в км).
        cg.addWidget(QLabel("Размер области (ШxВ км):"), 1, 0)
        self.area_perim = QLineEdit("8")
        # Только целые 1–999: буквы и 4-я цифра не вводятся.
        self.area_perim.setValidator(QIntValidator(AREA_MIN_KM, AREA_MAX_KM, self))
        self.area_perim.setFixedWidth(60)
        self.area_perim.setAlignment(Qt.AlignCenter)
        self.area_perim.textChanged.connect(self._on_size_changed)
        cg.addWidget(self.area_perim, 1, 1)

        # Размер фрагмента (сторона квадрата в км).
        cg.addWidget(QLabel("Размер фрагмента (ШxВ км):"), 2, 0)
        self.frag_perim = QLineEdit("4")
        # Только целые 1–99: буквы и 3-я цифра не вводятся.
        self.frag_perim.setValidator(QIntValidator(FRAG_MIN_KM, FRAG_MAX_KM, self))
        self.frag_perim.setFixedWidth(60)
        self.frag_perim.setAlignment(Qt.AlignCenter)
        self.frag_perim.textChanged.connect(self._on_size_changed)
        cg.addWidget(self.frag_perim, 2, 1)

        # Зум (авто-подбор под размер фрагмента, можно править вручную).
        cg.addWidget(QLabel("Зум:"), 3, 0)
        zoom_row = QHBoxLayout()
        zoom_row.setSpacing(6)
        self.zoom_spin = QSpinBox()
        self.zoom_spin.setRange(1, 19)
        self.zoom_spin.setValue(15)
        self.zoom_spin.setFixedWidth(60)
        self.zoom_spin.setAlignment(Qt.AlignCenter)
        self.zoom_spin.setButtonSymbols(QSpinBox.NoButtons)
        self.zoom_spin.valueChanged.connect(self._on_zoom_spin)
        zoom_row.addWidget(self.zoom_spin)
        # Кнопки-степперы (как на вкладке 2).
        icons_dir = os.path.join(os.path.dirname(__file__), "icons")
        step_col = QVBoxLayout()
        step_col.setSpacing(1)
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
        # Подсказка про зум — сразу справа от кнопок (как на вкладке 2).
        self.zoom_label = QLabel("")
        self.zoom_label.setObjectName("Muted")
        zoom_row.addSpacing(8)
        zoom_row.addWidget(self.zoom_label)
        zoom_row.addStretch(1)
        zoom_widget = QWidget()
        zoom_widget.setLayout(zoom_row)
        # Без отступов: иначе спинбокс сдвигается вправо относительно полей
        # «Размер области» / «Размер фрагмента», которые лежат в ячейке напрямую.
        zoom_row.setContentsMargins(0, 0, 0, 0)
        cg.addWidget(zoom_widget, 3, 1, 1, 2)

        # Стиль карты (синхронизирован с остальными вкладками).
        cg.addWidget(QLabel("Стиль карты:"), 4, 0)
        self.style_combo = CenteredComboBox()
        for v in self._providers.values():
            self.style_combo.addItem(v[0])
        self.style_combo.currentIndexChanged.connect(self._on_style_combo)
        cg.addLayout(make_style_row(
            self.style_combo, self._provider_keys,
            self.add_style_requested.emit, self.edit_style_requested.emit,
            self.remove_style_requested.emit),
            4, 1, 1, 2)

        # Папка.
        cg.addWidget(QLabel("Папка:"), 5, 0)
        self.dir_edit = QLineEdit()
        self.dir_edit.setReadOnly(True)
        self._dir_full = config.OUTPUT_FRAGMENTS
        cg.addWidget(self.dir_edit, 5, 1)
        browse = QPushButton("Обзор")
        browse.clicked.connect(self._choose_dir)
        cg.addWidget(browse, 5, 2)

        # Цвет сетки + без сетки.
        cg.addWidget(QLabel("Цвет сетки:"), 6, 0)
        self.color_combo = CenteredComboBox()
        for name in config.OVERLAY_PALETTE:
            self.color_combo.addItem(name)
        self.color_combo.currentIndexChanged.connect(self._on_style_changed)
        cg.addWidget(self.color_combo, 6, 1)
        self.no_grid_cb = QCheckBox("Без сетки")
        self.no_grid_cb.stateChanged.connect(self._on_style_changed)
        cg.addWidget(self.no_grid_cb, 6, 2)

        left.addWidget(card)

        # Кнопки расчёта + кэш.
        calc_row = QHBoxLayout()
        calc_btn = QPushButton("Рассчитать сетку")
        calc_btn.clicked.connect(lambda: self._recalc(snap=True))
        calc_row.addWidget(calc_btn)
        self.show_btn = QPushButton("Показать сетку")
        self.show_btn.clicked.connect(self._toggle_grid)
        calc_row.addWidget(self.show_btn)
        calc_row.addStretch(1)
        self.cache_btn = QPushButton("Кэш")
        self.cache_btn.clicked.connect(self._manage_cache)
        calc_row.addWidget(self.cache_btn)
        self.proxy_btn = QPushButton("Прокси")
        self.proxy_btn.setToolTip("Если карта не скачивается, подключите прокси")
        self.proxy_btn.clicked.connect(self._manage_proxy)
        calc_row.addWidget(self.proxy_btn)
        left.addLayout(calc_row)

        # Инфо о сетке.
        self.info_label = QLabel("")
        self.info_label.setObjectName("ZoomHint")   # синий, как на вкладке 2
        left.addWidget(self.info_label)

        left.addStretch(1)

        # Контейнер: кнопки + прогресс.
        bottom_box = QWidget()
        bottom_col = QVBoxLayout(bottom_box)
        bottom_col.setContentsMargins(0, 0, 0, 0)
        bottom_col.setSpacing(5)

        actions = QWidget()
        btn_row = QHBoxLayout(actions)
        btn_row.setContentsMargins(0, 0, 0, 0)
        self.download_btn = QPushButton("Скачать сетку")
        self.download_btn.setObjectName("Accent")
        btn_row.addWidget(self.download_btn)
        self.cancel_btn = QPushButton("Отменить")
        self.cancel_btn.setEnabled(False)
        btn_row.addWidget(self.cancel_btn)
        btn_row.addStretch(1)
        show_res = QPushButton("Показать результат")
        show_res.clicked.connect(self._open_results)
        btn_row.addWidget(show_res)
        bottom_col.addWidget(actions)

        self.progress = QProgressBar()
        self.progress.setValue(0)
        self.progress.setTextVisible(True)
        self.progress.setFormat("%p%")
        bottom_col.addWidget(self.progress)
        # Статус скачивания — ПОД прогресс-баром (как на вкладке 2).
        self.progress_label = QLabel("")
        self.progress_label.setObjectName("ZoomHint")
        bottom_col.addWidget(self.progress_label)
        left.addWidget(bottom_box)

        # Фиксированная ширина левой колонки — чтобы область карты была
        # одинаковой на вкладках 2 и 3 (иначе колонка «дышит» под контент).
        left_host = QWidget()
        left_host.setLayout(left)
        left_host.setFixedWidth(660)
        root.addWidget(left_host, 0)

        # ═══ Правая колонка: карта ═══
        self.map = MapView()
        self.map.ready.connect(self._on_map_ready)
        # Клик по карте ставит метку в точку клика.
        self.map.clicked.connect(self._on_map_click)
        # Зум карты (колесо/кнопки) ↔ поле «Зум».
        self.map.zoom_changed.connect(self._on_map_zoom)
        # Правая колонка: заголовок + карта (единообразно с вкладками 4–5).
        right = QVBoxLayout()
        right.setSpacing(4)          # минимальный отступ до карты
        preview_label = QLabel("Сетка на карте")
        preview_label.setObjectName("CardTitle")
        right.addWidget(preview_label)
        right.addWidget(self.map, 1)
        root.addLayout(right, 1)

        self.download_btn.clicked.connect(self._start_download)
        self.cancel_btn.clicked.connect(self._cancel_download)
        self._set_dir(self._dir_full)   # показать путь сокращённо
        self._update_state()

    # ── Клик по карте вкладки 3 ставит метку в точку клика ──
    def _on_map_click(self, lat, lon):
        """Метка переезжает в точку клика, сетка пересчитывается.
        Карту НЕ ре-центрируем (вид не дёргается), координаты рассылаем наверх."""
        self._lat = lat
        self._lon = lon
        self._has_place = True
        if self.map._is_ready:
            self.map.set_marker(lat, lon)
        self._recalc(snap=True)
        self._update_state()
        # Рассылаем наверх (main_window свяжет с остальными вкладками).
        self.place_changed.emit(lat, lon)

    # ── Приём координат из вкладки 1 ──
    def set_place(self, lat, lon):
        self._lat = lat
        self._lon = lon
        self._has_place = True
        if self.map._is_ready:
            # Зум берём из поля (был жёстко зашит 12 — карта и поле расходились).
            from PySide6.QtCore import QTimer
            self._zoom_guard = True
            self.map.set_view(lat, lon, self.zoom_spin.value())
            QTimer.singleShot(300, self._release_zoom_guard)
            self.map.set_marker(lat, lon)
        self._recalc(snap=True)
        self._update_state()

    def _on_map_ready(self):
        # Применяем текущий стиль: без этого карта остаётся пустой (белой)
        # до первой смены стиля в комбобоксе — тайловый слой не создан.
        self.map.set_style(self._style_key)
        if self._has_place:
            from PySide6.QtCore import QTimer
            self._zoom_guard = True
            self.map.set_view(self._lat, self._lon, self.zoom_spin.value())
            QTimer.singleShot(300, self._release_zoom_guard)
            self.map.set_marker(self._lat, self._lon)
        if self._grid_shown:
            self._draw_grid()

    # ── Параметры ──
    def _side_to_radius(self, edit, default):
        """Сторона квадрата (км) → «радиус» (полусторона) для build_grid_centers."""
        try:
            side = float(edit.text().replace(",", "."))
        except (ValueError, AttributeError):
            side = default * 2
        if side <= 0:
            side = default * 2
        return side / 2.0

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

    def _on_style_combo(self, idx):
        """Смена стиля карты в комбобоксе → применяем к карте и запоминаем ключ."""
        if 0 <= idx < len(self._provider_keys):
            self._style_key = self._provider_keys[idx]
            if self.map._is_ready:
                self.map.set_style(self._style_key)

    def _zoom_for_area(self):
        """Текущий зум из спинбокса."""
        return self.zoom_spin.value()

    def _auto_zoom_for_frag(self):
        """Авто-подбор зума под размер ФРАГМЕНТА: фрагмент должен целиком
        помещаться в разумное число пикселей (чтобы файл был читаемым)."""
        frag_r = self._side_to_radius(self.frag_perim, 2.0)
        side_m = frag_r * 2 * 1000.0
        if side_m <= 0:
            return self.zoom_spin.value()
        target_px = 2000.0        # целевой размер фрагмента в пикселях
        best = 1
        for z in range(1, 20):
            mpp = meters_per_pixel(z, self._lat)
            side_px = side_m / mpp
            if side_px <= target_px:
                best = z
            else:
                break
        return max(1, min(19, best))

    def _on_zoom_spin(self):
        """Ручное изменение зума → двигаем карту и пересчитываем сетку."""
        if self._zoom_guard:
            return
        from PySide6.QtCore import QTimer
        self._zoom_guard = True
        if self.map._is_ready:
            self.map.set_view(self._lat, self._lon, self.zoom_spin.value())
        # set_view асинхронный (JS): ответный zoom_changed придёт позже,
        # поэтому снимаем гвард с задержкой — иначе он перебьёт поле.
        QTimer.singleShot(300, self._release_zoom_guard)
        self._recalc()

    def _release_zoom_guard(self):
        self._zoom_guard = False

    def _on_map_zoom(self, z):
        """Зум карты изменился (колесо/кнопки) → обновляем поле."""
        if self._zoom_guard:
            return
        self._zoom_guard = True
        self.zoom_spin.setValue(z)
        self._zoom_guard = False
        self._recalc()

    def _build_centers(self):
        area_r = self._side_to_radius(self.area_perim, 4.0)
        frag_r = self._side_to_radius(self.frag_perim, 2.0)
        zoom = self._zoom_for_area()
        return build_grid_centers(self._lat, self._lon, area_r, frag_r, zoom), zoom

    def _on_size_changed(self):
        """Размер изменён → перезапуск дебаунса.
        Пересчёт произойдёт, когда пользователь закончит ввод, а не на каждый
        набранный символ."""
        self._size_timer.start()   # start() на активном таймере = рестарт

    def _apply_size(self):
        """Дебаунс истёк → авто-подбор зума + пересчёт сетки."""
        self._zoom_guard = True
        self.zoom_spin.setValue(self._auto_zoom_for_frag())
        self._zoom_guard = False
        self._recalc(snap=True)

    # ── Расчёт ──
    def _recalc(self, snap=False):
        """snap=True — притянуть метку ровно в центр сетки.

        При зуме/скролле НЕ притягиваем: смена зума меняет размер тайлов,
        а значит и центр сетки — метка бы «уползала» на каждый шаг колеса."""
        (centers, cols, rows, tpf), zoom = self._build_centers()
        if snap and self._has_place and centers:
            c = grid_center_deg(centers, zoom)
            if c and (abs(c[0] - self._lat) > 1e-9 or abs(c[1] - self._lon) > 1e-9):
                self._lat, self._lon = c
                if self.map._is_ready:
                    self.map.set_marker(self._lat, self._lon)
                # Пересобираем сетку от новой (центрированной) позиции.
                (centers, cols, rows, tpf), zoom = self._build_centers()
        total = cols * rows
        tiles = total * tpf * tpf
        first = centers[0][0] if centers else "A1"
        last = centers[-1][0] if centers else "A1"
        self.info_label.setText(
            f"Сетка: {cols}×{rows} = {total} фрагментов  ({first} … {last})\n"
            f"Тайлов/фрагмент: {tpf}×{tpf}  |  Всего: ~{tiles}")
        # Подсказка про зум (рядом с полем — само число не дублируем).
        mpp = meters_per_pixel(zoom, self._lat)
        hint = config.ZOOM_HINTS.get(zoom, f"~{mpp:.1f} м/пикс")
        self.zoom_label.setText(hint)
        if self._grid_shown:
            self._draw_grid()

    # ── Отрисовка сетки ──
    def _toggle_grid(self):
        self._grid_shown = not self._grid_shown
        if self._grid_shown:
            self.show_btn.setText("Скрыть сетку")
            self._draw_grid()
        else:
            self.show_btn.setText("Показать сетку")
            self.map.clear_grid()

    def _current_color(self):
        from ui.tab_helpers import color_hex
        return color_hex(self.color_combo)

    def _draw_grid(self):
        if not self.map._is_ready:
            return
        (centers, cols, rows, tpf), zoom = self._build_centers()
        color = self._current_color()
        no_grid = self.no_grid_cb.isChecked()

        if no_grid:
            # Только внешняя рамка всей области.
            gx0 = min(c[1] for c in centers)
            gx1 = max(c[2] for c in centers)
            gy0 = min(c[3] for c in centers)
            gy1 = max(c[4] for c in centers)
            n_lat, w_lon = tile2deg(gx0, gy0, zoom)
            s_lat, e_lon = tile2deg(gx1 + 1, gy1 + 1, zoom)
            self.map.set_grid([[n_lat, s_lat, w_lon, e_lon, ""]], color)
            return

        cells = []
        for label, x0, x1, y0, y1 in centers:
            n_lat, w_lon = tile2deg(x0, y0, zoom)
            s_lat, e_lon = tile2deg(x1 + 1, y1 + 1, zoom)
            cells.append([n_lat, s_lat, w_lon, e_lon, label])
        self.map.set_grid(cells, color)

    def _on_style_changed(self):
        if self._grid_shown:
            self._draw_grid()

    def _update_state(self):
        self.download_btn.setEnabled(self._has_place and self._worker is None)

    def _set_dir(self, path):
        """Показывает путь от папки results (всё до неё — многоточием).
        Полный путь — в тултипе. Пример: …\\results\\fragments"""
        self._dir_full = path
        norm = path.replace("/", os.sep).replace("\\", os.sep)
        parts = norm.split(os.sep)
        # Ищем «results» и показываем от неё.
        try:
            i = [p.lower() for p in parts].index("results")
            shown = "…" + os.sep + os.sep.join(parts[i:])
        except ValueError:
            # Нет папки results — показываем последние две части.
            shown = ("…" + os.sep + os.sep.join(parts[-2:])
                     if len(parts) > 2 else path)
        self.dir_edit.setText(shown)
        self.dir_edit.setToolTip(path)

    def _current_dir(self):
        """Полный путь папки (не сокращённый)."""
        return getattr(self, "_dir_full", "") or config.OUTPUT_FRAGMENTS

    # ── Файлы / кэш ──
    def _choose_dir(self):
        d = QFileDialog.getExistingDirectory(self, "Папка для фрагментов",
                                             self._current_dir())
        if d:
            self._set_dir(d)

    def _manage_cache(self):
        from ui.tab_helpers import manage_cache
        manage_cache(self)

    def _manage_proxy(self):
        from ui.proxy_dialog import ProxyDialog
        ProxyDialog(self).exec()

    def _open_results(self):
        from ui.tab_helpers import open_folder
        open_folder(self._current_dir())

    # ── Стиль карты (приходит из вкладки 2) ──
    def set_style_key(self, key):
        # Проверяем по доступным, а не по всем: вкладка 2 не может прислать
        # недоступный стиль, но подстраховка на случай старых настроек.
        if key in self._providers:
            self._style_key = key

    # ── Скачивание ──
    def _start_download(self):
        if self._worker is not None:
            return
        if not self._has_place:
            QMessageBox.information(self, "Скачивание",
                                    "Сначала выберите место на вкладке 1.")
            return

        (centers, cols, rows, tpf), zoom = self._build_centers()
        if not centers:
            QMessageBox.warning(self, "Скачивание", "Сетка пуста.")
            return

        out_dir = self._current_dir()
        prefix = "map_"   # фиксированный префикс: map_A1.png, map_B1.png…
        _name, url, retina = self._providers[self._style_key]

        # Запоминаем параметры сетки: вкладка 5 (склейка) должна строить
        # ТУ ЖЕ сетку, иначе не найдёт скачанные фрагменты.
        from PySide6.QtCore import QSettings
        st = QSettings()
        st.setValue("grid/last_zoom", zoom)
        st.setValue("grid/last_area", self.area_perim.text())
        st.setValue("grid/last_frag", self.frag_perim.text())
        st.setValue("grid/last_lat", self._lat)
        st.setValue("grid/last_lon", self._lon)
        st.setValue("grid/last_dir", out_dir)
        st.sync()

        total_tiles = len(centers) * tpf * tpf
        if total_tiles > 400:
            from ui.tab_helpers import ask_yes_no
            if not ask_yes_no(
                    self, "Много тайлов",
                    f"{len(centers)} фрагментов, ~{total_tiles} тайлов.\n"
                    f"Это может занять время и нагрузить сервер OSM.\n\nПродолжить?"):
                return

        jobs = []
        for label, x0, x1, y0, y1 in centers:
            col_letter = "".join(ch for ch in label if ch.isalpha())
            path = fragment_png_path(out_dir, prefix, label, col_letter)
            jobs.append({
                "x_min": x0, "x_max": x1, "y_min": y0, "y_max": y1,
                "zoom": zoom, "retina": retina, "url": url, "path": path,
                "label": label,
            })

        self._worker = DownloadWorker(jobs)
        self._worker.progress.connect(self._on_progress)
        self._worker.finished.connect(self._on_finished)
        self._worker.cancelled.connect(self._on_cancelled)
        self._worker.failed.connect(self._on_failed)
        self._worker.tile_error.connect(lambda m: None)

        self._set_downloading(True)
        self.progress.setRange(0, total_tiles)
        self.progress.setValue(0)
        self.progress_label.setText("Подготовка…")
        self._dl_start_ts = time.monotonic()   # для оценки времени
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
        if status:
            text += f"  ·  {status}"
        # Оценка оставшегося времени по фактической скорости.
        elapsed = time.monotonic() - getattr(self, "_dl_start_ts",
                                             time.monotonic())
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
            return f"{seconds // 60} мин"
        h, m = seconds // 3600, (seconds % 3600) // 60
        return f"{h} ч {m} мин" if m else f"{h} ч"

    def _on_finished(self, saved):
        self._set_downloading(False)
        self.progress.setValue(self.progress.maximum())
        self.progress_label.setText(f"Готово: сохранено {len(saved)} фрагментов")
        self._cleanup_worker()
        QMessageBox.information(
            self, "Готово", f"Скачано фрагментов: {len(saved)}")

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

    def _set_downloading(self, active):
        self.download_btn.setEnabled(not active and self._has_place)
        self.cancel_btn.setEnabled(active)
        self.cache_btn.setEnabled(not active)

    def _cleanup_worker(self):
        if self._worker is not None:
            self._worker.wait()
            self._worker = None
        # После завершения перерисуем инфо о сетке при следующем recalc.

    # ── Настройки (QSettings) ──
    def save_settings(self, s):
        s.setValue("grid/area_perim", self.area_perim.text())
        s.setValue("grid/frag_perim", self.frag_perim.text())
        s.setValue("grid/dir", self._current_dir())
        s.setValue("grid/zoom", self.zoom_spin.value())
        s.setValue("grid/color", self.color_combo.currentIndex())
        s.setValue("grid/style", self.style_combo.currentIndex())
        s.setValue("grid/no_grid", self.no_grid_cb.isChecked())

    def load_settings(self, s):
        area = s.value("grid/area_perim")
        if area:
            self.area_perim.setText(str(area))
        frag = s.value("grid/frag_perim")
        if frag:
            self.frag_perim.setText(str(frag))
        d = s.value("grid/dir")
        if d:
            self._set_dir(str(d))
        zoom = s.value("grid/zoom", type=int)
        if zoom:
            self._zoom_guard = True
            self.zoom_spin.setValue(zoom)
            self._zoom_guard = False
        color = s.value("grid/color", type=int)
        if color is not None and 0 <= color < self.color_combo.count():
            self.color_combo.setCurrentIndex(color)
        style = s.value("grid/style", type=int)
        if style is not None and 0 <= style < self.style_combo.count():
            self.style_combo.setCurrentIndex(style)
        no_grid = s.value("grid/no_grid", type=bool)
        if no_grid is not None:
            self.no_grid_cb.setChecked(no_grid)