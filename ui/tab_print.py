"""Вкладка 4: печать / PDF (масштаб, формат, поля, DPI, превью области печати)."""

import os
import math
import time

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QLineEdit,
    QPushButton, QComboBox, QSpinBox, QCheckBox, QFrame, QFileDialog,
    QProgressBar, QMessageBox,
)
from PySide6.QtCore import Qt, QSize, Signal, QTimer
from PySide6.QtGui import QIcon, QIntValidator

# Пределы ручного ввода.
SCALE_MIN_M = 1        # метров в 1 см бумаги
SCALE_MAX_M = 9999
PAGE_MIN_MM = 50       # от визитки…
PAGE_MAX_MM = 2000     # …до A0 с запасом
MARGIN_MIN_MM = 0
MARGIN_MAX_MM = 100

from core import config
from core.geo import (zoom_for_scale, meters_per_pixel, bbox_from_center,
                      estimate_grid, scale_m_for_zoom)
from ui.map_view import MapView
from ui.widgets import Segmented
from ui.widgets_combo import CenteredComboBox
from ui.style_dialog import make_style_row
from ui.widgets_page import PagePreview
from ui.workers import DownloadWorker


class PrintTab(QWidget):
    """Печать / PDF. Слушает координаты из вкладки 1 и стиль из вкладки 2.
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
        self._worker = None
        self._pending = None  # параметры текущей задачи печати
        self._zoom_guard = False   # защита от петли зум ↔ карта
        # Только стили с валидным API-ключом (см. config.available_providers).
        self._providers = config.available_providers()
        self._provider_keys = list(self._providers.keys())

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
        cg.setHorizontalSpacing(12)
        cg.setVerticalSpacing(12)

        title = QLabel("Печать / PDF")
        title.setObjectName("CardTitle")
        cg.addWidget(title, 0, 0, 1, 2)
        subtitle = QLabel("Настройте параметры печати и сохранения карты.")
        subtitle.setObjectName("Muted")
        cg.addWidget(subtitle, 1, 0, 1, 2)

        # Масштаб печати (сегменты) + поле.
        cg.addWidget(QLabel("Масштаб печати:"), 2, 0)
        scale_row = QHBoxLayout()
        self.seg_scale = Segmented([(t.split()[0], v)
                                    for t, v in config.PRINT_SCALE_PRESETS])
        # Дебаунс перерисовки карты.
        # Поля масштаба и полей шлют textChanged на КАЖДЫЙ символ, а _update_info
        # делает set_view() — прыжок карты на новый зум. Ввод «500» давал три
        # перерисовки подряд (5 → 50 → 500), каждая с залпом запросов тайлов.
        # Первые два залпа уже не нужны, но Leaflet их не отменяет: сервер видит
        # всплеск, троттлит — и тайлы АКТУАЛЬНОГО зума не доезжают. Отсюда белые
        # квадраты именно на этой вкладке.
        # Подписи пересчитываем сразу (это дёшево), карту двигаем по таймеру.
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(400)
        self._preview_timer.timeout.connect(self._update_info)

        self.seg_scale.changed.connect(self._on_scale_seg)
        scale_row.addWidget(self.seg_scale)
        self.scale_edit = QLineEdit("500")
        # Только целые 1–9999: буквы и 5-я цифра не вводятся.
        self.scale_edit.setValidator(
            QIntValidator(SCALE_MIN_M, SCALE_MAX_M, self))
        self.scale_edit.setFixedWidth(56)
        self.scale_edit.setAlignment(Qt.AlignCenter)
        self.scale_edit.textChanged.connect(self._on_text_changed)
        scale_row.addWidget(self.scale_edit)
        scale_row.addWidget(QLabel("м в 1 см"))
        scale_row.addStretch(1)
        cg.addLayout(scale_row, 2, 1)

        # Формат бумаги (сегменты) + размеры.
        cg.addWidget(QLabel("Формат бумаги:"), 3, 0)
        page_row = QHBoxLayout()
        self.seg_page = Segmented([(n, n) for n in config.PAGE_SIZES])
        self.seg_page.changed.connect(self._on_page_seg)
        page_row.addWidget(self.seg_page)
        self.w_edit = QLineEdit("210")
        self.w_edit.setValidator(QIntValidator(PAGE_MIN_MM, PAGE_MAX_MM, self))
        self.w_edit.setFixedWidth(46)
        self.w_edit.setAlignment(Qt.AlignCenter)
        # textChanged не был подключён вовсе — ручной ввод размера бумаги
        # не обновлял ни превью, ни расчёты.
        self.w_edit.textChanged.connect(self._on_text_changed)
        page_row.addWidget(self.w_edit)
        page_row.addWidget(QLabel("×"))
        self.h_edit = QLineEdit("297")
        self.h_edit.setValidator(QIntValidator(PAGE_MIN_MM, PAGE_MAX_MM, self))
        self.h_edit.setFixedWidth(46)
        self.h_edit.setAlignment(Qt.AlignCenter)
        self.h_edit.textChanged.connect(self._on_text_changed)
        page_row.addWidget(self.h_edit)
        page_row.addWidget(QLabel("мм"))
        page_row.addStretch(1)
        cg.addLayout(page_row, 3, 1)

        # Ориентация (сегменты).
        cg.addWidget(QLabel("Ориентация:"), 4, 0)
        self.seg_orient = Segmented([("Книжная", "portrait"),
                                     ("Альбомная", "landscape")])
        self.seg_orient.changed.connect(self._on_orient)
        orient_row = QHBoxLayout()
        orient_row.addWidget(self.seg_orient)
        orient_row.addStretch(1)
        cg.addLayout(orient_row, 4, 1)

        # Поля — в рамке (карточка с заголовком).
        def _cap(text):
            lbl = QLabel(text)
            lbl.setObjectName("Muted")
            return lbl

        margins_card = QFrame()
        margins_card.setObjectName("MarginsCard")
        mc = QVBoxLayout(margins_card)
        mc.setContentsMargins(14, 10, 14, 10)
        mc.setSpacing(4)

        # Две колонки: слева (заголовок + крест), справа (итоговая область).
        cols = QHBoxLayout()
        cols.setSpacing(20)

        # ── Левая колонка ──
        left_col = QVBoxLayout()
        left_col.setSpacing(6)
        mc_title = QLabel("Поля, мм")
        mc_title.setObjectName("CardTitle")
        mc_title.setStyleSheet("font-weight:400;")   # не жирный
        left_col.addWidget(mc_title)

        # ── Правая колонка: итоговая область ──
        area_box = QFrame()
        area_box.setObjectName("AreaBox")
        ab = QGridLayout(area_box)
        ab.setContentsMargins(16, 12, 16, 12)
        ab.setHorizontalSpacing(16)
        ab.setVerticalSpacing(6)
        area_title = QLabel("Итоговая область печати")
        area_title.setStyleSheet("font-weight:600; color:#2f6fed;")
        ab.addWidget(area_title, 0, 0, 1, 2)
        ab.addWidget(_cap("Ширина:"), 1, 0)
        self.area_w_label = QLabel("—")
        ab.addWidget(self.area_w_label, 1, 1)
        ab.addWidget(_cap("Высота:"), 2, 0)
        self.area_h_label = QLabel("—")
        ab.addWidget(self.area_h_label, 2, 1)
        ab.addWidget(_cap("Площадь:"), 3, 0)
        self.area_s_label = QLabel("—")
        ab.addWidget(self.area_s_label, 3, 1)
        margins_grid = QGridLayout()
        margins_grid.setHorizontalSpacing(8)
        margins_grid.setVerticalSpacing(8)

        # Симметричные колонки
        margins_grid.setColumnStretch(0, 0)
        margins_grid.setColumnStretch(1, 0)
        margins_grid.setColumnStretch(2, 0)
        margins_grid.setColumnStretch(3, 0)
        margins_grid.setColumnStretch(4, 0)

        margins_grid.setColumnMinimumWidth(1, 18)
        margins_grid.setColumnMinimumWidth(2, 60)
        margins_grid.setColumnMinimumWidth(3, 18)

        self.margin_edits = {}

        def _margin_edit():
            e = QLineEdit("7")
            e.setValidator(QIntValidator(MARGIN_MIN_MM, MARGIN_MAX_MM, e))
            e.setFixedSize(38, 30)
            e.setAlignment(Qt.AlignCenter)
            e.textChanged.connect(self._on_text_changed)
            return e

        def _arrow(ch):
            lbl = QLabel(ch)
            lbl.setAlignment(Qt.AlignCenter)
            return lbl

        def _boxed(edit, caption, cap_left=False):
            """Число + подпись сбоку. Ширина ФИКСИРОВАНА и одинакова слева
            и справа — иначе разная длина слов («Левое» 39px / «Правое» 46px)
            даёт несимметричные зазоры до стрелок."""
            w = QWidget()
            w.setFixedWidth(92)
            lay = QHBoxLayout(w)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(6)

            if cap_left:
                lay.addStretch(1)      # прижать к правому краю (к стрелке)
                lay.addWidget(caption)
                lay.addWidget(edit)
            else:
                lay.addWidget(edit)
                lay.addWidget(caption)
                lay.addStretch(1)      # прижать к левому краю (к стрелке)

            return w

        # ---------- Верх ----------
        self.margin_edits["top"] = _margin_edit()
        margins_grid.addWidget(self.margin_edits["top"], 0, 2, Qt.AlignCenter)
        margins_grid.addWidget(_cap("Верхнее"), 0, 3, 1, 3, Qt.AlignLeft)

        margins_grid.addWidget(_arrow("↑"), 1, 2, Qt.AlignCenter)

        # ---------- Лево ----------
        self.margin_edits["left"] = _margin_edit()
        margins_grid.addWidget(
            _boxed(self.margin_edits["left"], _cap("Левое"), cap_left=True),
            2, 0,
            Qt.AlignRight | Qt.AlignVCenter,
        )

        margins_grid.addWidget(_arrow("←"), 2, 1, Qt.AlignCenter)

        # Центр — превью листа с полями.
        self.page_preview = PagePreview()
        margins_grid.addWidget(self.page_preview, 2, 2, Qt.AlignCenter)

        margins_grid.addWidget(_arrow("→"), 2, 3, Qt.AlignCenter)

        # ---------- Право ----------
        self.margin_edits["right"] = _margin_edit()
        margins_grid.addWidget(
            _boxed(self.margin_edits["right"], _cap("Правое")),
            2, 4,
            Qt.AlignLeft | Qt.AlignVCenter,
        )

        # ---------- Низ ----------
        margins_grid.addWidget(_arrow("↓"), 3, 2, Qt.AlignCenter)

        self.margin_edits["bottom"] = _margin_edit()
        margins_grid.addWidget(self.margin_edits["bottom"], 4, 2, Qt.AlignCenter)
        margins_grid.addWidget(_cap("Нижнее"), 4, 3, 1, 3, Qt.AlignLeft)

        # Крест — в левую колонку, под заголовок (со сдвигом вправо).
        cross_wrap = QHBoxLayout()
        cross_wrap.setAlignment(Qt.AlignLeft)
        cross_wrap.addSpacing(55)   # отступ слева
        cross_wrap.addLayout(margins_grid)
        cross_wrap.addStretch(1)
        left_col.addLayout(cross_wrap)
        left_col.addStretch(1)

        cols.addLayout(left_col, 1)
        cols.addWidget(area_box, 0, Qt.AlignTop)
        mc.addLayout(cols)

        # Кнопка сброса — в правом нижнем углу карточки.
        reset_row = QHBoxLayout()
        reset_row.addStretch(1)
        reset_btn = QPushButton("  Сбросить поля")
        # Иконка отдельно от текста — можно задать размер независимо (24px,
        # вдвое крупнее обычного текстового символа ⟲).
        _icons = os.path.join(os.path.dirname(__file__), "icons")
        reset_btn.setIcon(QIcon(os.path.join(_icons, "rotate-ccw.svg")))
        reset_btn.setIconSize(QSize(16, 16))
        reset_btn.clicked.connect(self._reset_margins)
        reset_row.addWidget(reset_btn)
        mc.addLayout(reset_row)

        # Карточка занимает всю ширину строки (все колонки сетки параметров).
        cg.addWidget(margins_card, 5, 0, 1, 4)

        # DPI фиксирован (стандарт печати) — поле убрано, значение
        # показывается в строке результата.
        self._dpi = config.DEFAULT_DPI

        # Zoom.
        cg.addWidget(QLabel("Зум:"), 7, 0)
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
        self.zoom_spin.setEnabled(True)
        self.zoom_spin.valueChanged.connect(self._on_zoom_spin)
        zoom_row.addWidget(self.zoom_spin)

        # Кнопки вверх/вниз с иконками.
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

        zoom_row.addSpacing(8)
        self.auto_zoom = QCheckBox("Авто")
        self.auto_zoom.setChecked(False)
        self.auto_zoom.stateChanged.connect(self._on_auto_zoom)
        zoom_row.addWidget(self.auto_zoom)
        zoom_row.addStretch(1)
        cg.addLayout(zoom_row, 7, 1)

        left.addWidget(card)

        # Стиль карты — отдельная карточка над «Результатом».
        style_card = QFrame()
        style_card.setObjectName("Card")
        sg = QVBoxLayout(style_card)
        sg.setContentsMargins(14, 12, 14, 12)
        st = QLabel("Стиль карты")
        st.setObjectName("CardTitle")
        sg.addWidget(st)
        self.style_combo = CenteredComboBox()
        for v in self._providers.values():
            self.style_combo.addItem(v[0])
        self.style_combo.currentIndexChanged.connect(self._on_style_changed)
        sg.addLayout(make_style_row(
            self.style_combo, self._provider_keys,
            self.add_style_requested.emit, self.edit_style_requested.emit,
            self.remove_style_requested.emit))
        left.addWidget(style_card)

        # Карточка результата.
        info_card = QFrame()
        info_card.setObjectName("Card")
        ig = QVBoxLayout(info_card)
        ig.setContentsMargins(14, 12, 14, 12)
        info_title = QLabel("Результат")
        info_title.setObjectName("CardTitle")
        ig.addWidget(info_title)

        # Папка сохранения (только просмотр + смена через «Обзор»).
        dir_row = QHBoxLayout()
        dir_row.addWidget(QLabel("Папка:"))
        self.dir_edit = QLineEdit()
        self.dir_edit.setReadOnly(True)
        self._dir_full = config.OUTPUT_PRINT
        dir_row.addWidget(self.dir_edit, 1)
        dir_browse = QPushButton("Обзор")
        dir_browse.clicked.connect(self._choose_dir)
        dir_row.addWidget(dir_browse)
        ig.addLayout(dir_row)

        # Формат файла.
        fmt_row = QHBoxLayout()
        fmt_row.addWidget(QLabel("Формат файла:"))
        self.seg_fmt = Segmented([("PDF", "pdf"), ("PNG", "png")])
        fmt_row.addWidget(self.seg_fmt)
        fmt_row.addStretch(1)
        ig.addLayout(fmt_row)
        left.addWidget(info_card)

        # Инфо о масштабе/покрытии + кнопки Кэш/Прокси — в одной строке.
        info_row = QHBoxLayout()
        self.info_label = QLabel("")
        self.info_label.setObjectName("ZoomHint")   # синий, как на вкладках 2–3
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

        left.addStretch(1)

        # Кнопки.
        bottom_box = QWidget()
        bcol = QVBoxLayout(bottom_box)
        bcol.setContentsMargins(0, 0, 0, 0)
        bcol.setSpacing(5)
        actions = QWidget()
        btn_row = QHBoxLayout(actions)
        btn_row.setContentsMargins(0, 0, 0, 0)
        self.save_btn = QPushButton("Сохранить")
        self.save_btn.setObjectName("Accent")
        btn_row.addWidget(self.save_btn)
        self.cancel_btn = QPushButton("Отменить")
        self.cancel_btn.setEnabled(False)
        btn_row.addWidget(self.cancel_btn)
        btn_row.addStretch(1)
        show_res = QPushButton("Показать результат")
        show_res.clicked.connect(self._open_results)
        btn_row.addWidget(show_res)
        bcol.addWidget(actions)
        self.progress = QProgressBar()
        self.progress.setValue(0)
        self.progress.setTextVisible(True)
        self.progress.setFormat("%p%")
        bcol.addWidget(self.progress)
        # Статус скачивания — ПОД прогресс-баром (как на вкладке 2).
        self.status_label = QLabel("")
        self.status_label.setObjectName("ZoomHint")
        bcol.addWidget(self.status_label)
        left.addWidget(bottom_box)

        # Левая колонка фиксированной ширины — как на вкладках 2 и 3.
        left_host = QWidget()
        left_host.setLayout(left)
        left_host.setFixedWidth(660)
        root.addWidget(left_host, 0)

        # ═══ Правая колонка: стиль + превью + совет ═══
        right = QVBoxLayout()
        right.setSpacing(4)

        # Превью.
        preview_label = QLabel("Область печати")
        preview_label.setObjectName("CardTitle")
        right.addWidget(preview_label)
        self.map = MapView()
        self.map.ready.connect(self._on_map_ready)
        self.map.clicked.connect(self._on_map_click)
        self.map.zoom_changed.connect(self._on_map_zoom)
        right.addWidget(self.map, 1)
        self.preview_caption = QLabel("")
        self.preview_caption.setAlignment(Qt.AlignCenter)
        self.preview_caption.setStyleSheet("font-weight:600;")
        right.addWidget(self.preview_caption)
        # Подсказка в круглой рамке.
        hint_box = QFrame()
        hint_box.setObjectName("HintPill")
        hb = QHBoxLayout(hint_box)
        hb.setContentsMargins(14, 8, 14, 8)
        click_hint = QLabel("💡 Кликните по карте, чтобы сместить область печати.")
        click_hint.setStyleSheet("color:#2f6fed; font-weight:600;")
        click_hint.setAlignment(Qt.AlignCenter)
        hb.addWidget(click_hint)
        right.addWidget(hint_box)

        root.addLayout(right, 1)

        self._set_dir(self._dir_full)   # показать путь сокращённо

        # Значения по умолчанию.
        self.seg_scale.set_value(500, silent=True)
        self.seg_page.set_value("A4", silent=True)
        self.seg_orient.set_value("portrait", silent=True)
        self.seg_fmt.set_value("pdf", silent=True)
        self._update_info()

        self.save_btn.clicked.connect(self._start_download)
        self.cancel_btn.clicked.connect(self._cancel_download)

    # ── Приём координат ──
    def set_place(self, lat, lon):
        self._lat = lat
        self._lon = lon
        self._update_preview()

    # ── Приём стиля из вкладки 2 ──
    def set_style_index(self, idx):
        if 0 <= idx < self.style_combo.count():
            self.style_combo.blockSignals(True)
            self.style_combo.setCurrentIndex(idx)
            self.style_combo.blockSignals(False)
            if self.map._is_ready:
                self.map.set_style(self._provider_keys[idx])

    def _on_map_ready(self):
        """Карта загрузилась → применяем текущий зум из поля.
        Иначе карта осталась бы на своём дефолтном зуме из map.html,
        а поле показывало бы другое значение."""
        self._update_info(fit=True)

    # ── Сегменты ──
    def _on_scale_seg(self, val):
        self.scale_edit.setText(str(val))
        self._update_info()

    def _on_page_seg(self, name):
        w, h = config.PAGE_SIZES[name]
        if self.seg_orient.value() == "landscape":
            w, h = h, w
        self.w_edit.setText(str(w))
        self.h_edit.setText(str(h))
        self._update_info()

    def _on_orient(self, val):
        try:
            w = int(self.w_edit.text())
            h = int(self.h_edit.text())
        except ValueError:
            return
        # Переставляем, если нужно.
        if val == "landscape" and w < h:
            self.w_edit.setText(str(h))
            self.h_edit.setText(str(w))
        elif val == "portrait" and w > h:
            self.w_edit.setText(str(h))
            self.h_edit.setText(str(w))
        self._update_info()

    def _on_zoom_spin(self, value):
        """Поле зума изменилось вручную → пересчитываем МАСШТАБ ПЕЧАТИ
        (зум ведущий) и применяем зум к карте."""
        if self._zoom_guard:
            return
        # Зум → масштаб: сколько метров ложится в 1 см бумаги.
        dpi = self._dpi
        scale_m = scale_m_for_zoom(value, self._lat, dpi)
        self._zoom_guard = True
        self.scale_edit.setText(f"{scale_m:.0f}")
        # Подсвечиваем пресет ТОЛЬКО при точном совпадении — вычисленный
        # масштаб обычно «некруглый» (напр. 1400 м/см), пресета для него нет.
        preset_vals = [v for _t, v in config.PRINT_SCALE_PRESETS]
        rounded = int(round(scale_m))
        if rounded in preset_vals:
            self.seg_scale.set_value(rounded, silent=True)
        self._zoom_guard = False
        self._update_info(fit=True)

    def _on_map_zoom(self, z):
        """Зум карты изменился (колесо/кнопки) → обновляем поле.
        В авто-режиме это значит, что пользователь взял управление —
        снимаем галочку «Авто», чтобы его зум не перетёрся."""
        if self._zoom_guard:
            return
        self._zoom_guard = True
        if self.auto_zoom.isChecked():
            self.auto_zoom.setChecked(False)   # пользователь крутит сам
            self.zoom_spin.setEnabled(True)
        self.zoom_spin.setValue(z)
        self._zoom_guard = False
        self._update_info(fit=False)   # карта уже на нужном зуме

    def _on_auto_zoom(self):
        """Галочка «Авто»: зум вычисляется из масштаба печати, поле блокируется.
        Применение зума к карте — внутри _update_info (там же, где пересчёт)."""
        self.zoom_spin.setEnabled(not self.auto_zoom.isChecked())
        self._update_info()

    def _reset_margins(self):
        """Сбрасывает все поля к значению по умолчанию (7 мм)."""
        for e in self.margin_edits.values():
            e.setText("7")
        self._update_info()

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
        if 0 <= idx < len(self._provider_keys) and self.map._is_ready:
            self.map.set_style(self._provider_keys[idx])

    # ── Параметры и расчёт ──
    def _params(self):
        try:
            scale_m = float(self.scale_edit.text())
            w_mm = float(self.w_edit.text())
            h_mm = float(self.h_edit.text())
        except ValueError:
            return None
        dpi = self._dpi          # фиксирован (300)
        # Зум под масштаб.
        if self.auto_zoom.isChecked():
            # zoom_for_scale ждёт ЗНАМЕНАТЕЛЬ масштаба (1:N), а scale_m —
            # это «метров в 1 см». 1 см = 0.01 м → N = scale_m * 100.
            zoom = zoom_for_scale(scale_m * 100, self._lat, dpi)
            zoom = max(1, min(19, zoom))
            self.zoom_spin.blockSignals(True)
            self.zoom_spin.setValue(zoom)
            self.zoom_spin.blockSignals(False)
        else:
            zoom = self.zoom_spin.value()

        # Поля (мм). Карта печатается ВНУТРИ них, поля остаются белыми.
        m = {}
        for key, edit in self.margin_edits.items():
            try:
                m[key] = max(0.0, float(edit.text().replace(",", ".")))
            except ValueError:
                m[key] = 0.0
        # Область печати = лист минус поля.
        area_w_mm = max(1.0, w_mm - m.get("left", 0) - m.get("right", 0))
        area_h_mm = max(1.0, h_mm - m.get("top", 0) - m.get("bottom", 0))

        # Размеры в пикселях: ЛИСТ (полный холст) и КАРТА (внутри полей).
        px_w = int(w_mm / 25.4 * dpi)              # весь лист
        px_h = int(h_mm / 25.4 * dpi)
        map_px_w = int(area_w_mm / 25.4 * dpi)     # только область печати
        map_px_h = int(area_h_mm / 25.4 * dpi)
        # Отступы полей в пикселях (куда вставить карту на листе).
        off_x = int(m.get("left", 0) / 25.4 * dpi)
        off_y = int(m.get("top", 0) / 25.4 * dpi)

        # Покрытие в км — по ОБЛАСТИ ПЕЧАТИ (карта занимает только её).
        cover_w_km = area_w_mm / 10 * scale_m / 1000
        cover_h_km = area_h_mm / 10 * scale_m / 1000
        return {
            "scale_m": scale_m, "dpi": dpi, "zoom": zoom,
            "w_mm": w_mm, "h_mm": h_mm, "px_w": px_w, "px_h": px_h,
            "area_w_mm": area_w_mm, "area_h_mm": area_h_mm,
            "map_px_w": map_px_w, "map_px_h": map_px_h,
            "off_x": off_x, "off_y": off_y,
            "cover_w_km": cover_w_km, "cover_h_km": cover_h_km,
        }

    def _update_info(self, fit=True):
        """fit=False — не подгонять вид карты (при ручной правке зума)."""
        p = self._params()
        if p is None:
            self.info_label.setText("Проверьте параметры")
            return
        mpp = meters_per_pixel(p["zoom"], self._lat)
        mp = p["px_w"] * p["px_h"] / 1_000_000
        size_mb = (p["px_w"] * p["px_h"] * 3) / (1024 * 1024)
        map_scale = int(p["scale_m"] * 100)
        self.info_label.setText(
            f"1:{map_scale:,}".replace(",", " ") +
            f"  ·  {p['dpi']} DPI"
            f"  ·  {mpp:.2f} м/пикс  ·  {p['px_w']}×{p['px_h']} px\n"
            f"Покрытие: {p['cover_w_km']:.1f} × {p['cover_h_km']:.1f} км  ·  "
            f"{mp:.1f} МП  ·  ~{size_mb:.0f} МБ")
        # Подпись превью.
        orient = "Альбомная" if p["w_mm"] > p["h_mm"] else "Книжная"
        page_name = self._page_name(p["w_mm"], p["h_mm"])
        self.preview_caption.setText(
            f"{page_name} · {orient} · {int(p['scale_m'])} м в 1 см")
        # Итоговая область печати — считается в _params (лист минус поля).
        area_w = p["area_w_mm"]
        area_h = p["area_h_mm"]
        self.area_w_label.setText(f"{area_w:.0f} мм")
        self.area_h_label.setText(f"{area_h:.0f} мм")
        self.area_s_label.setText(
            f"{area_w * area_h:,.0f} мм²".replace(",", " "))
        # Превью листа в центре креста: пропорции формата + области полей.
        m = {}
        for key, edit in self.margin_edits.items():
            try:
                m[key] = float(edit.text().replace(",", "."))
            except ValueError:
                m[key] = 0.0
        self.page_preview.set_page(p["w_mm"], p["h_mm"], m)
        # Карта ВСЕГДА показывает зум из поля (в авто-режиме он вычислен
        # из масштаба и записан в спинбокс с заглушёнными сигналами, поэтому
        # применяем к карте явно). fit=False — при клике/ручной правке зума,
        # когда карта уже на нужном месте и двигать её не надо.
        self._update_preview()
        if fit and self.map._is_ready:
            from PySide6.QtCore import QTimer
            self._zoom_guard = True
            self.map.set_view(self._lat, self._lon, p["zoom"])
            QTimer.singleShot(300, self._release_zoom_guard)

    def _page_name(self, w, h):
        for name, (pw, ph) in config.PAGE_SIZES.items():
            if {w, h} == {pw, ph}:
                return name
        return f"{int(w)}×{int(h)}мм"

    def _on_text_changed(self):
        """Текстовое поле изменено → перезапуск дебаунса.
        Карта сдвинется, когда пользователь закончит ввод, а не на каждый
        набранный символ."""
        self._preview_timer.start()   # start() на активном таймере = рестарт

    # ── Превью ──
    def _update_preview(self, fit=True):
        """Обновляет метку и рамку области печати.
        Зум карты ВСЕГДА соответствует полю «Зум» (в авто-режиме — вычисленному
        из масштаба). fit_bounds не используем: он подгонял вид под область
        покрытия и расходился со значением в поле."""
        if not self.map._is_ready:
            return
        p = self._params()
        if p is None:
            return
        cos_lat = max(0.01, math.cos(math.radians(self._lat)))
        dlat = p["cover_h_km"] / 2 / 111.0
        dlon = p["cover_w_km"] / 2 / (111.0 * cos_lat)
        n, s = self._lat + dlat, self._lat - dlat
        w, e = self._lon - dlon, self._lon + dlon
        self.map.set_marker(self._lat, self._lon)
        self.map.set_rect(n, s, w, e)

    def _release_zoom_guard(self):
        self._zoom_guard = False

    def _on_map_click(self, lat, lon):
        self._lat = lat
        self._lon = lon
        # Вид не дёргаем — только метка и рамка.
        self._update_preview(fit=False)
        # Рассылаем наверх (main_window свяжет с остальными вкладками).
        self.place_changed.emit(lat, lon)

    # ── Файлы / кэш ──
    def _open_results(self):
        from ui.tab_helpers import open_folder
        open_folder(self._current_dir())

    def _set_dir(self, path):
        """Показывает путь от папки results (всё до неё — многоточием).
        Полный путь — в тултипе."""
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
        """Полный путь папки сохранения."""
        return getattr(self, "_dir_full", "") or config.OUTPUT_PRINT

    def _choose_dir(self):
        d = QFileDialog.getExistingDirectory(self, "Папка для сохранения",
                                             self._current_dir())
        if d:
            self._set_dir(d)

    def _manage_cache(self):
        from ui.tab_helpers import manage_cache
        manage_cache(self)

    def _manage_proxy(self):
        from ui.proxy_dialog import ProxyDialog
        ProxyDialog(self).exec()

    # ── Скачивание и сборка под печать ──
    def _current_provider(self):
        idx = self.style_combo.currentIndex()
        key = self._provider_keys[max(0, idx)]
        _name, url, retina = self._providers[key]
        return url, retina

    def _start_download(self):
        if self._worker is not None:
            return
        p = self._params()
        if p is None:
            QMessageBox.warning(self, "Печать", "Проверьте параметры.")
            return

        fmt = self.seg_fmt.value() or "pdf"
        folder = self._current_dir()
        os.makedirs(folder, exist_ok=True)
        out_path = os.path.join(folder, f"map_print.{fmt}")

        # Область печати в градусах вокруг центра.
        cos_lat = max(0.01, math.cos(math.radians(self._lat)))
        dlat = p["cover_h_km"] / 2 / 111.0
        dlon = p["cover_w_km"] / 2 / (111.0 * cos_lat)
        bbox = {
            "lat_north": self._lat + dlat, "lat_south": self._lat - dlat,
            "lon_west":  self._lon - dlon, "lon_east":  self._lon + dlon,
        }
        zoom = p["zoom"]
        x_min, x_max, y_min, y_max, cols, rows = estimate_grid(bbox, zoom)
        url, retina = self._current_provider()

        total = cols * rows
        if total > 400:
            from ui.tab_helpers import ask_yes_no
            if not ask_yes_no(self, "Много тайлов",
                              f"Будет скачано {total} тайлов. Продолжить?"):
                return

        # Временный «сырой» PNG из тайлов, потом кадрируем под px_w×px_h.
        raw_path = os.path.join(folder, "_print_raw.png")
        self._pending = {
            "raw": raw_path, "out": out_path, "fmt": fmt,
            "px_w": p["px_w"], "px_h": p["px_h"], "dpi": p["dpi"],
            # Область печати (карта) и отступы полей на листе.
            "map_px_w": p["map_px_w"], "map_px_h": p["map_px_h"],
            "off_x": p["off_x"], "off_y": p["off_y"],
        }

        job = {
            "x_min": x_min, "x_max": x_max, "y_min": y_min, "y_max": y_max,
            "zoom": zoom, "retina": retina, "url": url, "path": raw_path,
        }
        self._worker = DownloadWorker([job])
        self._worker.progress.connect(self._on_progress)
        self._worker.finished.connect(self._on_finished)
        self._worker.cancelled.connect(self._on_cancelled)
        self._worker.failed.connect(self._on_failed)
        self._worker.blocked.connect(self._on_blocked)
        self._worker.tile_error.connect(lambda m: None)

        self._set_downloading(True)
        self.progress.setRange(0, total)
        self.progress.setValue(0)
        self.status_label.setText("Скачивание тайлов…")
        self._dl_start_ts = time.monotonic()   # для оценки оставшегося времени
        self._worker.start()

    def _cancel_download(self):
        if self._worker is not None:
            self._worker.cancel()
            self.status_label.setText("Отмена…")
            self.cancel_btn.setEnabled(False)

    def _on_progress(self, done, total, status):
        self.progress.setRange(0, total)
        self.progress.setValue(done)
        pct = int(done * 100 / total) if total else 0
        text = f"Скачано {done} из {total} тайлов ({pct}%)"
        # Оценка оставшегося времени по фактической скорости.
        elapsed = time.monotonic() - getattr(self, "_dl_start_ts",
                                             time.monotonic())
        if done > 0 and elapsed > 1.0 and done < total:
            rate = done / elapsed                 # тайлов в секунду
            if rate > 0:
                remaining = (total - done) / rate
                text += f"  ·  осталось ~{self._fmt_eta(remaining)}"
        self.status_label.setText(text)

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
        # Тайлы скачаны в raw → собираем финал.
        self.status_label.setText("Сборка файла…")
        try:
            self._assemble()
            ok_path = self._pending["out"]
            self._set_downloading(False)
            self.progress.setValue(self.progress.maximum())
            self.status_label.setText("Готово")
            QMessageBox.information(self, "Готово", f"Сохранено:\n{ok_path}")
        except Exception as e:
            self._set_downloading(False)
            self.status_label.setText("Ошибка сборки")
            QMessageBox.critical(self, "Ошибка сборки", str(e))
        finally:
            self._cleanup_raw()
            self._cleanup_worker()

    def _assemble(self):
        from PIL import Image
        pend = self._pending
        img = Image.open(pend["raw"]).convert("RGB")
        # Защита от «чёрного квадрата»: если ни один тайл не скачался,
        # склейка вернёт пустой (чёрный) холст. Сохранять такое бессмысленно.
        if not img.getbbox():
            raise RuntimeError(
                "Не удалось скачать ни одного тайла — изображение пустое.\n\n"
                "Обычно это значит, что сервер карт отклонил запросы "
                "(слишком большой зум / много тайлов / блокировка).\n"
                "Попробуйте уменьшить зум или масштаб печати.")

        # Кадрируем скачанное под пропорции ОБЛАСТИ ПЕЧАТИ (лист минус поля).
        target_w, target_h = pend["map_px_w"], pend["map_px_h"]
        src_w, src_h = img.size
        target_ratio = target_w / target_h
        src_ratio = src_w / src_h
        if src_ratio > target_ratio:
            new_w = int(src_h * target_ratio)
            left = (src_w - new_w) // 2
            img = img.crop((left, 0, left + new_w, src_h))
        else:
            new_h = int(src_w / target_ratio)
            top = (src_h - new_h) // 2
            img = img.crop((0, top, src_w, top + new_h))
        img = img.resize((target_w, target_h), Image.LANCZOS)

        # Вставляем карту на БЕЛЫЙ ЛИСТ с отступами полей.
        page = Image.new("RGB", (pend["px_w"], pend["px_h"]), "white")
        page.paste(img, (pend["off_x"], pend["off_y"]))

        if pend["fmt"] == "pdf":
            page.save(pend["out"], "PDF", resolution=float(pend["dpi"]))
        else:
            page.save(pend["out"], "PNG", dpi=(pend["dpi"], pend["dpi"]))

    def _on_cancelled(self):
        self._set_downloading(False)
        self.progress.setValue(0)
        self.status_label.setText("Отменено")
        self._cleanup_raw()
        self._cleanup_worker()

    def _on_failed(self, msg):
        self._set_downloading(False)
        self.status_label.setText("Ошибка")
        self._cleanup_raw()
        self._cleanup_worker()
        QMessageBox.critical(self, "Ошибка скачивания", msg)

    def _on_blocked(self, code):
        self._set_downloading(False)
        self.status_label.setText(f"Доступ заблокирован (HTTP {code})")
        self._cleanup_raw()
        self._cleanup_worker()
        QMessageBox.warning(
            self, "Доступ заблокирован",
            f"Сервер карт заблокировал доступ (HTTP {code}).\n\n"
            f"Скачивание остановлено. Попробуйте включить или выключить VPN "
            f"(либо сменить IP-адрес) и повторите попытку.\n\n"
            f"Если блокировка повторяется — сделайте паузу на несколько минут "
            f"или выберите другой стиль карты.")

    def _set_downloading(self, active):
        self.save_btn.setEnabled(not active)
        self.cancel_btn.setEnabled(active)
        self.cache_btn.setEnabled(not active)

    def _cleanup_raw(self):
        if self._pending:
            raw = self._pending.get("raw")
            if raw and os.path.exists(raw):
                try:
                    os.remove(raw)
                except OSError:
                    pass

    def _cleanup_worker(self):
        if self._worker is not None:
            self._worker.wait()
            self._worker = None
        self._pending = None
    # ── Настройки (QSettings) ──
    def save_settings(self, s):
        s.setValue("print/scale", self.scale_edit.text())
        s.setValue("print/page_w", self.w_edit.text())
        s.setValue("print/page_h", self.h_edit.text())
        s.setValue("print/orient", self.seg_orient.value())
        s.setValue("print/auto_zoom", self.auto_zoom.isChecked())
        s.setValue("print/zoom", self.zoom_spin.value())
        s.setValue("print/fmt", self.seg_fmt.value())
        s.setValue("print/style", self.style_combo.currentIndex())
        s.setValue("print/dir", self._current_dir())
        for key, edit in self.margin_edits.items():
            s.setValue(f"print/margin_{key}", edit.text())

    def load_settings(self, s):
        d = s.value("print/dir")
        if d:
            self._set_dir(str(d))
        scale = s.value("print/scale")
        if scale:
            self.scale_edit.setText(str(scale))
            try:
                self.seg_scale.set_value(int(float(scale)), silent=True)
            except (ValueError, TypeError):
                pass
        w = s.value("print/page_w")
        h = s.value("print/page_h")
        if w:
            self.w_edit.setText(str(w))
        if h:
            self.h_edit.setText(str(h))
        orient = s.value("print/orient")
        if orient:
            self.seg_orient.set_value(orient, silent=True)
        auto = s.value("print/auto_zoom", type=bool)
        if auto is not None:
            self.auto_zoom.setChecked(auto)
            self.zoom_spin.setEnabled(not auto)
        zoom = s.value("print/zoom", type=int)
        if zoom:
            self.zoom_spin.setValue(zoom)
        fmt = s.value("print/fmt")
        if fmt:
            self.seg_fmt.set_value(fmt, silent=True)
        style = s.value("print/style", type=int)
        if style is not None and 0 <= style < self.style_combo.count():
            self.style_combo.setCurrentIndex(style)
        for key, edit in self.margin_edits.items():
            m = s.value(f"print/margin_{key}")
            if m:
                edit.setText(str(m))
        self._update_info()