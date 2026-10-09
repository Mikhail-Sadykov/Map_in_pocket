"""Вкладка 5: просмотр и сборка (склейка фрагментов в обзорное изображение)."""

import os
import io

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QLineEdit,
    QPushButton, QComboBox, QCheckBox, QFrame, QFileDialog, QScrollArea,
    QMessageBox, QProgressBar, QSizePolicy,
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap, QImage, QIntValidator

# Пределы размеров (сторона квадрата, км) — те же, что на вкладке 3.
# Значения ДОЛЖНЫ совпадать: склейка восстанавливает ту же сетку, по которой
# качались фрагменты, и расхождение пределов означало бы, что вкладка 3 могла
# скачать сетку, которую вкладка 5 не сможет описать.
AREA_MIN_KM = 1
AREA_MAX_KM = 999
FRAG_MIN_KM = 1
FRAG_MAX_KM = 99

# Префикс имён фрагментов. Жёстко зашит: вкладка 3 сохраняет их именно так
# (map_A1.png, map_B1.png…). Раньше здесь было редактируемое поле, но менять
# его было нельзя — любое другое значение просто ломало поиск файлов.
FRAGMENT_PREFIX = "map_"

from core import config
from ui.stitch_worker import StitchWorker
from ui.widgets_combo import CenteredComboBox
from ui.widgets_zoom import ZoomButton


