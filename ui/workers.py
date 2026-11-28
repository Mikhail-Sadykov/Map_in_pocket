"""Фоновые задачи через QThread (чтобы UI не зависал на сети)."""

import os
import threading

from PySide6.QtCore import QThread, Signal

from core.geo import geocode_place, reverse_geocode, estimate_grid
from core.download import (download_fragment_tiles, TileBlockedError,
                           MissingApiKeyError)


class GeocodeWorker(QThread):
    """Ищет место по названию в фоне."""

    done = Signal(list)      # список результатов
    failed = Signal(str)

    def __init__(self, query):
        super().__init__()
        self.query = query

    def run(self):
        try:
            results = geocode_place(self.query)
            self.done.emit(results or [])
        except Exception as e:
            self.failed.emit(str(e))


class ReverseGeocodeWorker(QThread):
    """Определяет населённый пункт по координатам в фоне."""

    done = Signal(float, float, str)    # координаты запроса и название
    failed = Signal(float, float)

    def __init__(self, lat, lon):
        super().__init__()
        self.lat, self.lon = lat, lon

    def run(self):
        try:
            name = reverse_geocode(self.lat, self.lon)
            self.done.emit(self.lat, self.lon, name)
        except Exception:
            self.failed.emit(self.lat, self.lon)


class DownloadWorker(QThread):
    """Качает одну область ИЛИ набор фрагментов в фоне.

    Один воркер обслуживает три вкладки:
      • вкладка 2 (полная карта)  — один job на всю область;
      • вкладка 4 (печать)        — один job на область печати;
      • вкладка 3 (сетка)         — по job на каждый фрагмент.

    jobs — список словарей, каждый описывает один сохраняемый файл:
        {
          "x_min", "x_max", "y_min", "y_max": границы тайлов (int),
          "zoom":     int,
          "retina":   bool,
          "url":      str  (tile_url_template),
          "path":     str  (куда сохранить .png),
          "label":    str  (необязательно, для статуса — напр. "A1"),
        }
    """

    # (сделано_тайлов_всего, всего_тайлов, текст_статуса)
    progress = Signal(int, int, str)
    # успешное завершение: список сохранённых путей
    finished = Signal(list)
    # ошибка отдельного тайла (не фатальная) — для лога
    tile_error = Signal(str)
    # фатальная ошибка / прерывание
    failed = Signal(str)
    # отменено пользователем
    cancelled = Signal()
    # сервер заблокировал доступ (HTTP 403/429) — нужен VPN / смена IP
    blocked = Signal(int)      # передаёт HTTP-код блокировки
    # у выбранного стиля не задан API-ключ — нужен ввод в настройках.
    # Отдельно от blocked: это НЕ бан, менять IP бессмысленно.
    no_api_key = Signal(str)   # передаёт текст ошибки

    def __init__(self, jobs):
        super().__init__()
        self.jobs = jobs
        self._cancel = threading.Event()
        # Считаем общий объём работы заранее (для сквозного прогресса).
        self._total_tiles = 0
        for j in jobs:
            cols = j["x_max"] - j["x_min"] + 1
            rows = j["y_max"] - j["y_min"] + 1
            self._total_tiles += cols * rows

    def cancel(self):
        """Просит воркер остановиться при первой возможности."""
        self._cancel.set()

    class _LogQueue:
        """Мостик log_queue → сигнал tile_error (у download.py интерфейс .put)."""
        def __init__(self, emit):
            self._emit = emit

        def put(self, item):
            try:
                _level, msg = item
            except (ValueError, TypeError):
                msg = str(item)
            self._emit(msg)

    def run(self):
        saved = []
        done_before = 0  # тайлов завершено в предыдущих job'ах
        log_queue = self._LogQueue(self.tile_error.emit)

        try:
            for j in self.jobs:
                if self._cancel.is_set():
                    self.cancelled.emit()
                    return

                cols = j["x_max"] - j["x_min"] + 1
                rows = j["y_max"] - j["y_min"] + 1
                job_total = cols * rows
                label = j.get("label", "")
                prefix = f"Фрагмент {label}: " if label else ""

                os.makedirs(os.path.dirname(os.path.abspath(j["path"])),
                            exist_ok=True)

                def on_tile(done_in_job, _total_in_job,
                            _done_before=done_before, _prefix=prefix):
                    # Сквозной прогресс по всем job'ам.
                    total_done = _done_before + done_in_job
                    self.progress.emit(
                        total_done, self._total_tiles,
                        f"{_prefix}тайл {done_in_job}/{_total_in_job}")

                ok = download_fragment_tiles(
                    j["x_min"], j["x_max"], j["y_min"], j["y_max"],
                    j["zoom"], j["retina"], j["url"], j["path"],
                    self._cancel, log_queue, on_tile,
                    crop_center=j.get("crop_center"))

                if not ok:  # download вернул False → отмена
                    self.cancelled.emit()
                    return

                saved.append(j["path"])
                done_before += job_total

            self.finished.emit(saved)

        except MissingApiKeyError as e:
            # ВАЖНО: этот except должен идти ВЫШЕ общего `except Exception`,
            # иначе тот перехватит ошибку первым и пользователь увидит
            # невнятное сообщение вместо подсказки «впишите ключ».
            self.no_api_key.emit(str(e))
        except TileBlockedError as e:
            self.blocked.emit(e.status_code)
        except Exception as e:
            self.failed.emit(str(e))
