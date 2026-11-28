"""Вкладка «Обратная связь»: контакты автора, версия, ссылка на репозиторий."""

import os

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame, QPushButton,
    QSizePolicy, QScrollArea,
)
from PySide6.QtCore import Qt, QSize, QUrl
from PySide6.QtGui import QIcon, QDesktopServices

from core import config

ICONS_DIR = os.path.join(os.path.dirname(__file__), "icons")

PLATE_SIZE = 40   # сторона синей плашки под иконкой
ICON_SIZE = 20    # сама иконка внутри плашки


def _icon_plate(name, plate=PLATE_SIZE, icon=ICON_SIZE):
    """Иконка в мягкой синей плашке (квадрат со скруглением).

    Плашка — QLabel с фоном из QSS (#IconPlate), иконка — пиксмапа по центру.
    Отдельный виджет-обёртка не нужен: QLabel умеет и фон, и картинку."""
    lbl = QLabel()
    lbl.setObjectName("IconPlate")
    lbl.setFixedSize(plate, plate)
    lbl.setAlignment(Qt.AlignCenter)
    path = os.path.join(ICONS_DIR, name)
    if os.path.exists(path):
        lbl.setPixmap(QIcon(path).pixmap(QSize(icon, icon)))
    return lbl


def _link_label(html):
    """QLabel-ссылка, открывающаяся во внешнем браузере/клиенте."""
    lbl = QLabel(html)
    lbl.setOpenExternalLinks(True)
    lbl.setTextInteractionFlags(Qt.TextBrowserInteraction)
    return lbl


def _open_url(url):
    """Открывает ссылку в системном браузере."""
    QDesktopServices.openUrl(QUrl(url))


def _ext_button(url):
    """Компактная кнопка «открыть во внешнем приложении» (иконка справа)."""
    btn = QPushButton()
    path = os.path.join(ICONS_DIR, "external-link.svg")
    if os.path.exists(path):
        btn.setIcon(QIcon(path))
        btn.setIconSize(QSize(18, 18))
    btn.setFixedSize(34, 34)
    btn.setCursor(Qt.PointingHandCursor)
    btn.setFlat(True)
    btn.setStyleSheet("border:none; background:transparent;")
    btn.clicked.connect(lambda _=False, u=url: _open_url(u))
    return btn


class _ListRow(QFrame):
    """Строка-элемент списка: плашка-иконка, подпись, значение, кнопка.

    url — если задан, справа появляется кнопка внешней ссылки."""

    def __init__(self, icon_name, caption, value_widget, url=None):
        super().__init__()
        self.setObjectName("ListRow")
        # Fixed по вертикали: иначе QVBoxLayout карточки растянет строки
        # и они разъедутся по всей высоте.
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)

        row = QHBoxLayout(self)
        row.setContentsMargins(14, 10, 10, 10)
        row.setSpacing(14)

        row.addWidget(_icon_plate(icon_name, 32, 16))

        cap = QLabel(caption)
        cap.setObjectName("FieldCaption")
        cap.setFixedWidth(90)
        row.addWidget(cap)

        row.addWidget(value_widget)
        row.addStretch(1)

        if url:
            row.addWidget(_ext_button(url))


