"""Шахматная нумерация фрагментов, пути файлов, построение сетки."""

import math
import os

from .geo import bbox_from_center, deg2tile, meters_per_pixel, tile_size_m


def col_label(n):
    """Метка столбца: 0→A, 1→B, ..., 25→Z, 26→AA, 27→AB, ..."""
    result = ""
    while True:
        result = chr(65 + n % 26) + result
        n = n // 26 - 1
        if n < 0:
            break
    return result


def row_label(n):
    """Метка строки: 0→1, 1→2, 2→3, ..."""
    return str(n + 1)


def fragment_label(row, col):
    """Полная метка фрагмента: A1, B2, ... (столбец буквой, строка цифрой)."""
    return col_label(col) + row_label(row)


def fragment_folder_name(col_letter):
    return f"Fragment {col_letter}"


def fragment_png_path(output_dir, prefix, label, col_letter):
    folder = fragment_folder_name(col_letter)
    return os.path.join(output_dir, folder, f"{prefix}{label}.png")


def frag_tile_count(frag_radius_km, zoom, lat_deg):
    frag_size_m = frag_radius_km * 2 * 1000
    tiles = frag_size_m / tile_size_m(zoom, lat_deg)
    return max(1, round(tiles))


def city_tile_bounds(city_lat, city_lon, city_radius_km, zoom):
    bbox = bbox_from_center(city_lat, city_lon, city_radius_km)
    x_min, y_min = deg2tile(bbox["lat_north"], bbox["lon_west"], zoom)
    x_max, y_max = deg2tile(bbox["lat_south"], bbox["lon_east"], zoom)
    x_min, x_max = min(x_min, x_max), max(x_min, x_max)
    y_min, y_max = min(y_min, y_max), max(y_min, y_max)

    # Выравниваем область в КВАДРАТ по числу тайлов.
    # Из-за проекции Меркатора квадрат в км даёт разное число тайлов
    # по осям X и Y — берём большую сторону и расширяем меньшую симметрично.
    span_x = x_max - x_min
    span_y = y_max - y_min
    side = max(span_x, span_y)
    # Центрируем расширение.
    if span_x < side:
        extra = side - span_x
        x_min -= extra // 2
        x_max += extra - extra // 2
    if span_y < side:
        extra = side - span_y
        y_min -= extra // 2
        y_max += extra - extra // 2

    return x_min, x_max, y_min, y_max


def grid_center_deg(centers, zoom):
    """Геометрический центр построенной сетки → (lat, lon).

    Нужна, чтобы «притянуть» метку ровно в середину сетки: сетка состоит
    из целых тайлов, поэтому произвольная точка почти никогда не совпадает
    с её центром (остаточный сдвиг — до половины тайла)."""
    from .geo import tile2deg

    if not centers:
        return None
    xs = [c[1] for c in centers] + [c[2] for c in centers]
    ys = [c[3] for c in centers] + [c[4] for c in centers]
    # +1, потому что x_max/y_max — индекс ПОСЛЕДНЕГО тайла (границы включительно).
    mid_x = (min(xs) + max(xs) + 1) / 2.0
    mid_y = (min(ys) + max(ys) + 1) / 2.0
    return tile2deg(mid_x, mid_y, zoom)


def build_grid_centers(city_lat, city_lon, city_radius_km, frag_radius_km, zoom):
    """Строит сетку фрагментов, ЦЕНТРИРОВАННУЮ по метке (city_lat, city_lon).

    Раньше сетка росла от угла области: число фрагментов округлялось вверх
    (ceil), и лишний столбец/строка добавлялись только с одной стороны —
    центр сетки уезжал от метки. Теперь сетка строится симметрично вокруг
    центрального тайла, поэтому метка всегда в середине.
    """
    from .geo import deg2tile_frac

    tiles_per_frag = frag_tile_count(frag_radius_km, zoom, city_lat)

    # Сколько фрагментов нужно, чтобы покрыть область (по каждой оси).
    gx_min, gx_max, gy_min, gy_max = city_tile_bounds(
        city_lat, city_lon, city_radius_km, zoom)
    total_x = gx_max - gx_min + 1
    total_y = gy_max - gy_min + 1
    cols = max(1, math.ceil(total_x / tiles_per_frag))
    rows = max(1, math.ceil(total_y / tiles_per_frag))

    # Полный размер сетки в тайлах.
    span_x = cols * tiles_per_frag
    span_y = rows * tiles_per_frag

    # Центрируем сетку по метке: дробная позиция центра в тайлах.
    cx, cy = deg2tile_frac(city_lat, city_lon, zoom)
    x_start0 = int(round(cx - span_x / 2.0))
    y_start0 = int(round(cy - span_y / 2.0))

    centers = []
    for row in range(rows):
        for col in range(cols):
            x_start = x_start0 + col * tiles_per_frag
            x_end   = x_start + tiles_per_frag - 1
            y_start = y_start0 + row * tiles_per_frag
            y_end   = y_start + tiles_per_frag - 1
            centers.append((fragment_label(row, col), x_start, x_end, y_start, y_end))
    return centers, cols, rows, tiles_per_frag
