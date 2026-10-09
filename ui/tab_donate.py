"""Вкладка «Поддержать проект»: способы пожертвований с QR-кодами."""

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame,
    QScrollArea, QApplication,
)
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QPixmap, QDesktopServices, QPainter, QColor, QPen
from core.config import resource_path

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame,
    QScrollArea, QApplication, QGraphicsBlurEffect,
)

# Placeholder-реквизиты — замените на свои.
# logo: путь к файлу логотипа (PNG/SVG). Пусто → рамка-заглушка.
# qr:   путь к картинке QR-кода (PNG/SVG). Пусто → серая заглушка «QR».
# Реквизиты для поддержки проекта.
# logo: путь к файлу логотипа (PNG/SVG). Пусто → рамка-заглушка.
# qr:   путь к картинке QR-кода (PNG/SVG). Пусто → серая заглушка «QR».
DONATION_METHODS = [
    {
        "name": "Boosty",
        "desc": "Разовая или ежемесячная поддержка. Принимаются карты РФ.",
        "value": "https://boosty.to/digital_p/donate",
        "button": "Открыть Boosty",
        "is_link": True,
        "logo": "ui/icons/boosty.png",
        "qr": "ui/icons/qr_boosty.png",
    },
    {
        "name": "Карта / ЮMoney",
        "desc": "Разовый перевод на карту или кошелёк ЮMoney.",
        "value": "https://yoomoney.ru/to/4100119573914616",
        "button": "Открыть ЮMoney",
        "is_link": True,
        "logo": "ui/icons/yoomoney.png",
        "qr": "ui/icons/qr_yoomoney.png",
    },
    {
        "name": "USDT (TRC-20) — TronLink",
        "desc": "Перевод в криптовалюте, сеть TRON. Скопируйте адрес кошелька.",
        "value": "TDKMKwBdXK1UBpW4eM9whRrLbwxyNtNS5W",
        "button": "Копировать адрес",
        "is_link": False,
        "logo": "ui/icons/tronlink.png",
        "qr": "ui/icons/qr_usdt_tron.png",
    },
    {
        "name": "USDT (TRC-20) — Bybit",
        "desc": "Перевод в криптовалюте, сеть TRON. Скопируйте адрес кошелька.",
        "value": "TYpjNEd6WGrWPn6F1UxHUpeZgaXVQTYS1Y",
        "button": "Копировать адрес",
        "is_link": False,
        "logo": "ui/icons/bybit.png",
        "qr": "ui/icons/qr_usdt_bybit.png",
    },
]


def make_qr_placeholder(size=150):
    """Серая заглушка вместо QR-кода."""
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.Antialiasing)
    # Фон.
    painter.setBrush(QColor("#f0f2f7"))
    painter.setPen(QPen(QColor("#dde2ec"), 1))
    painter.drawRoundedRect(0, 0, size - 1, size - 1, 10, 10)
    # Надпись «QR».
    painter.setPen(QColor("#a0a7b6"))
    font = painter.font()
    font.setPointSize(int(size * 0.14))
    font.setBold(True)
    painter.setFont(font)
    painter.drawText(pix.rect(), Qt.AlignCenter, "QR")
    painter.end()
    return pix


