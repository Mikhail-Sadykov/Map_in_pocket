# -*- mode: python ; coding: utf-8 -*-
"""Конфиг сборки MIP (Map in Pocket) в один .exe.

Запуск:  pyinstaller mip.spec --noconfirm

Важные моменты:
  * QWebEngineView тянет Chromium — PySide6-хук подхватывает его сам, но
    ресурсы (locales, .pak) обязаны попасть в сборку, иначе карта будет
    просто белой.
  * Все не-Python файлы (иконки, style.qss, map.html) нужно перечислить
    в datas — PyInstaller их сам не найдёт.
"""

import os
from PyInstaller.utils.hooks import collect_data_files

block_cipher = None

# --- Ресурсы, которые должны попасть в сборку ---
datas = [
    ("ui/icons", "ui/icons"),        # иконки вкладок и приложения
    ("ui/style.qss", "ui"),          # стили (поправь путь, если лежит иначе)
    ("ui/map.html", "ui"),           # шаблон Leaflet-карты
]
# Оставляем только реально существующие пути, чтобы сборка не падала.
datas = [(src, dst) for src, dst in datas if os.path.exists(src)]

# Ресурсы Qt WebEngine (Chromium) — без них карта не отрисуется.
datas += collect_data_files("PySide6", subdir="Qt/resources")
datas += collect_data_files("PySide6", subdir="Qt/translations/qtwebengine_locales")

hiddenimports = [
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebChannel",
    "PySide6.QtPrintSupport",
    "PIL.Image",
    "PIL.ImageDraw",
    "PIL.ImageFont",
]

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # Лишние тяжёлые пакеты — вон из сборки (экономит ~100 МБ).
    excludes=["tkinter", "matplotlib", "numpy.testing", "pytest"],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="MIP",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,                    # UPX ломает Qt-библиотеки — не включать
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,                # без чёрного окна консоли
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon="ui/icons/mip.ico",
)
