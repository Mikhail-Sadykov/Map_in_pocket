"""Точка входа: запуск Qt-приложения OSM Map Downloader."""

import os
import sys

from PySide6.QtWidgets import QApplication

from ui.main_window import MainWindow


def load_stylesheet():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    qss_path = os.path.join(base_dir, "ui", "style.qss")
    try:
        with open(qss_path, encoding="utf-8") as f:
            qss = f.read()
    except OSError:
        return ""
    # QSS-пути к ресурсам относительны рабочей папки, а не файла стилей.
    # Подставляем абсолютный путь, чтобы иконки находились при любом запуске.
    icons_dir = os.path.join(base_dir, "ui", "icons").replace("\\", "/")
    qss = qss.replace("url(ui/icons/", f"url({icons_dir}/")
    return qss


def main():
    app = QApplication(sys.argv)
    app.setOrganizationName("MIP")
    app.setApplicationName("MIP — Map in Pocket")
    app.setStyleSheet(load_stylesheet())
    # Пользовательские стили — до создания вкладок: они строят списки стилей
    # в конструкторах.
    from core.config import load_custom_providers
    load_custom_providers()
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
