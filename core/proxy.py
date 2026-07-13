"""Управление прокси для обхода бана при скачивании тайлов.

Логика: в обычном режиме качаем НАПРЯМУЮ (без прокси). Прокси задействуется
ТОЛЬКО когда прямое соединение (и все зеркала) забанено. Тогда переключаемся
на первый рабочий прокси и сидим на нём, пока и он не забанится — тогда берём
следующий из списка.

Формат прокси — полный URL: http://user:pass@host:port (или http://host:port,
https://..., socks5://...). Список хранится в QSettings приложения.
"""

import threading

import requests

from .config import BROWSER_HEADERS


# Тестовый тайл OSM для проверки прокси (существующий тайл, зум 0 — весь мир).
_TEST_TILE_URL = "https://tile.openstreetmap.org/0/0/0.png"


class ProxyManager:
    """Хранит список прокси и текущий активный. Потокобезопасен.

    Обычный режим: current = None → запросы идут напрямую.
    После бана вызывается advance() → выбирается следующий прокси по списку.
    """

    def __init__(self, proxies=None):
        self._lock = threading.Lock()
        self._proxies = list(proxies) if proxies else []
        self._index = -1          # -1 = прямое соединение (без прокси)

    # ── Список ──
    def set_proxies(self, proxies):
        """Заменяет список прокси и сбрасывает на прямое соединение."""
        with self._lock:
            self._proxies = [p.strip() for p in proxies if p and p.strip()]
            self._index = -1

    def get_proxies(self):
        with self._lock:
            return list(self._proxies)

    # ── Текущий прокси ──
    def current(self):
        """Возвращает dict для requests (proxies=...) или None (прямое)."""
        with self._lock:
            if 0 <= self._index < len(self._proxies):
                url = self._proxies[self._index]
                return {"http": url, "https": url}
            return None

    def current_url(self):
        """URL текущего прокси или None (прямое соединение)."""
        with self._lock:
            if 0 <= self._index < len(self._proxies):
                return self._proxies[self._index]
            return None

    def advance(self):
        """Переключается на следующий прокси после бана.
        Возвращает URL нового прокси или None, если прокси кончились."""
        with self._lock:
            if not self._proxies:
                return None
            self._index += 1
            if self._index >= len(self._proxies):
                # Прокси кончились — дальше переключаться некуда.
                self._index = len(self._proxies)  # за границу = «нет прокси»
                return None
            return self._proxies[self._index]

    def has_more(self):
        """Есть ли ещё непопробованные прокси."""
        with self._lock:
            return self._index + 1 < len(self._proxies)

    def reset(self):
        """Сброс на прямое соединение (напр. в начале нового скачивания)."""
        with self._lock:
            self._index = -1


# ── Глобальный экземпляр (общий на процесс) ──
_manager = ProxyManager()


def get_manager():
    return _manager


# ── Тестирование прокси ──
def test_proxy(proxy_url, timeout=15):
    """Проверяет прокси реальным запросом тайла OSM.
    Возвращает (ok: bool, message: str)."""
    proxies = {"http": proxy_url, "https": proxy_url} if proxy_url else None
    try:
        resp = requests.get(_TEST_TILE_URL, headers=BROWSER_HEADERS,
                            proxies=proxies, timeout=timeout)
        if resp.status_code == 200:
            ctype = resp.headers.get("Content-Type", "")
            if ctype.lower().startswith("image/"):
                return True, "OK"
            return False, "Не изображение (возможно, заглушка)"
        if resp.status_code in (403, 429):
            return False, f"Заблокирован (HTTP {resp.status_code})"
        return False, f"HTTP {resp.status_code}"
    except requests.exceptions.ProxyError:
        return False, "Ошибка прокси"
    except requests.exceptions.ConnectTimeout:
        return False, "Таймаут подключения"
    except requests.exceptions.ConnectionError:
        return False, "Нет соединения"
    except requests.exceptions.RequestException as e:
        return False, f"Ошибка: {type(e).__name__}"
