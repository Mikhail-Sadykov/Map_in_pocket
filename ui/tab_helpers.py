"""Общие вспомогательные функции для вкладок.

Вынесены сюда, чтобы не дублировать один и тот же код в tab_fullmap,
tab_grid, tab_print и tab_assemble. Это простые функции, а не миксин —
они не зависят от конкретного класса вкладки и получают всё нужное
через аргументы.
"""

import os
import sys
import subprocess

from PySide6.QtWidgets import QMessageBox

from core import config


def perim_to_radius(text, default):
    """Периметр (км, строка из поля) → радиус в км.

    Область считается квадратом, периметр = 8 × радиус (4 стороны × 2r… —
    исторически в проекте так: делим на 8). Некорректный ввод → default.
    """
    try:
        return float(str(text).replace(",", ".")) / 8.0
    except (ValueError, TypeError):
        return default


def color_rgb(combo):
    """RGB-кортеж выбранного цвета палитры из QComboBox."""
    name = combo.currentText()
    return config.OVERLAY_PALETTE.get(name, (0, 90, 200))


def color_hex(combo):
    """HEX-строка (#rrggbb) выбранного цвета палитры."""
    return "#%02x%02x%02x" % color_rgb(combo)


def open_file(path):
    """Открывает файл в ассоциированном приложении (для .png — просмотрщик).
    Кроссплатформенно: Windows / macOS / Linux."""
    if not path or not os.path.isfile(path):
        return
    try:
        if sys.platform == "win32":
            os.startfile(path)  # noqa: S606
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except OSError:
        pass


def open_folder(folder):
    """Открывает папку в системном файловом менеджере.

    Кроссплатформенно: Windows / macOS / Linux. Создаёт папку, если её нет.
    """
    if not folder:
        return
    if not os.path.isdir(folder):
        os.makedirs(folder, exist_ok=True)
    try:
        if sys.platform == "win32":
            os.startfile(folder)  # noqa: S606
        elif sys.platform == "darwin":
            subprocess.Popen(["open", folder])
        else:
            subprocess.Popen(["xdg-open", folder])
    except OSError:
        pass


def ask_yes_no(parent, title, text):
    """Вопрос с кнопками «Да»/«Нет». QMessageBox.question() подписал бы их
    по-английски (Yes/No): переводов Qt в сборке нет."""
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setIcon(QMessageBox.Question)
    box.setText(text)
    yes_btn = box.addButton("Да", QMessageBox.YesRole)
    box.addButton("Нет", QMessageBox.NoRole)
    box.setDefaultButton(yes_btn)
    box.exec()
    return box.clickedButton() is yes_btn


def manage_cache(parent):
    """Показывает диалог управления кэшем тайлов и чистит его по согласию."""
    from core.download import cache_stats, clear_cache, human_size
    count, size = cache_stats()
    if count == 0:
        QMessageBox.information(parent, "Кэш", "Кэш пуст.")
        return
    if ask_yes_no(parent, "Кэш тайлов",
                  f"В кэше {count} тайлов ({human_size(size)}).\n\n"
                  "Удалить весь кэш?"):
        removed = clear_cache()
        QMessageBox.information(parent, "Кэш", f"Удалено {removed} тайлов.")