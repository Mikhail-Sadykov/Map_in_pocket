"""Вкладка «Обратная связь»: контакты автора и версия приложения."""

import os

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame, QSizePolicy
)
from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QIcon

from core import config

ICONS_DIR = os.path.join(os.path.dirname(__file__), "icons")


def _icon_label(name, size=18):
    """QLabel с SVG-иконкой из ui/icons/."""
    lbl = QLabel()
    path = os.path.join(ICONS_DIR, name)
    if os.path.exists(path):
        lbl.setPixmap(QIcon(path).pixmap(QSize(size, size)))
    lbl.setFixedSize(26, size)   # общая ширина колонки иконок
    return lbl


def _row_widget(layout):
    """Оборачивает строку в виджет фиксированной высоты.
    Без этого QVBoxLayout карточки растягивает строки по вертикали."""
    w = QWidget()
    w.setLayout(layout)
    w.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
    return w


def _card_title(icon_name, text):
    """Заголовок карточки: иконка + текст."""
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(10)
    row.addWidget(_icon_label(icon_name, 24))   # было 20
    lbl = QLabel(text)
    lbl.setObjectName("CardTitle")
    row.addWidget(lbl)
    row.addStretch(1)
    return _row_widget(row)


def _field_row(icon_name, caption, widget):
    """Строка «иконка + подпись + значение»."""
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(10)
    row.addWidget(_icon_label(icon_name, 20))   # было 16
    cap = QLabel(caption)
    cap.setFixedWidth(88)
    row.addWidget(cap)
    row.addWidget(widget)
    row.addStretch(1)
    return _row_widget(row)


def _link(html):
    """QLabel-ссылка, открывающаяся во внешнем приложении."""
    lbl = QLabel(html)
    lbl.setOpenExternalLinks(True)
    lbl.setTextInteractionFlags(Qt.TextBrowserInteraction)
    return lbl


class FeedbackTab(QWidget):
    """Контакты для связи и информация о версии."""

    def __init__(self):
        super().__init__()

        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(10)

        # ── Карточка: обратная связь ──
        card = QFrame()
        card.setObjectName("Card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(20, 18, 20, 18)
        cl.setSpacing(10)

        cl.addWidget(_card_title("mail.svg", "Обратная связь"))

        intro = QLabel(
            "Нашли ошибку, есть идея или вопрос — напишите мне.\n"
            "Отвечаю на все сообщения.")
        intro.setObjectName("Muted")
        intro.setWordWrap(True)
        cl.addWidget(intro)

        cl.addSpacing(6)

        mail = config.FEEDBACK_EMAIL
        tg = config.FEEDBACK_TELEGRAM.lstrip("@")

        cl.addWidget(_field_row(
            "at-sign.svg", "Почта:",
            _link(f'<a href="mailto:{mail}">{mail}</a>')))

        cl.addWidget(_field_row(
            "send.svg", "Telegram:",
            _link(f'<a href="https://t.me/{tg}">@{tg}</a>')))

        root.addWidget(card)

        # ── Карточка: о программе ──
        about = QFrame()
        about.setObjectName("Card")
        al = QVBoxLayout(about)
        al.setContentsMargins(20, 18, 20, 18)
        al.setSpacing(8)

        al.addWidget(_card_title("info.svg", "О программе"))

        name_val = QLabel(config.APP_TITLE)
        name_val.setStyleSheet("font-weight:600;")
        al.addWidget(_field_row("map.svg", "Название:", name_val))

        ver_val = QLabel(config.APP_VERSION)
        ver_val.setObjectName("ZoomHint")
        al.addWidget(_field_row("info.svg", "Версия:", ver_val))

        al.addWidget(_field_row(
            "map-pin.svg", "Данные:",
            _link('<a href="https://www.openstreetmap.org/copyright">'
                  '© OpenStreetMap contributors</a>')))

        root.addWidget(about)
        root.addStretch(1)