class AssembleTab(QWidget):
    """Просмотр и сборка. Склеивает скачанные фрагменты."""

    def __init__(self):
        super().__init__()
        self._lat = 56.8389
        self._lon = 60.6057
        self._result_img = None
        self._centers = None
        self._cols = 0
        self._rows = 0
        self._preview_zoom = 1.0
        self._fit_mode = True     # карта вписана в область (без пустот)
        self._pix_plain = None
        self._pix_grid = None
        # Дросселирование зума колесом (иначе прокрутка лагает).
        from PySide6.QtCore import QTimer
        self._pending_zoom = 1.0
        self._zoom_timer = QTimer(self)
        self._zoom_timer.setSingleShot(True)
        self._zoom_timer.timeout.connect(self._apply_pending_zoom)
        self._worker = None
        # Путь последнего сохранённого файла — по нему работает кнопка
        # «Показать результат». До сохранения файла на диске нет.
        self._saved_path = None
        self._palette_keys = list(config.OVERLAY_PALETTE.keys())

        root = QHBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(10)

        # ═══ Левая колонка: параметры ═══
        left = QVBoxLayout()
        left.setSpacing(8)

        card = QFrame()
        card.setObjectName("Card")
        cg = QGridLayout(card)
        cg.setContentsMargins(14, 14, 14, 14)
        cg.setHorizontalSpacing(10)
        cg.setVerticalSpacing(12)

        title = QLabel("Просмотр и сборка")
        title.setObjectName("CardTitle")
        cg.addWidget(title, 0, 0, 1, 3)
        sub = QLabel("Склейте скачанные фрагменты в общую карту.")
        sub.setObjectName("Muted")
        cg.addWidget(sub, 1, 0, 1, 3)

        # Периметр области / фрагмента (для восстановления сетки).
        cg.addWidget(QLabel("Размер области (ШxВ км):"), 2, 0)
        self.area_perim = QLineEdit("16")
        # Только целые 1–999: буквы и 4-я цифра не вводятся.
        self.area_perim.setValidator(QIntValidator(AREA_MIN_KM, AREA_MAX_KM, self))
        self.area_perim.setFixedWidth(60)
        self.area_perim.setAlignment(Qt.AlignCenter)
        cg.addWidget(self.area_perim, 2, 1)

        cg.addWidget(QLabel("Размер фрагмента (ШxВ км):"), 3, 0)
        self.frag_perim = QLineEdit("8")
        # Только целые 1–99: буквы и 3-я цифра не вводятся.
        self.frag_perim.setValidator(QIntValidator(FRAG_MIN_KM, FRAG_MAX_KM, self))
        self.frag_perim.setFixedWidth(60)
        self.frag_perim.setAlignment(Qt.AlignCenter)
        cg.addWidget(self.frag_perim, 3, 1)

        # Папка фрагментов.
        cg.addWidget(QLabel("Папка фрагментов:"), 5, 0)
        self.dir_edit = QLineEdit()
        self.dir_edit.setReadOnly(True)
        self._dir_full = config.OUTPUT_FRAGMENTS
        cg.addWidget(self.dir_edit, 5, 1)
        browse = QPushButton("Обзор")
        browse.clicked.connect(self._choose_dir)
        cg.addWidget(browse, 5, 2)

        # Цвет сетки — выше галочек: сначала выбираешь чем рисовать,
        # потом где показывать.
        cg.addWidget(QLabel("Цвет сетки:"), 6, 0)
        self.color_combo = CenteredComboBox()
        for name in config.OVERLAY_PALETTE:
            self.color_combo.addItem(name)
        # Цвет попадает в файл — при смене пересохраняем.
        self.color_combo.currentIndexChanged.connect(self._on_grid_toggled)
        cg.addWidget(self.color_combo, 6, 1)

        # Две галочки про сетку — источник путаницы, поэтому названия явно
        # указывают, на ЧТО каждая влияет, а подсказка ниже поясняет разницу.
        self.grid_cb = QCheckBox(
            "Нанести сетку с подписями — сохраняется в overview.png")
        self.grid_cb.setChecked(True)
        # Галочку можно переключить ПОСЛЕ склейки — тогда сохранённый файл
        # разойдётся с настройкой. Пересохраняем.
        self.grid_cb.stateChanged.connect(self._on_grid_toggled)
        cg.addWidget(self.grid_cb, 7, 0, 1, 3)

        self.preview_grid_cb = QCheckBox("Показать сетку в превью (справа)")
        self.preview_grid_cb.stateChanged.connect(self._refresh_preview)
        cg.addWidget(self.preview_grid_cb, 8, 0, 1, 3)

        left.addWidget(card)

        # Инфо.
        self.info_label = QLabel("")
        self.info_label.setObjectName("Muted")
        left.addWidget(self.info_label)

        left.addStretch(1)

        # Кнопки.
        btn_row = QHBoxLayout()
        self.stitch_btn = QPushButton("Склеить из фрагментов")
        self.stitch_btn.setObjectName("Accent")
        self.stitch_btn.clicked.connect(self._start_stitch)
        btn_row.addWidget(self.stitch_btn)
        btn_row.addStretch(1)
        self.show_btn = QPushButton("Показать результат")
        self.show_btn.setEnabled(False)
        self.show_btn.clicked.connect(self._open_results)
        btn_row.addWidget(self.show_btn)
        left.addLayout(btn_row)

        # Прогресс склейки + статус (как на вкладке 2).
        self.progress = QProgressBar()
        self.progress.setValue(0)
        self.progress.setTextVisible(True)
        self.progress.setFormat("%p%")
        left.addWidget(self.progress)
        self.progress_label = QLabel("")
        self.progress_label.setObjectName("ZoomHint")
        left.addWidget(self.progress_label)

        # Левая колонка фиксированной ширины — как на вкладках 2–4.
        left_host = QWidget()
        left_host.setLayout(left)
        left_host.setFixedWidth(660)
        root.addWidget(left_host, 0)

        # ═══ Правая колонка: просмотр результата ═══
        right = QVBoxLayout()
        right.setSpacing(4)
        head = QHBoxLayout()
        preview_title = QLabel("Результат склейки")
        preview_title.setObjectName("CardTitle")
        head.addWidget(preview_title)
        head.addStretch(1)
        right.addLayout(head)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setStyleSheet(
            "QScrollArea { background:#ffffff; border:1px solid #e6eaf2;"
            " border-radius:12px; }")
        self.image_label = QLabel("Нажмите «Склеить из фрагментов»,\n"
                                  "чтобы собрать карту из скачанных плиток.")
        self.image_label.setAlignment(Qt.AlignCenter)
        self.image_label.setObjectName("Muted")
        self.scroll.setWidget(self.image_label)
        # Зум колесом мыши прямо над превью.
        self.scroll.viewport().installEventFilter(self)

        # ── Кнопки зума ПОВЕРХ превью (как у Leaflet: вертикально, слева сверху) ──
        # Кнопки зума: символы рисуются линиями (точный центр), стиль Leaflet.
        self.zoom_in_btn = ZoomButton("+", self.scroll.viewport())
        self.zoom_in_btn.setFixedSize(32, 32)
        self.zoom_in_btn.setProperty("roundTop", True)
        self.zoom_in_btn.setProperty("cornerRadius", 2)
        self.zoom_in_btn.clicked.connect(lambda: self._zoom_preview(1.25))
        self.zoom_out_btn = ZoomButton("-", self.scroll.viewport())
        self.zoom_out_btn.setFixedSize(32, 32)
        self.zoom_out_btn.setProperty("roundBottom", True)
        self.zoom_out_btn.setProperty("cornerRadius", 2)
        self.zoom_out_btn.clicked.connect(lambda: self._zoom_preview(1 / 1.25))
        self._place_zoom_buttons()
        right.addWidget(self.scroll, 1)

        root.addLayout(right, 1)

        self._set_dir(self._dir_full)   # показать путь сокращённо

    def showEvent(self, event):
        """При открытии вкладки подставляем параметры последнего скачивания
        с вкладки 3 — чтобы склейка искала ровно те фрагменты, что скачаны."""
        super().showEvent(event)
        from PySide6.QtCore import QSettings
        st = QSettings()
        area = st.value("grid/last_area")
        frag = st.value("grid/last_frag")
        d = st.value("grid/last_dir")
        if area:
            self.area_perim.setText(str(area))
        if frag:
            self.frag_perim.setText(str(frag))
        if d and os.path.isdir(str(d)):
            self._set_dir(str(d))

    # ── Приём координат из вкладки 1 ──
    def set_place(self, lat, lon):
        self._lat = lat
        self._lon = lon

    # ── Параметры ──
    def _side_to_radius(self, edit, default):
        """Сторона квадрата (км) → «радиус» (полусторона) для build_grid_centers.

        ВАЖНО: формула должна совпадать с вкладкой 3, иначе склейка построит
        другую сетку, чем та, по которой качались фрагменты (раньше здесь
        было /8 — область получалась вчетверо меньше)."""
        try:
            side = float(edit.text().replace(",", "."))
        except (ValueError, AttributeError):
            side = default * 2
        if side <= 0:
            side = default * 2
        return side / 2.0

    def _current_color(self):
        from ui.tab_helpers import color_rgb
        return color_rgb(self.color_combo)

    def _set_dir(self, path):
        """Показывает путь от папки results (всё до неё — многоточием).
        Полный путь — в тултипе. Пример: …\\results\\fragments"""
        self._dir_full = path
        norm = path.replace("/", os.sep).replace("\\", os.sep)
        parts = norm.split(os.sep)
        try:
            i = [p.lower() for p in parts].index("results")
            shown = "…" + os.sep + os.sep.join(parts[i:])
        except ValueError:
            shown = ("…" + os.sep + os.sep.join(parts[-2:])
                     if len(parts) > 2 else path)
        self.dir_edit.setText(shown)
        self.dir_edit.setToolTip(path)

    def _current_dir(self):
        """Полный путь папки (не сокращённый)."""
        return getattr(self, "_dir_full", "") or config.OUTPUT_FRAGMENTS

    # ── Склейка ──
    def _start_stitch(self):
        folder = self._current_dir()
        if not os.path.isdir(folder):
            QMessageBox.warning(self, "Сборка",
                                "Папка с фрагментами не найдена.")
            return
        self.stitch_btn.setEnabled(False)
        self.stitch_btn.setText("Склеиваю…")
        self.info_label.setText("")
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(True)
        self.progress_label.setText("Чтение фрагментов…")

        area_r = self._side_to_radius(self.area_perim, 2.0)
        frag_r = self._side_to_radius(self.frag_perim, 1.0)
        # Зум и центр берём ТЕ ЖЕ, что использовала вкладка 3 при скачивании
        # (раньше здесь было жёстко 15 → склейка строила другую сетку).
        from PySide6.QtCore import QSettings
        st = QSettings()
        zoom = st.value("grid/last_zoom", type=int) or 15
        lat = st.value("grid/last_lat", type=float) or self._lat
        lon = st.value("grid/last_lon", type=float) or self._lon
        self._worker = StitchWorker(
            lat, lon, area_r, frag_r, zoom,
            folder, FRAGMENT_PREFIX,
            self.grid_cb.isChecked(), self._current_color())
        self._worker.progress.connect(self._on_stitch_progress)
        self._worker.done.connect(self._on_stitched)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

    def _on_stitch_progress(self, done, total, label):
        """Прогресс склейки: сколько фрагментов обработано."""
        self.progress.setRange(0, total)
        self.progress.setValue(done)
        pct = int(done * 100 / total) if total else 0
        self.progress_label.setText(
            f"Склеено {done} из {total} фрагментов ({pct}%)  ·  {label}")

    def _on_stitched(self, pil_img, centers, cols, rows):
        """Склейка готова. pil_img — ЧИСТОЕ изображение (без сетки)."""
        self.stitch_btn.setEnabled(True)
        self.stitch_btn.setText("Склеить из фрагментов")
        self._result_img = pil_img          # чистая склейка
        self._centers = centers
        self._cols = cols
        self._rows = rows
        self.show_btn.setEnabled(True)
        w, h = pil_img.size
        self.progress.setValue(self.progress.maximum())

        # Сохраняем сразу: отдельной кнопки «Сохранить» больше нет.
        self._autosave()
        if self._saved_path:
            self.progress_label.setText(
                f"Готово: {w}×{h} px  ·  сохранено в overview.png")
        else:
            self.progress_label.setText(f"Готово: {w}×{h} px")
        self.info_label.setText("")
        self._build_pixmap_cache()          # конвертация PIL→Qt один раз
        self._zoom_fit()                    # вписать по ширине

    def _place_zoom_buttons(self):
        """Ставит кнопки зума в левый верхний угол превью (как у Leaflet).
        Внешний вид кнопки рисуют сами (ZoomButton), здесь только позиция."""
        m = 9           # отступ от края
        x, y = m, m
        self.zoom_in_btn.move(x, y)
        # −2px: рамки соседних кнопок накладываются (толщина рамки 2px).
        self.zoom_out_btn.move(x, y + self.zoom_in_btn.height() - 2)
        self.zoom_in_btn.raise_()
        self.zoom_out_btn.raise_()

    # ── Превью: сетка и зум ──
    def eventFilter(self, obj, event):
        """Колесо мыши над превью — зум. Ресайз — переставить кнопки."""
        from PySide6.QtCore import QEvent
        if obj is self.scroll.viewport():
            if event.type() == QEvent.Resize:
                self._place_zoom_buttons()
                if self._fit_mode:
                    self._zoom_fit()
                elif self._result_img is not None:
                    # Окно выросло → текущий зум может стать меньше нужного
                    # для заполнения. Подтягиваем, чтобы не появились пустоты.
                    lo = self._min_zoom()
                    if self._preview_zoom < lo:
                        self._preview_zoom = lo
                        self._refresh_preview()
            elif (event.type() == QEvent.Wheel
                    and self._result_img is not None):
                delta = event.angleDelta().y()
                if delta:
                    # Копим шаги и перерисовываем с задержкой: при быстрой
                    # прокрутке колесо шлёт события пачками, и перерисовка
                    # на каждое подтормаживает.
                    self._pending_zoom *= (1.15 if delta > 0 else 1 / 1.15)
                    self._zoom_timer.start(40)
                    return True
        return super().eventFilter(obj, event)

    def _apply_pending_zoom(self):
        """Применяет накопленный зум (после паузы в прокрутке)."""
        if self._pending_zoom != 1.0:
            self._zoom_preview(self._pending_zoom)
            self._pending_zoom = 1.0

    def _build_pixmap_cache(self):
        """Готовит QPixmap-кэш превью (чистый и с сеткой).

        Конвертация PIL → QPixmap дорогая, поэтому делаем её ОДИН РАЗ,
        а при зуме только масштабируем готовый pixmap — иначе прокрутка
        колесом лагает на больших картах."""
        self._pix_plain = None
        self._pix_grid = None
        if self._result_img is None:
            return

        def to_pix(pil_img):
            buf = io.BytesIO()
            pil_img.save(buf, format="PNG")
            return QPixmap.fromImage(QImage.fromData(buf.getvalue()))

        self._pix_plain = to_pix(self._result_img)
        if self._centers:
            from core.imaging import draw_fragment_grid
            grid_img = draw_fragment_grid(self._result_img, self._centers,
                                          self._cols, self._rows,
                                          self._current_color())
            self._pix_grid = to_pix(grid_img)

    def _refresh_preview(self):
        """Перерисовывает превью: берём готовый pixmap и только масштабируем."""
        pix = (self._pix_grid if (self.preview_grid_cb.isChecked()
                                  and self._pix_grid is not None)
               else self._pix_plain)
        if pix is None:
            return
        target_w = max(50, int(pix.width() * self._preview_zoom))
        if target_w != pix.width():
            # FastTransformation при зуме — плавнее; качество достаточное.
            mode = (Qt.SmoothTransformation if self._preview_zoom <= 1.0
                    else Qt.FastTransformation)
            pix = pix.scaledToWidth(target_w, mode)
        self.image_label.setPixmap(pix)
        self.image_label.setText("")
        self.image_label.adjustSize()

    def _min_zoom(self):
        """Минимальный зум = уровень заполнения области (режим «cover»).
        Дальше отдалять нельзя — иначе карта станет меньше области
        и по краям появятся пустоты."""
        if self._result_img is None:
            return 0.05
        vp = self.scroll.viewport()
        iw, ih = self._result_img.width, self._result_img.height
        if iw <= 0 or ih <= 0:
            return 0.05
        return max(max(50, vp.width()) / iw, max(50, vp.height()) / ih)

    def _zoom_preview(self, factor):
        """Приблизить/отдалить превью (ручной зум — выходим из режима fit).
        Отдаление ограничено уровнем заполнения области."""
        if self._result_img is None:
            return
        self._fit_mode = False
        lo = self._min_zoom()
        self._preview_zoom = max(lo, min(8.0, self._preview_zoom * factor))
        self._refresh_preview()

    def _zoom_fit(self):
        """Заполняет область просмотра ЦЕЛИКОМ, без полос (режим «cover»):
        лишнее уходит за края и доступно прокруткой."""
        if self._result_img is None:
            return
        self._fit_mode = True
        self._preview_zoom = self._min_zoom()
        self._refresh_preview()

    def _open_results(self):
        """Открывает сохранённый результат в системном просмотрщике.

        Раньше здесь открывалась папка ФРАГМЕНТОВ (_current_dir) — то есть
        исходники, а не результат склейки."""
        if self._saved_path and os.path.exists(self._saved_path):
            from PySide6.QtGui import QDesktopServices
            from PySide6.QtCore import QUrl
            QDesktopServices.openUrl(QUrl.fromLocalFile(self._saved_path))
            return
        # Файла нет (сохранение упало) — открываем папку.
        from ui.tab_helpers import open_folder
        os.makedirs(config.OUTPUT_OVERVIEW, exist_ok=True)
        open_folder(config.OUTPUT_OVERVIEW)

    def _on_failed(self, msg):
        self.stitch_btn.setEnabled(True)
        self.stitch_btn.setText("Склеить из фрагментов")
        self.progress.setValue(0)
        self.progress_label.setText("Ошибка склейки")
        self.info_label.setText("")
        QMessageBox.critical(self, "Ошибка склейки", msg)

    # ── Сохранение ──
    def _autosave(self):
        """Сохраняет результат в overview/overview.png БЕЗ диалога.

        Диалога нет намеренно: путь всегда один, а лишний шаг между «склеить» и
        «посмотреть» не нужен. Файл перезаписывается — это осознанно, склейка
        воспроизводима из тех же фрагментов."""
        if self._result_img is None:
            return
        os.makedirs(config.OUTPUT_OVERVIEW, exist_ok=True)
        path = os.path.join(config.OUTPUT_OVERVIEW, "overview.png")

        # В ФАЙЛ сетка идёт по галочке «Нанести сетку с подписями — в файл»
        # (переключатель «Показать сетку в превью» на файл не влияет).
        img = self._result_img
        if self.grid_cb.isChecked() and self._centers:
            from core.imaging import draw_fragment_grid
            img = draw_fragment_grid(img, self._centers, self._cols,
                                     self._rows, self._current_color())
        try:
            img.save(path)
            self._saved_path = path
        except Exception as e:
            self._saved_path = None
            QMessageBox.critical(self, "Ошибка сохранения", str(e))

    def _on_grid_toggled(self):
        """Галочка сетки или её цвет изменились → пересохраняем файл.

        Без этого сохранённый PNG остался бы с прежней сеткой, хотя настройка
        уже другая — пользователь бы открыл файл и не понял, почему."""
        if self._result_img is None:
            return
        self._autosave()

    def _choose_dir(self):
        d = QFileDialog.getExistingDirectory(self, "Папка с фрагментами",
                                             self._current_dir())
        if d:
            self._set_dir(d)

    # ── Настройки (QSettings) ──
    def save_settings(self, s):
        s.setValue("assemble/area_perim", self.area_perim.text())
        s.setValue("assemble/frag_perim", self.frag_perim.text())
        s.setValue("assemble/dir", self._current_dir())
        s.setValue("assemble/grid", self.grid_cb.isChecked())
        s.setValue("assemble/color", self.color_combo.currentIndex())

    def load_settings(self, s):
        area = s.value("assemble/area_perim")
        if area:
            self.area_perim.setText(str(area))
        frag = s.value("assemble/frag_perim")
        if frag:
            self.frag_perim.setText(str(frag))
        d = s.value("assemble/dir")
        if d:
            self._set_dir(str(d))
        grid = s.value("assemble/grid", type=bool)
        if grid is not None:
            self.grid_cb.setChecked(grid)
        color = s.value("assemble/color", type=int)
        if color is not None and 0 <= color < self.color_combo.count():
            self.color_combo.setCurrentIndex(color)
