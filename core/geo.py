"""Географические вычисления: тайлы, bbox, масштаб, геокодинг."""

import math

import requests

from .config import (BROWSER_HEADERS, EARTH_CIRCUMFERENCE_M, MERCATOR_LAT_LIMIT,
                     DEFAULT_DPI, APP_NAME, APP_VERSION, APP_CONTACT)


def bbox_from_center(lat, lon, radius_km):
    delta_lat = radius_km / 111.0
    cos_lat = max(0.01, math.cos(math.radians(lat)))
    delta_lon = radius_km / (111.0 * cos_lat)
    return {
        "lat_north": lat + delta_lat,
        "lat_south": lat - delta_lat,
        "lon_west":  lon - delta_lon,
        "lon_east":  lon + delta_lon,
    }


def deg2tile(lat_deg, lon_deg, zoom):
    lat_deg = max(-MERCATOR_LAT_LIMIT, min(MERCATOR_LAT_LIMIT, lat_deg))
    lat_rad = math.radians(lat_deg)
    n = 2.0 ** zoom
    x = int((lon_deg + 180.0) / 360.0 * n)
    y = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    max_idx = int(n) - 1
    return max(0, min(max_idx, x)), max(0, min(max_idx, y))


def deg2tile_frac(lat_deg, lon_deg, zoom):
    lat_deg = max(-MERCATOR_LAT_LIMIT, min(MERCATOR_LAT_LIMIT, lat_deg))
    lat_rad = math.radians(lat_deg)
    n = 2.0 ** zoom
    x = (lon_deg + 180.0) / 360.0 * n
    y = (1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n
    return x, y


def tile2deg(x, y, zoom):
    n = 2.0 ** zoom
    lon_deg = x / n * 360.0 - 180.0
    lat_rad = math.atan(math.sinh(math.pi * (1 - 2 * y / n)))
    return math.degrees(lat_rad), lon_deg


def estimate_grid(bbox, zoom):
    x_min, y_min = deg2tile(bbox["lat_north"], bbox["lon_west"], zoom)
    x_max, y_max = deg2tile(bbox["lat_south"], bbox["lon_east"], zoom)
    x_min, x_max = min(x_min, x_max), max(x_min, x_max)
    y_min, y_max = min(y_min, y_max), max(y_min, y_max)
    return x_min, x_max, y_min, y_max, x_max - x_min + 1, y_max - y_min + 1


def snapped_bbox(bbox, zoom):
    """Границы области, ВЫРОВНЕННЫЕ по краям крайних тайлов на данном зуме.

    Скачивание всегда идёт целыми тайлами, поэтому реальная сохранённая
    область — это прямоугольник от левого-верхнего угла первого тайла до
    правого-нижнего угла последнего. Эта функция возвращает именно его,
    чтобы рамка предпросмотра точно совпадала с тем, что скачается.
    Возвращает dict с теми же ключами, что bbox_from_center."""
    x_min, x_max, y_min, y_max, _, _ = estimate_grid(bbox, zoom)
    # Углы тайлов: (x_min, y_min) — северо-запад; (x_max+1, y_max+1) — юго-восток.
    lat_north, lon_west = tile2deg(x_min, y_min, zoom)
    lat_south, lon_east = tile2deg(x_max + 1, y_max + 1, zoom)
    return {
        "lat_north": lat_north,
        "lat_south": lat_south,
        "lon_west": lon_west,
        "lon_east": lon_east,
    }


def centered_grid(lat, lon, radius_km, zoom):
    """Симметричная сетка тайлов ВОКРУГ ЦЕНТРА — метка ровно в середине.

    В отличие от bbox→estimate_grid (который округляет гео-квадрат и даёт
    несимметричный сдвиг), здесь центральный тайл берётся по координатам
    метки, а затем отступаем ОДИНАКОВОЕ число тайлов во все стороны.
    Так центр области всегда совпадает с меткой.

    Возвращает (x_min, x_max, y_min, y_max, cols, rows, snapped_bbox_dict)."""
    # Дробный тайл центра (позиция метки в тайловых координатах).
    cx, cy = deg2tile_frac(lat, lon, zoom)
    # Радиус в тайлах: полусторона области / размер тайла.
    tsize_m = tile_size_m(zoom, lat)
    r_tiles = max(0, int(math.ceil(radius_km * 1000.0 / tsize_m - 0.5)))
    cols_rows = 2 * r_tiles + 1          # число тайлов по стороне (нечётное)
    # Ставим блок так, чтобы его геометрический центр (x_min + cols/2) был
    # максимально близко к дробному центру метки cx. Это минимизирует перекос
    # (идеальный ноль недостижим — тайлы дискретны, но перекос < 0.5 тайла).
    x_min = int(round(cx - cols_rows / 2.0))
    y_min = int(round(cy - cols_rows / 2.0))
    x_max = x_min + cols_rows - 1
    y_max = y_min + cols_rows - 1
    # Клампим в допустимый диапазон.
    n = int(2.0 ** zoom) - 1
    x_min = max(0, x_min); y_min = max(0, y_min)
    x_max = min(n, x_max); y_max = min(n, y_max)
    cols = x_max - x_min + 1
    rows = y_max - y_min + 1
    # Границы по краям крайних тайлов — для рамки предпросмотра.
    lat_north, lon_west = tile2deg(x_min, y_min, zoom)
    lat_south, lon_east = tile2deg(x_max + 1, y_max + 1, zoom)
    sbbox = {
        "lat_north": lat_north,
        "lat_south": lat_south,
        "lon_west": lon_west,
        "lon_east": lon_east,
    }
    return x_min, x_max, y_min, y_max, cols, rows, sbbox


def crop_box_for_center(lat, lon, radius_km, zoom, x_min, y_min, retina=False):
    """Пиксельный прямоугольник обрезки склеенного блока тайлов так, чтобы
    итог был точным гео-квадратом стороной 2*radius_km с центром в (lat,lon).

    x_min,y_min — индексы левого-верхнего тайла блока (из centered_grid).
    Возвращает (left, upper, right, lower) в пикселях для PIL.Image.crop,
    или None, если обрезка не нужна/невозможна.
    """
    tile_px = 512 if retina else 256
    # Дробная позиция центра в тайлах → в пикселях блока.
    cx, cy = deg2tile_frac(lat, lon, zoom)
    center_px_x = (cx - x_min) * tile_px
    center_px_y = (cy - y_min) * tile_px
    # Полусторона области в пикселях. Берём метры → пиксели по mpp на широте.
    mpp = meters_per_pixel(zoom, lat, retina)
    if mpp <= 0:
        return None
    half_px = (radius_km * 1000.0) / mpp
    left = int(round(center_px_x - half_px))
    upper = int(round(center_px_y - half_px))
    right = int(round(center_px_x + half_px))
    lower = int(round(center_px_y + half_px))
    return left, upper, right, lower


def meters_per_pixel(zoom, lat_deg, retina=False, tile_px=256):
    """Метров на пиксель на данном зуме и широте.

    tile_px — «родной» размер тайла провайдера. У большинства 256, у MapTiler
    512: тайл покрывает ту же территорию, но пикселей вдвое больше, значит
    метров на пиксель вдвое меньше. Без этого параметра масштаб печати и
    обрезка для MapTiler ошибались бы ровно в 2 раза."""
    base = (EARTH_CIRCUMFERENCE_M * math.cos(math.radians(lat_deg))
            / (tile_px * (2 ** zoom)))
    return base / 2 if retina else base


def tile_size_m(zoom, lat_deg):
    return meters_per_pixel(zoom, lat_deg) * 256


def print_scale(zoom, lat_deg, dpi, retina=False):
    """Масштаб при печати: 1:N. Возвращает N."""
    return meters_per_pixel(zoom, lat_deg, retina) * dpi / 0.0254


def zoom_for_scale(scale, lat_deg, dpi, retina=False):
    """Ближайший zoom для желаемого масштаба 1:scale при данном DPI."""
    best_z, best_diff = 10, float("inf")
    for z in range(1, 21):
        diff = abs(print_scale(z, lat_deg, dpi, retina) - scale)
        if diff < best_diff:
            best_diff = diff
            best_z = z
    return best_z


def scale_m_for_zoom(zoom, lat_deg, dpi, retina=False):
    """Обратная задача: сколько МЕТРОВ ложится в 1 СМ бумаги при данном зуме.

    Зум задаёт разрешение (м/пиксель), DPI — сколько пикселей в дюйме.
    В 1 см бумаги умещается dpi/2.54 пикселей, значит:
        метров_в_1см = м_на_пиксель × (dpi / 2.54)
    """
    mpp = meters_per_pixel(zoom, lat_deg, retina)
    px_per_cm = dpi / 2.54
    return mpp * px_per_cm


def geocode_place(query, limit=8):
    """Поиск места по названию через Nominatim.

    User-Agent ОБЯЗАН быть честным: Usage Policy требует название приложения,
    версию и реальный контакт. Подделка под браузер — прямое нарушение правил
    и причина бана по IP."""
    url = "https://nominatim.openstreetmap.org/search"
    params = {
        "q": query,
        "format": "json",
        "limit": limit,
        "addressdetails": 1,
        "accept-language": "ru",   # названия по-русски, а не транслитом
    }
    headers = {
        "User-Agent": f"{APP_NAME}/{APP_VERSION} ({APP_CONTACT})",
        "Accept-Language": "ru,en;q=0.9",
    }
    resp = requests.get(url, params=params, headers=headers, timeout=15)
    resp.raise_for_status()
    return resp.json()


def reverse_geocode(lat, lon):
    """Название населённого пункта по координатам (Nominatim).
    Пустая строка — рядом нет ничего с названием (например, открытое море)."""
    url = "https://nominatim.openstreetmap.org/reverse"
    params = {
        "lat": lat,
        "lon": lon,
        "format": "json",
        "zoom": 14,                # уровень посёлка/района, без домов
        "addressdetails": 1,
        "accept-language": "ru",
    }
    headers = {
        "User-Agent": f"{APP_NAME}/{APP_VERSION} ({APP_CONTACT})",
        "Accept-Language": "ru,en;q=0.9",
    }
    resp = requests.get(url, params=params, headers=headers, timeout=15)
    resp.raise_for_status()
    return settlement_name(resp.json())


def settlement_name(data):
    """«Населённый пункт, регион, страна» из ответа Nominatim reverse.
    Вне населённых пунктов вместо первого — район."""
    address = data.get("address") or {}
    place = next((address[k] for k in ("city", "town", "village", "hamlet",
                                        "municipality", "county")
                  if address.get(k)), "")
    parts = []
    for part in (place, address.get("state"), address.get("country")):
        if part and part not in parts:
            parts.append(part)
    return ", ".join(parts)
