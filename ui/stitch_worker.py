"""Фоновая склейка фрагментов (чтобы UI не зависал)."""

from PySide6.QtCore import QThread, Signal

from core.grid import build_grid_centers
from core.imaging import stitch_from_fragments


class StitchWorker(QThread):
    """Склеивает фрагменты в обзорное изображение в фоне."""

    progress = Signal(int, int, str)   # (готово, всего, метка фрагмента)
    done = Signal(object, object, int, int)  # (PIL.Image, centers, cols, rows)
    failed = Signal(str)

    def __init__(self, lat, lon, area_r, frag_r, zoom,
                 output_dir, prefix, draw_overlay, color):
        super().__init__()
        self.lat = lat
        self.lon = lon
        self.area_r = area_r
        self.frag_r = frag_r
        self.zoom = zoom
        self.output_dir = output_dir
        self.prefix = prefix
        self.draw_overlay = draw_overlay
        self.color = color

    def run(self):
        try:
            centers, cols, rows, tpf = build_grid_centers(
                self.lat, self.lon, self.area_r, self.frag_r, self.zoom)
            # Склеиваем ЧИСТОЕ изображение (без сетки) — сетку вкладка
            # накладывает сама, чтобы её можно было включать/выключать
            # в превью без пересклейки.
            img = stitch_from_fragments(
                centers, cols, rows, self.output_dir, self.prefix,
                draw_overlay=False, color=self.color,
                progress_cb=lambda d, t, lbl: self.progress.emit(d, t, lbl))
            self.done.emit(img, centers, cols, rows)
        except Exception as e:
            self.failed.emit(str(e))
