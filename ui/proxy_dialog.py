"""Модальное окно управления прокси: список, тестирование, сохранение."""

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QTableWidget, QTableWidgetItem,
    QPushButton, QLabel, QHeaderView, QAbstractItemView, QStyledItemDelegate,
    QLineEdit,
)
from PySide6.QtCore import Qt, QThread, Signal, QSettings
from PySide6.QtGui import QColor

from core.config import DEFAULT_PROXY
from core.proxy import get_manager, test_proxy


# Маска адреса: серый пример в пустой строке и в поле ввода.
PROXY_MASK = "socks5://логин:пароль@IP:порт"


class _MaskDelegate(QStyledItemDelegate):
    """Показывает маску, пока в ячейке прокси ничего не введено."""

    def createEditor(self, parent, option, index):
        editor = super().createEditor(parent, option, index)
        if isinstance(editor, QLineEdit):
            editor.setPlaceholderText(PROXY_MASK)
        return editor

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        if not index.data():
            painter.save()
            painter.setPen(QColor("#9aa3b5"))
            painter.drawText(option.rect.adjusted(6, 0, -6, 0),
                             Qt.AlignVCenter | Qt.AlignLeft, PROXY_MASK)
            painter.restore()


class _TestWorker(QThread):
    """Тестирует прокси в фоне, чтобы не морозить окно."""
    result = Signal(int, bool, str)   # (row, ok, message)
    finished_all = Signal()

    def __init__(self, items):
        super().__init__()
        self._items = items          # список (row, proxy_url)

    def run(self):
        for row, url in self._items:
            ok, msg = test_proxy(url)
            self.result.emit(row, ok, msg)
        self.finished_all.emit()


class ProxyDialog(QDialog):
    """Окно ввода и проверки прокси.

    Прокси используются ТОЛЬКО при бане (403/заглушка). В обычном режиме
    скачивание идёт напрямую. Формат: http://user:pass@host:port
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Прокси")
        self.setMinimumSize(560, 420)
        self._worker = None

        root = QVBoxLayout(self)

        info = QLabel(
            "Прокси используются только при блокировке (403). В обычном режиме "
            "карта качается напрямую.\n"
            f"Пример: {PROXY_MASK}\n"
            "Подходят также http:// и socks5h://")
        info.setWordWrap(True)
        info.setObjectName("Muted")
        root.addWidget(info)

        # Таблица: Прокси | Статус.
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Прокси", "Статус"])
        self.table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeToContents)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setItemDelegateForColumn(0, _MaskDelegate(self.table))
        root.addWidget(self.table, 1)

        # Кнопки управления строками.
        row_btns = QHBoxLayout()
        add_btn = QPushButton("Добавить")
        add_btn.clicked.connect(self._add_row)
        del_btn = QPushButton("Удалить")
        del_btn.clicked.connect(self._del_row)
        row_btns.addWidget(add_btn)
        row_btns.addWidget(del_btn)
        row_btns.addStretch(1)
        root.addLayout(row_btns)

        # Нижний ряд: тест + сохранить/закрыть.
        bottom = QHBoxLayout()
        self.test_btn = QPushButton("Тестировать")
        self.test_btn.clicked.connect(self._test_all)
        bottom.addWidget(self.test_btn)
        bottom.addStretch(1)
        save_btn = QPushButton("Сохранить")
        save_btn.setObjectName("Primary")
        save_btn.clicked.connect(self._save_and_close)
        close_btn = QPushButton("Закрыть")
        close_btn.clicked.connect(self.reject)
        bottom.addWidget(save_btn)
        bottom.addWidget(close_btn)
        root.addLayout(bottom)

        self._load()

    # ── Строки ──
    def _add_row(self, url=""):
        r = self.table.rowCount()
        self.table.insertRow(r)
        self.table.setItem(r, 0, QTableWidgetItem(url or ""))
        status = QTableWidgetItem("")
        status.setFlags(status.flags() & ~Qt.ItemIsEditable)
        self.table.setItem(r, 1, status)

    def _del_row(self):
        r = self.table.currentRow()
        if r >= 0:
            self.table.removeRow(r)

    def _collect(self):
        """Список (row, proxy_url) непустых строк."""
        items = []
        for r in range(self.table.rowCount()):
            cell = self.table.item(r, 0)
            url = cell.text().strip() if cell else ""
            if url:
                items.append((r, url))
        return items

    # ── Тест ──
    def _test_all(self):
        items = self._collect()
        if not items:
            return
        self.test_btn.setEnabled(False)
        self.test_btn.setText("Проверка…")
        for r, _ in items:
            self._set_status(r, "…")
        self._worker = _TestWorker(items)
        self._worker.result.connect(self._on_test_result)
        self._worker.finished_all.connect(self._on_test_done)
        self._worker.start()

    def _on_test_result(self, row, ok, msg):
        self._set_status(row, ("✓ " if ok else "✗ ") + msg)

    def _on_test_done(self):
        self.test_btn.setEnabled(True)
        self.test_btn.setText("Тестировать")
        self._worker = None

    def _set_status(self, row, text):
        item = self.table.item(row, 1)
        if item is None:
            item = QTableWidgetItem()
            item.setFlags(item.flags() & ~Qt.ItemIsEditable)
            self.table.setItem(row, 1, item)
        item.setText(text)

    # ── Сохранение / загрузка ──
    def _save_and_close(self):
        proxies = [url for _, url in self._collect()]
        get_manager().set_proxies(proxies)
        s = QSettings()
        s.setValue("proxy/list", "\n".join(proxies))
        s.sync()
        self.accept()

    def _load(self):
        s = QSettings()
        raw = s.value("proxy/list", DEFAULT_PROXY)
        proxies = [p for p in str(raw).splitlines() if p.strip()]
        if not proxies:
            proxies = get_manager().get_proxies()
        for url in proxies:
            self._add_row(url)
        if self.table.rowCount() == 0:
            self._add_row()   # одна пустая строка для удобства
