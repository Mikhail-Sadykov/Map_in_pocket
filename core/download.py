"""Скачивание тайлов и сборка фрагментов карты."""

import itertools
import os
import random
import threading
import time
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone
from io import BytesIO

import requests
from PIL import Image

from .config import (BROWSER_HEADERS, SUBDOMAINS, DELAY, CACHE_DIR,
                     mirrors_for_url, resolve_url, needs_api_key,
                     has_valid_key, tile_size_for_url)
from .proxy import get_manager
from .geo import estimate_grid


# ── Глобальный троттл: минимальный интервал между сетевыми запросами ──
# Соблюдение OSM Tile Usage Policy: не «долбить» сервер без пауз.
# DELAY берётся из config; интервал общий на весь процесс (все вкладки).
_throttle_lock = threading.Lock()
_last_request_ts = [0.0]


def _throttle():
    """Пауза между сетевыми запросами со случайной длительностью 0.5×–1.5× DELAY.
    Интервал гуляет от запроса к запросу, чтобы ритм не был машинно-ровным."""
    with _throttle_lock:
        now = time.monotonic()
        # Множитель 0.5–1.5: при DELAY=1.2 это ~0.6–1.8 с.
        factor = random.uniform(0.5, 1.5)
        min_gap = (DELAY * factor) if DELAY else random.uniform(0.05, 0.15)
        wait = _last_request_ts[0] + min_gap - now
        if wait > 0:
            time.sleep(wait)
        _last_request_ts[0] = time.monotonic()


def _retry_after_seconds(response):
    """Возвращает число секунд из заголовка Retry-After (или None).
    Поддерживает и числовой формат (секунды), и HTTP-дату."""
    val = response.headers.get("Retry-After")
    if not val:
        return None
    val = val.strip()
    try:
        return max(0.0, float(val))
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(val)
        if dt is not None:
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            delta = (dt - datetime.now(timezone.utc)).total_seconds()
            return max(0.0, delta)
    except (TypeError, ValueError):
        pass
    return None


class TileBlockedError(Exception):
    """Сервер заблокировал доступ (HTTP 403/429). Скачивание нужно остановить —
    вероятно, требуется включить/выключить VPN или сменить IP."""

    def __init__(self, status_code, url=""):
        self.status_code = status_code
        self.url = url
        super().__init__(f"Доступ заблокирован (HTTP {status_code})")


class MissingApiKeyError(Exception):
    """У провайдера не задан API-ключ. Скачивание невозможно — пользователю
    нужно вписать ключ в настройках."""

    def __init__(self, url=""):
        self.url = url
        super().__init__(
            "Для этого стиля карты нужен API-ключ. "
            "Впишите его в настройках или выберите другой стиль.")


# Хеши известных заглушек бана (MD5 сырого содержимого ответа).
# Заглушки отдаются с HTTP 200, поэтому их ловим по содержимому, а не по коду.
# Чтобы добавить точный эталон: сохраните файл заглушки и впишите его MD5 сюда.
KNOWN_BLOCK_HASHES = {
    # "здесь_md5_файла_заглушки",
}


def _is_block_tile(content, img, expected_size):
    """Похоже ли содержимое ответа на заглушку бана (HTTP 200, но не карта)?

    Три уровня проверки:
      1. Точный хеш известной заглушки — самый надёжный.
      2. Неверный размер тайла — настоящий тайл строго 256×256 (или 512).
      3. Эвристика: у заглушки (текст на белом фоне) очень мало уникальных
         цветов по сравнению с настоящим тайлом карты.
    Возвращает True, если тайл выглядит как заглушка блокировки.
    """
    import hashlib
    # 1. Точный эталон.
    if hashlib.md5(content).hexdigest() in KNOWN_BLOCK_HASHES:
        return True
    # 2. Размер. Настоящий тайл — квадрат ожидаемого размера.
    w, h = img.size
    if (w, h) != (expected_size, expected_size):
        return True
    # 3. Эвристика: заглушка — это макет (текст на однотонном фоне).
    #    Признак: очень мало уникальных цветов И один цвет (фон) занимает
    #    больше половины площади.
    #    Тайл РОВНО одного цвета — не заглушка: на заглушке есть текст.
    #    Такие тайлы настоящие — море/озеро у OSM, пустое поле на большом
    #    зуме; раньше они останавливали скачивание «ошибкой HTTP 200».
    try:
        small = img.convert("RGB").resize((64, 64))
        colors = small.getcolors(maxcolors=4096)
        if colors is not None and len(colors) == 1:
            return False
        if colors is not None and len(colors) <= 12:
            total = sum(c for c, _ in colors)
            dominant = max(c for c, _ in colors)
            if total and dominant / total > 0.55:
                return True
    except Exception:
        pass
    return False