class DonateTab(QWidget):
    """Способы поддержки проекта."""

    def __init__(self):
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        outer.addWidget(scroll)

        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(14)
        scroll.setWidget(content)

        # Вкладка временно закрыта: содержимое размыто.
        blur = QGraphicsBlurEffect(content)
        blur.setBlurRadius(14)
        content.setGraphicsEffect(blur)
        content.setEnabled(False)

        # Заголовок.
        title = QLabel("Поддержать проект")
        title.setStyleSheet("font-size:22px; font-weight:700; color:#1f2733;")
        root.addWidget(title)

        intro = QLabel(
            "Это приложение развивается как свободный проект. Если оно вам "
            "полезно — любая поддержка помогает уделять ему больше времени: "
            "добавлять форматы, исправлять ошибки и поддерживать серверы. "
            "Спасибо, что пользуетесь!")
        intro.setWordWrap(True)
        intro.setObjectName("Muted")
        root.addWidget(intro)

        # Карточки способов.
        for method in DONATION_METHODS:
            root.addWidget(self._make_card(method))

        # Ненавязчивая приписка.
        footer = QLabel(
            "Пожертвования добровольны и не открывают дополнительных функций — "
            "приложение полностью бесплатно.")
        footer.setWordWrap(True)
        footer.setObjectName("Muted")
        footer.setStyleSheet("color:#a0a7b6; font-size:12px;")
        root.addWidget(footer)

        root.addStretch(1)

    def _make_card(self, method):
        card = QFrame()
        card.setObjectName("Card")
        row = QHBoxLayout(card)
        row.setContentsMargins(16, 14, 16, 14)
        row.setSpacing(16)

        # QR: картинка из файла или серая заглушка.
        qr_label = QLabel()
        qr_label.setFixedSize(150, 150)
        qr_label.setAlignment(Qt.AlignCenter)
        qr_path = method.get("qr", "")
        qr_pix = QPixmap(resource_path(qr_path)) if qr_path else QPixmap()
        if not qr_pix.isNull():
            qr_label.setPixmap(qr_pix.scaled(150, 150, Qt.KeepAspectRatio,
                                             Qt.SmoothTransformation))
        else:
            qr_label.setPixmap(make_qr_placeholder())
        row.addWidget(qr_label)

        # Текст + кнопка справа.
        col = QVBoxLayout()
        col.setSpacing(6)

        # Название с рамкой под логотип.
        name_row = QHBoxLayout()
        name_row.setSpacing(10)
        # Логотип: картинка из файла или рамка-заглушка.
        logo = QLabel()
        logo.setFixedSize(40, 40)
        logo.setAlignment(Qt.AlignCenter)
        logo_path = method.get("logo", "")
        pix = QPixmap(resource_path(logo_path)) if logo_path else QPixmap()
        if not pix.isNull():
            logo.setPixmap(pix.scaled(40, 40, Qt.KeepAspectRatio,
                                      Qt.SmoothTransformation))
        else:
            logo.setText("логотип")
            logo.setStyleSheet(
                "background:#f0f2f7; border:1px dashed #c3cad8;"
                " border-radius:8px; color:#a0a7b6; font-size:9px;")
        name_row.addWidget(logo)
        name = QLabel(method["name"])
        name.setObjectName("CardTitle")
        name_row.addWidget(name)
        name_row.addStretch(1)
        col.addLayout(name_row)

        desc = QLabel(method["desc"])
        desc.setWordWrap(True)
        desc.setObjectName("Muted")
        col.addWidget(desc)

        # Значение (адрес/ссылка) — мелким моноширинным.
        value = QLabel(method["value"])
        value.setStyleSheet("color:#5a6373; font-size:12px;")
        value.setWordWrap(True)
        value.setTextInteractionFlags(Qt.TextSelectableByMouse)
        col.addWidget(value)

        col.addStretch(1)
        btn = QPushButton(method["button"])
        btn.setObjectName("Accent")
        if method["is_link"]:
            btn.clicked.connect(
                lambda _=False, u=method["value"]: QDesktopServices.openUrl(QUrl(u)))
        else:
            btn.clicked.connect(
                lambda _=False, v=method["value"]: self._copy(v, btn))
        btn.setFixedWidth(180)
        col.addWidget(btn)

        row.addLayout(col, 1)
        return card

    def _copy(self, value, btn):
        QApplication.clipboard().setText(value)
        old = btn.text()
        btn.setText("Скопировано ✓")
        from PySide6.QtCore import QTimer
        QTimer.singleShot(1500, lambda: btn.setText(old))