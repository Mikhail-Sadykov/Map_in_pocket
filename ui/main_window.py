"""Главное окно приложения: QTabWidget с пятью вкладками."""

import os
from PySide6.QtWidgets import (
    QMainWindow, QTabWidget, QTabBar, QWidget, QVBoxLayout, QLabel,
)

from PySide6.QtCore import Qt, QSettings, QSize,QEvent, QTimer
from PySide6.QtGui import QIcon

from core import config
from core.config import ensure_dirs
from ui.tab_place import PlaceTab
from ui.tab_fullmap import FullmapTab
from ui.tab_grid import GridTab
from ui.tab_print import PrintTab
from ui.tab_assemble import AssembleTab
from ui.tab_feedback import FeedbackTab
from ui.tab_donate import DonateTab


# Размер окна по умолчанию.
DEFAULT_W = 1600
DEFAULT_H = 1000

# Версия схемы геометрии. Инкрементируется при смене DEFAULT_W/DEFAULT_H.
#
# Зачем: restoreGeometry() восстанавливает размер, сохранённый при прошлом
# закрытии, и затирает resize(). Из-за этого смена дефолта не действовала бы
# ни на одного существующего пользователя — у всех окно осталось бы прежним.
# При несовпадении версии сохранённую геометрию игнорируем и берём новый дефолт.
GEOMETRY_VERSION = 2

DONATE_LOCKED = True