def _download_tile_single(z, x, y, session, subdomain, tile_url_template,
                          retina, max_retries=4, base_size=256):
    """Качает тайл с ОДНОГО конкретного URL-шаблона (без кэша, без зеркал).
    Бросает TileBlockedError при 403/429 или заглушке. Кэш и перебор зеркал —
    в обёртке download_tile.

    base_size — «родной» размер тайла провайдера (256 у большинства, 512 у
    MapTiler). Нужен для проверки на заглушку бана."""
    # API-ключ подставляем ТОЛЬКО здесь, перед самым запросом. Выше по стеку
    # (в кэше) используется шаблон с {key} — иначе смена ключа сбросила бы кэш.
    resolved = resolve_url(tile_url_template)
    url = resolved.format(s=subdomain, z=z, x=x, y=y)
    # Retina @2x: работает только у «чистых» .png-шаблонов без query-строки.
    # У MapTiler/Thunderforest свой формат ретины — не трогаем.
    if retina and "?" not in resolved and resolved.endswith(".png"):
        url = url.replace(".png", "@2x.png")

    # 403/429 = блокировка.
    block_codes = {403, 429}
    retry_codes = {500, 502, 503, 504}
    for attempt in range(max_retries):
        try:
            _throttle()  # глобальная пауза между сетевыми запросами
            proxies = get_manager().current()  # None в обычном режиме
            response = session.get(url, headers=BROWSER_HEADERS, timeout=30,
                                   proxies=proxies)
            if response.status_code in block_codes:
                raise TileBlockedError(response.status_code, url)
            if response.status_code in retry_codes:
                # Уважаем Retry-After, если сервер его прислал (сек. или дата).
                wait = _retry_after_seconds(response)
                if wait is None:
                    wait = (2 ** (attempt + 1)) + random.uniform(0, 1.0)
                time.sleep(wait)
                continue
            response.raise_for_status()
            # Заглушки бана приходят с кодом 200. Ловим их по содержимому:
            # сначала по Content-Type (текст/html вместо картинки),
            ctype = response.headers.get("Content-Type", "")
            if ctype and not ctype.lower().startswith("image/"):
                raise TileBlockedError(response.status_code or 200, url)
            content = response.content
            img = Image.open(BytesIO(content))
            img.load()
            if img.mode not in ("RGB", "RGBA"):
                img = img.convert("RGB")
            # затем по размеру / хешу / числу цветов.
            expected = base_size * 2 if retina else base_size
            if _is_block_tile(content, img, expected):
                raise TileBlockedError(response.status_code or 200, url)
            return img
        except requests.exceptions.RequestException:
            if attempt == max_retries - 1:
                raise
            time.sleep((2 ** (attempt + 1)) + random.uniform(0, 1.0))

    raise RuntimeError(f"Не удалось скачать тайл {z}/{x}/{y}")


def download_tile(z, x, y, session, subdomain, tile_url_template, retina,
                  max_retries=4):
    """Качает тайл с кэшированием и переключением зеркал при бане.

    Кэш общий для всех зеркал одного стиля (ключ = основной URL стиля).
    Если текущее зеркало вернуло 403/заглушку — пробуем следующее зеркало
    ТОГО ЖЕ стиля (рендер не меняется). Если все зеркала забанены —
    пробрасываем TileBlockedError наверх (→ остановка + окно про VPN)."""
    # Провайдер требует ключ, а ключа нет → сразу понятная ошибка,
    # а не молчаливый 403 после четырёх ретраев.
    if not has_valid_key(tile_url_template):
        raise MissingApiKeyError(tile_url_template)

    base_size = tile_size_for_url(tile_url_template)
    suffix = "@2x" if retina else ""
    # Ключ кэша — от основного URL стиля, чтобы зеркала не плодили дубли.
    import hashlib
    style_hash = hashlib.md5(tile_url_template.encode()).hexdigest()[:8]
    cache_path = os.path.join(CACHE_DIR, f"{style_hash}_{z}_{x}_{y}{suffix}.png")
    if os.path.exists(cache_path):
        try:
            img = Image.open(cache_path)
            img.load()
            return img
        except Exception:
            try:
                os.remove(cache_path)
            except OSError:
                pass

    mirrors = mirrors_for_url(tile_url_template)
    mgr = get_manager()
    last_block = None
    # Внешний цикл: сначала текущее соединение (прямое), при бане всех зеркал —
    # переключаемся на следующий прокси и пробуем зеркала заново.
    while True:
        for mirror_url in mirrors:
            try:
                img = _download_tile_single(z, x, y, session, subdomain,
                                            mirror_url, retina, max_retries,
                                            base_size)
                img.save(cache_path)
                return img
            except TileBlockedError as e:
                # Это зеркало забанено на текущем соединении — следующее зеркало.
                last_block = e
                continue
        # Все зеркала забанены на текущем соединении → пробуем след. прокси.
        next_proxy = mgr.advance()
        if next_proxy is None:
            # Прокси кончились (или их нет) → останавливаемся.
            break
    raise last_block if last_block else RuntimeError(
        f"Не удалось скачать тайл {z}/{x}/{y}")