class FeedbackTab(QWidget):
    """Контакты для связи, информация о версии, ссылки на репозиторий."""

    def __init__(self):
        super().__init__()

        # Скролл: на маленьких окнах карточки не должны обрезаться.
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        outer.addWidget(scroll)

        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(14)
        scroll.setWidget(content)

        root.addWidget(self._feedback_card())
        root.addWidget(self._about_card())
        root.addWidget(self._idea_box())
        root.addWidget(self._footer())
        root.addStretch(1)

    # ── Карточка: обратная связь ──
    def _feedback_card(self):
        card = QFrame()
        card.setObjectName("Card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(20, 18, 20, 18)
        cl.setSpacing(12)

        cl.addWidget(self._card_header("mail.svg", "Обратная связь"))

        intro = QLabel(
            "Нашли ошибку, есть идея или вопрос — напишите мне.\n"
            "Отвечаю на все сообщения.")
        intro.setObjectName("Muted")
        intro.setWordWrap(True)
        cl.addWidget(intro)

        mail = config.FEEDBACK_EMAIL
        tg = config.FEEDBACK_TELEGRAM.lstrip("@")
        tg_url = f"https://t.me/{tg}"

        cl.addWidget(_ListRow(
            "at-sign.svg", "Почта:",
            _link_label(f'<a href="mailto:{mail}">{mail}</a>'),
            url=f"mailto:{mail}"))

        cl.addWidget(_ListRow(
            "send.svg", "Telegram:",
            _link_label(f'<a href="{tg_url}">@{tg}</a>'),
            url=tg_url))

        return card

    # ── Карточка: о программе ──
    def _about_card(self):
        card = QFrame()
        card.setObjectName("Card")
        al = QVBoxLayout(card)
        al.setContentsMargins(20, 18, 20, 18)
        al.setSpacing(12)

        al.addWidget(self._card_header("info.svg", "О программе"))

        name_val = QLabel(config.APP_TITLE)
        name_val.setObjectName("FieldValue")
        al.addWidget(_ListRow("map.svg", "Название:", name_val))

        # Версия — ссылка на страницу релизов.
        ver_link = _link_label(
            f'<a href="{config.GITHUB_RELEASES}">{config.APP_VERSION}</a>')
        al.addWidget(_ListRow("tag.svg", "Версия:", ver_link,
                              url=config.GITHUB_RELEASES))

        al.addWidget(_ListRow(
            "github.svg", "Репозиторий:",
            _link_label(f'<a href="{config.GITHUB_REPO}">GitHub</a>'),
            url=config.GITHUB_REPO))

        al.addWidget(_ListRow(
            "map-pin.svg", "Данные:",
            _link_label('<a href="https://www.openstreetmap.org/copyright">'
                        '© OpenStreetMap contributors</a>'),
            url="https://www.openstreetmap.org/copyright"))

        return card

    # ── Блок: идеи и предложения ──
    def _idea_box(self):
        box = QFrame()
        box.setObjectName("IdeaBox")
        box.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)

        row = QHBoxLayout(box)
        row.setContentsMargins(18, 16, 18, 16)
        row.setSpacing(14)

        row.addWidget(_icon_plate("lightbulb.svg"))

        col = QVBoxLayout()
        col.setSpacing(2)
        title = QLabel("Идеи и предложения")
        title.setObjectName("FieldValue")
        col.addWidget(title)
        sub = QLabel("Если у вас есть идеи по улучшению программы, "
                     "буду рад их услышать!")
        sub.setObjectName("Muted")
        sub.setWordWrap(True)
        col.addWidget(sub)
        row.addLayout(col, 1)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addWidget(self._idea_button(
            "Идея в Telegram", config.IDEAS_TELEGRAM))
        # GitHub Issues, а не mailto: почтовый клиент у большинства не настроен,
        # и кнопка бы просто не срабатывала. Issues открываются в браузере.
        buttons.addWidget(self._idea_button(
            "Предложить идею", config.GITHUB_ISSUES))
        row.addLayout(buttons)

        return box

    @staticmethod
    def _idea_button(text, url):
        btn = QPushButton(text)
        btn.setObjectName("Accent")
        btn.setCursor(Qt.PointingHandCursor)
        # Белая иконка: синяя на синей кнопке была бы не видна.
        icon_path = os.path.join(ICONS_DIR, "external-link-white.svg")
        if os.path.exists(icon_path):
            btn.setIcon(QIcon(icon_path))
            btn.setIconSize(QSize(16, 16))
        btn.setMinimumHeight(42)
        btn.setMinimumWidth(210)
        # Не даём кнопке сжиматься: без этого длинный текст слева выдавливает
        # её и надпись обрезается.
        btn.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        btn.clicked.connect(lambda _=False, u=url: _open_url(u))
        return btn

    # ── Футер ──
    def _footer(self):
        w = QWidget()
        w.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        col = QVBoxLayout(w)
        col.setContentsMargins(0, 10, 0, 10)
        col.setSpacing(8)

        # Линия — сердечко — линия.
        line_row = QHBoxLayout()
        line_row.setSpacing(14)
        line_row.addStretch(1)

        left = QFrame()
        left.setObjectName("Divider")
        left.setFixedWidth(140)
        line_row.addWidget(left)

        heart = QLabel()
        heart_path = os.path.join(ICONS_DIR, "heart.svg")
        if os.path.exists(heart_path):
            heart.setPixmap(QIcon(heart_path).pixmap(QSize(16, 16)))
        heart.setFixedSize(16, 16)
        line_row.addWidget(heart)

        right = QFrame()
        right.setObjectName("Divider")
        right.setFixedWidth(140)
        line_row.addWidget(right)

        line_row.addStretch(1)
        col.addLayout(line_row)

        note = QLabel(f"Спасибо, что используете {config.APP_NAME}!")
        note.setObjectName("FooterNote")
        note.setAlignment(Qt.AlignCenter)
        col.addWidget(note)

        return w

    # ── Общее: заголовок карточки ──
    @staticmethod
    def _card_header(icon_name, text):
        w = QWidget()
        w.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        row = QHBoxLayout(w)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        row.addWidget(_icon_plate(icon_name))
        lbl = QLabel(text)
        lbl.setObjectName("CardTitle")
        row.addWidget(lbl)
        row.addStretch(1)
        return w