class StretchTabBar(QTabBar):
    """Вкладки занимают всю ширину, но не уже своего содержимого."""



    def _natural(self, index):
        return QTabBar.tabSizeHint(self, index)

    def _available(self):
        """Ширина, доступная таб-бару. self.width() отдаёт устаревшее
        значение до ресайза — берём у родителя (QTabWidget)."""
        p = self.parentWidget()
        return p.width() if p else self.width()

    def tabSizeHint(self, index):
        base = self._natural(index)
        n = self.count()
        total = self._available()
        if n == 0 or total <= 0:
            return base

        margin = 4  # margin-right вкладки из QSS
        avail = total - margin * n
        widths = [self._natural(i).width() for i in range(n)]
        natural = sum(widths)

        if natural >= avail:
            return base  # не влезаем — натуральная ширина, текст цел

        # Растягиваем: лишнее делим поровну, остаток — последней вкладке.
        extra = avail - natural
        add = extra // n
        if index == n - 1:
            add = extra - add * (n - 1)
        return QSize(base.width() + add, base.height())

    def minimumTabSizeHint(self, index):
        return self._natural(index)

    def refresh_layout(self):
        """Форсированный пересчёт ширины вкладок.
        updateGeometry() помечает геометрию грязной, но Qt пересчитывает
        лениво — по факту только при переключении вкладки. Дёргаем явно."""
        self.updateGeometry()
        # Пересобираем layout родителя (QTabWidget) — это заставляет Qt
        # заново запросить tabSizeHint для всех вкладок.
        p = self.parentWidget()
        if p is not None and p.layout() is not None:
            p.layout().invalidate()
            p.layout().activate()
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.updateGeometry()

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(config.APP_TITLE)
        # Иконка приложения (окно + панель задач).
        icon_path = os.path.join(os.path.dirname(__file__), "icons", "mip.ico")
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))
        # 1600×1000: под область предпросмотра карты. На мониторах 1920×1080
        # окно займёт почти весь экран — это осознанно, карту надо видеть.
        self.resize(DEFAULT_W, DEFAULT_H)

        ensure_dirs()

        central = QWidget()
        central.setObjectName("Root")
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(12, 12, 12, 12)

        self.tabs = QTabWidget()
        self.tabs.setTabBar(StretchTabBar())
        self.tabs.setUsesScrollButtons(False)
        self.tabs.setElideMode(Qt.ElideRight)  # длинные названия — с многоточием
        self.tabs.setIconSize(QSize(18, 18))
        layout.addWidget(self.tabs)

        icons_dir = os.path.join(os.path.dirname(__file__), "icons")

        def tab_icon(name):
            return QIcon(os.path.join(icons_dir, name))

        # Вкладка 1 — реальная.
        self.place_tab = PlaceTab()
        self.tabs.addTab(self.place_tab, tab_icon("map-pin.svg"),
                         "Выбор места")
        # Вкладка 2 — реальная.
        self.fullmap_tab = FullmapTab()
        self.tabs.addTab(self.fullmap_tab, tab_icon("map.svg"),
                         "Полная карта")
        # Вкладка 3 — реальная.
        self.grid_tab = GridTab()
        self.tabs.addTab(self.grid_tab, tab_icon("grid-3x3.svg"),
                         "Сетка фрагментов")
        # Вкладка 4 — реальная.
        self.print_tab = PrintTab()
        self.tabs.addTab(self.print_tab, tab_icon("printer.svg"),
                         "Печать / PDF")
        # Вкладка 5 — реальная.
        self.assemble_tab = AssembleTab()
        self.tabs.addTab(self.assemble_tab, tab_icon("puzzle.svg"),
                         "Просмотр и сборка")

        # Вкладка «Обратная связь» (перед «Поддержать»).
        self.feedback_tab = FeedbackTab()
        self.tabs.addTab(self.feedback_tab, tab_icon("mail.svg"),
                         "Обратная связь")
        # Вкладка «Поддержать проект».
        self.donate_tab = DonateTab()
        self.donate_idx = self.tabs.addTab(
            self.donate_tab,
            tab_icon("lock.svg" if DONATE_LOCKED else "heart.svg"),
            "Поддержать")
        # Вкладка закрыта: замок на иконке, войти нельзя.
        if DONATE_LOCKED:
            self.tabs.setTabEnabled(self.donate_idx, False)

        # ── Синхронизация координат между вкладками ──
        # Место может задаваться на вкладке 1 (поиск/ввод/клик) ИЛИ на вкладке 2
        # (перетаскивание метки). Роутер рассылает координаты всем вкладкам,
        # кроме источника; флаг-гвард рвёт возможную петлю сигналов.
        self._place_sync_guard = False
        self.place_tab.place_changed.connect(
            lambda la, lo: self._route_place(la, lo, self.place_tab))
        self.fullmap_tab.place_changed.connect(
            lambda la, lo: self._route_place(la, lo, self.fullmap_tab))
        self.grid_tab.place_changed.connect(
            lambda la, lo: self._route_place(la, lo, self.grid_tab))
        self.print_tab.place_changed.connect(
            lambda la, lo: self._route_place(la, lo, self.print_tab))

        # ── Синхронизация СТИЛЯ карты между вкладками 1–4 ──
        # Меняешь стиль на любой вкладке — он применяется на всех остальных.
        # Роутер вместо попарных связей: не плодит пары при добавлении вкладок,
        # гвард рвёт петлю сигналов.
        self._style_sync_guard = False
        self._style_tabs = [self.place_tab, self.fullmap_tab,
                            self.grid_tab, self.print_tab]
        for tab in self._style_tabs:
            tab.style_combo.currentIndexChanged.connect(
                lambda idx, src=tab: self._route_style(idx, src))
            tab.add_style_requested.connect(
                lambda src=tab: self._add_custom_style(src))
            tab.edit_style_requested.connect(
                lambda src=tab: self._edit_custom_style(src))
            tab.remove_style_requested.connect(
                lambda src=tab: self._remove_custom_style(src))

        # Восстанавливаем настройки прошлого сеанса.
        self._load_settings()

    def _route_place(self, lat, lon, source):
        """Рассылает координаты всем вкладкам, кроме источника.
        Флаг-гвард предотвращает петлю (вкладка-приёмник может сама эмитить
        place_changed при обновлении метки)."""
        if self._place_sync_guard:
            return
        self._place_sync_guard = True
        try:
            if source is not self.place_tab:
                # Обновляем вкладку 1 без повторной рассылки (гвард поднят).
                self.place_tab._set_place(lat, lon, center=False)
            if source is not self.fullmap_tab:
                self.fullmap_tab.set_place(lat, lon)
            if source is not self.grid_tab:
                self.grid_tab.set_place(lat, lon)
            if source is not self.print_tab:
                self.print_tab.set_place(lat, lon)
            self.assemble_tab.set_place(lat, lon)
        finally:
            self._place_sync_guard = False

    def _route_style(self, idx, source):
        """Рассылает выбранный стиль карты всем вкладкам, кроме источника.
        Гвард предотвращает петлю (приёмник тоже эмитит currentIndexChanged)."""
        if self._style_sync_guard:
            return
        self._style_sync_guard = True
        try:
            for tab in self._style_tabs:
                if tab is source:
                    continue
                combo = tab.style_combo
                if 0 <= idx < combo.count() and combo.currentIndex() != idx:
                    combo.setCurrentIndex(idx)
        finally:
            self._style_sync_guard = False

    def _add_custom_style(self, source):
        """Кнопка «+» у списка стилей: диалог → сохранение → во все вкладки.
        Новый стиль сразу выбирается; синхронизация разнесёт его по вкладкам."""
        from ui.style_dialog import AddStyleDialog
        dlg = AddStyleDialog(self)
        if dlg.exec() != AddStyleDialog.Accepted:
            return
        key = config.add_custom_provider(dlg.name(), dlg.url(),
                                         dlg.attribution())
        for tab in self._style_tabs:
            tab.add_style(key)
        source.style_combo.setCurrentIndex(source.style_combo.count() - 1)

    def _edit_custom_style(self, source):
        """Кнопка ✎: меняет название и адрес выбранного пользовательского
        стиля на всех вкладках."""
        idx = source.style_combo.currentIndex()
        if not 0 <= idx < len(source._provider_keys):
            return
        key = source._provider_keys[idx]
        if not config.is_custom_provider(key):
            return
        from ui.style_dialog import AddStyleDialog
        dlg = AddStyleDialog(self, edit_key=key)
        if dlg.exec() != AddStyleDialog.Accepted:
            return
        config.update_custom_provider(key, dlg.name(), dlg.url())
        for tab in self._style_tabs:
            tab.update_style(key)

    def _remove_custom_style(self, source):
        """Кнопка «−»: удаляет выбранный пользовательский стиль со всех вкладок.
        Вместо него везде выбирается первый (встроенный) стиль."""
        idx = source.style_combo.currentIndex()
        if not 0 <= idx < len(source._provider_keys):
            return
        key = source._provider_keys[idx]
        if not config.is_custom_provider(key):
            return
        name = config.PROVIDERS[key][0]
        from ui.tab_helpers import ask_yes_no
        if not ask_yes_no(self, "Удаление стиля",
                          f"Удалить стиль «{name}»?\n"
                          "Уже скачанные карты и кэш тайлов останутся."):
            return
        config.remove_custom_provider(key)
        # Гвард: removeItem сам сдвигает текущий индекс и эмитит сигнал —
        # рассылка по вкладкам на полпути удаления спутала бы индексы.
        self._style_sync_guard = True
        try:
            for tab in self._style_tabs:
                tab.remove_style(key)
                tab.style_combo.setCurrentIndex(0)
        finally:
            self._style_sync_guard = False

    def _settings_tabs(self):
        """Вкладки, умеющие сохранять свои параметры."""
        return [self.place_tab, self.fullmap_tab, self.grid_tab,
                self.print_tab, self.assemble_tab]

    def _load_settings(self):
        s = QSettings()
        # Прокси (используются только при бане) → в глобальный менеджер.
        raw_proxies = s.value("proxy/list", config.DEFAULT_PROXY)
        proxies = [p for p in str(raw_proxies).splitlines() if p.strip()]
        if proxies:
            from core.proxy import get_manager
            get_manager().set_proxies(proxies)
        # Геометрию восстанавливаем, только если она сохранена ТЕКУЩЕЙ версией
        # приложения. Иначе (первый запуск после смены дефолта) — оставляем
        # размер из resize(), иначе старое сохранение его затрёт.
        saved_ver = s.value("window/geometry_version", 0, type=int)
        geom = s.value("window/geometry")
        if geom is not None and saved_ver == GEOMETRY_VERSION:
            self.restoreGeometry(geom)
        for tab in self._settings_tabs():
            if hasattr(tab, "load_settings"):
                tab.load_settings(s)
        # Координаты последнего места → рассылаются на все вкладки через вкладку 1.
        lat = s.value("place/lat", type=float)
        lon = s.value("place/lon", type=float)
        if lat and lon:
            self._restore_place(lat, lon)
        idx = s.value("window/tab", type=int)
        if (idx is not None and 0 <= idx < self.tabs.count()
                and self.tabs.isTabEnabled(idx)):
            self.tabs.setCurrentIndex(idx)

    def _restore_place(self, lat, lon):
        """Восстанавливает выбранное место на вкладке 1 и рассылает его
        остальным вкладкам через сигнал place_changed."""
        pt = self.place_tab
        for name in ("restore_place", "set_place", "_set_place"):
            fn = getattr(pt, name, None)
            if callable(fn):
                try:
                    fn(lat, lon, center=True)
                except TypeError:
                    fn(lat, lon)
                return
        if hasattr(pt, "lat_edit") and hasattr(pt, "lon_edit"):
            pt.lat_edit.setText(f"{lat:.4f}")
            pt.lon_edit.setText(f"{lon:.4f}")
            if hasattr(pt, "_apply_coords"):
                pt._apply_coords()

    def resizeEvent(self, event):
        """QTabWidget не шлёт события ресайза НЕАКТИВНЫМ вкладкам — они
        пересчитывают layout только когда становятся видимыми. Обновляем их
        принудительно. Заодно пересчитываем ширину вкладок таб-бара."""
        super().resizeEvent(event)
        QTimer.singleShot(0, self.tabs.tabBar().refresh_layout)

        current = self.tabs.currentWidget()
        for i in range(self.tabs.count()):
            w = self.tabs.widget(i)
            if w is None:
                continue
            if w is not current and current is not None:
                w.resize(current.size())
                if w.layout() is not None:
                    w.layout().invalidate()
                    w.layout().activate()
            w.updateGeometry()

    def changeEvent(self, event):
        """Ловим переход оконный ⇄ развёрнутый: Qt не пересчитывает
        ширину вкладок сам, дёргаем вручную."""
        super().changeEvent(event)
        if event.type() == QEvent.WindowStateChange:
            # Дожидаемся, пока окно получит новую геометрию, и только
            # потом пересчитываем вкладки.
            QTimer.singleShot(0, self.tabs.tabBar().refresh_layout)


    def closeEvent(self, event):
        s = QSettings()
        s.setValue("window/geometry", self.saveGeometry())
        s.setValue("window/geometry_version", GEOMETRY_VERSION)
        s.setValue("window/tab", self.tabs.currentIndex())
        if hasattr(self.place_tab, "get_coords"):
            coords = self.place_tab.get_coords()
            if coords and coords[0] is not None:
                s.setValue("place/lat", coords[0])
                s.setValue("place/lon", coords[1])
        for tab in self._settings_tabs():
            if hasattr(tab, "save_settings"):
                tab.save_settings(s)
        s.sync()
        super().closeEvent(event)

    def _add_placeholder(self, title):
        w = QWidget()
        lay = QVBoxLayout(w)
        lbl = QLabel(f"{title}\n\n(в разработке)")
        lbl.setAlignment(Qt.AlignCenter)
        lbl.setObjectName("Muted")
        lay.addWidget(lbl)
        self.tabs.addTab(w, title)