def download_fragment_tiles(x_min, x_max, y_min, y_max, zoom, retina,
                             tile_url_template, output_path, cancel_event,
                             log_queue, progress_callback, crop_center=None):
    """Качает и склеивает блок тайлов, сохраняет в output_path.

    crop_center=(lat, lon, radius_km): если задан, итог обрезается ровно по
    гео-квадрату стороной 2*radius_km с центром в (lat,lon) — метка окажется
    точно в центре PNG (обрезка склеенного, без швов). Если None — сохраняется
    весь блок целых тайлов (как раньше)."""
    base_size = tile_size_for_url(tile_url_template)
    tile_size = base_size * 2 if retina else base_size
    cols = x_max - x_min + 1
    rows = y_max - y_min + 1
    total = cols * rows
    result = Image.new("RGB", (cols * tile_size, rows * tile_size))
    session = requests.Session()
    subdomain_cycle = itertools.cycle(SUBDOMAINS)
    downloaded = 0

    try:
        for yi, y in enumerate(range(y_min, y_max + 1)):
            for xi, x in enumerate(range(x_min, x_max + 1)):
                if cancel_event.is_set():
                    return False
                try:
                    tile = download_tile(zoom, x, y, session,
                                         next(subdomain_cycle),
                                         tile_url_template, retina)
                    if tile.mode != "RGB":
                        tile = tile.convert("RGB")
                    if tile.size != (tile_size, tile_size):
                        tile = tile.resize((tile_size, tile_size), Image.LANCZOS)
                    result.paste(tile, (xi * tile_size, yi * tile_size))
                    downloaded += 1
                    if progress_callback:
                        progress_callback(downloaded, total)
                except (TileBlockedError, MissingApiKeyError):
                    # Блокировка сервера / нет ключа — останавливаем всё.
                    raise
                except Exception as e:
                    if log_queue:
                        log_queue.put(("error", f"  Ошибка тайла {x},{y}: {e}"))
    finally:
        session.close()

    # Точная обрезка по центру (метка ровно в середине PNG).
    if crop_center is not None:
        try:
            from .geo import crop_box_for_center
            lat_c, lon_c, radius_km = crop_center
            box = crop_box_for_center(lat_c, lon_c, radius_km, zoom,
                                      x_min, y_min, retina)
            if box is not None:
                left, upper, right, lower = box
                # Клампим в пределы склеенного изображения.
                left = max(0, left)
                upper = max(0, upper)
                right = min(result.width, right)
                lower = min(result.height, lower)
                if right > left and lower > upper:
                    result = result.crop((left, upper, right, lower))
        except Exception as e:
            if log_queue:
                log_queue.put(("error", f"  Обрезка не удалась: {e}"))

    result.save(output_path)
    return True


def download_fragment(bbox, zoom, retina, tile_url_template, output_path,
                      cancel_event, log_queue, progress_callback):
    x_min, x_max, y_min, y_max, _, _ = estimate_grid(bbox, zoom)
    return download_fragment_tiles(x_min, x_max, y_min, y_max, zoom, retina,
                                   tile_url_template, output_path,
                                   cancel_event, log_queue, progress_callback)


def cache_stats():
    """Возвращает (число_файлов, суммарный_размер_байт) кэша тайлов."""
    count = 0
    size = 0
    if os.path.isdir(CACHE_DIR):
        for name in os.listdir(CACHE_DIR):
            path = os.path.join(CACHE_DIR, name)
            try:
                if os.path.isfile(path):
                    count += 1
                    size += os.path.getsize(path)
            except OSError:
                pass
    return count, size


def clear_cache(older_than_days=None):
    """Удаляет тайлы из кэша.
    older_than_days=None → всё; иначе только файлы старше N дней.
    Возвращает число удалённых файлов."""
    import time
    if not os.path.isdir(CACHE_DIR):
        return 0
    removed = 0
    now = time.time()
    cutoff = None if older_than_days is None else now - older_than_days * 86400
    for name in os.listdir(CACHE_DIR):
        path = os.path.join(CACHE_DIR, name)
        try:
            if not os.path.isfile(path):
                continue
            if cutoff is None or os.path.getmtime(path) < cutoff:
                os.remove(path)
                removed += 1
        except OSError:
            pass
    return removed


def human_size(num_bytes):
    """Человекочитаемый размер: 45.2 МБ, 1.3 ГБ и т.д."""
    for unit in ("Б", "КБ", "МБ", "ГБ"):
        if num_bytes < 1024:
            return f"{num_bytes:.0f} {unit}" if unit == "Б" else f"{num_bytes:.1f} {unit}"
        num_bytes /= 1024
    return f"{num_bytes:.1f} ТБ"
