"""Шрифты, рисование подписей, оверлеи, склейка фрагментов."""

import os

from PIL import Image, ImageDraw, ImageFont

from .config import (LABEL_HALO_COLOR, LABEL_HALO_ALPHA, LABEL_SIZE_FRACTION,
                     OVERLAY_ALPHA, OVERLAY_COLOR)
from .grid import col_label, fragment_png_path


# ============ ШРИФТЫ ============

_FONT_CANDIDATES = [
    "arialbd.ttf", "Arialbd.ttf", "arial.ttf",
    "C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/arial.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/Library/Fonts/Arial Bold.ttf",
    "DejaVuSans-Bold.ttf", "DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]
_FONT_PATH_CACHE = None
_FONT_PATH_RESOLVED = False


def _resolve_font_path():
    global _FONT_PATH_CACHE, _FONT_PATH_RESOLVED
    if _FONT_PATH_RESOLVED:
        return _FONT_PATH_CACHE
    for cand in _FONT_CANDIDATES:
        try:
            ImageFont.truetype(cand, 12)
            _FONT_PATH_CACHE = cand
            break
        except Exception:
            continue
    _FONT_PATH_RESOLVED = True
    return _FONT_PATH_CACHE


def load_scaled_font(size):
    size = max(8, int(size))
    path = _resolve_font_path()
    if path:
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


# ============ РИСОВАНИЕ ============

def draw_label_centered(draw, cx, cy, label, font, color, alpha,
                        halo_color=LABEL_HALO_COLOR, halo_alpha=LABEL_HALO_ALPHA):
    bbox = draw.textbbox((0, 0), label, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    x = cx - tw / 2 - bbox[0]
    y = cy - th / 2 - bbox[1]
    if halo_alpha > 0:
        halo = (*halo_color, halo_alpha)
        for dx, dy in [(-1,-1),(0,-1),(1,-1),(-1,0),(1,0),(-1,1),(0,1),(1,1)]:
            draw.text((x + dx, y + dy), label, font=font, fill=halo)
    draw.text((x, y), label, font=font, fill=(*color, alpha))


def new_overlay_layer(size):
    return Image.new("RGBA", size, (0, 0, 0, 0))


def composite_overlay(base_rgb, overlay_rgba):
    merged = Image.alpha_composite(base_rgb.convert("RGBA"), overlay_rgba)
    return merged.convert("RGB")


# ============ СКЛЕЙКА ============

def draw_fragment_grid(canvas, centers, cols, rows, color=OVERLAY_COLOR):
    """Рисует сетку фрагментов с подписями ПОВЕРХ готовой склейки.

    Вынесено отдельно, чтобы сетку можно было включать/выключать в превью
    без пересклейки (склейка возвращает чистое изображение)."""
    img_w, img_h = canvas.size
    frag_w = img_w // max(1, cols)
    frag_h = img_h // max(1, rows)
    overlay = new_overlay_layer(canvas.size)
    draw = ImageDraw.Draw(overlay)
    font_size = max(10, int(min(frag_w, frag_h) * LABEL_SIZE_FRACTION))
    font = load_scaled_font(font_size)
    line_w = max(2, frag_w // 128)
    line_fill = (*color, OVERLAY_ALPHA)
    for c in range(1, cols):
        draw.line([(c * frag_w, 0), (c * frag_w, img_h)],
                  fill=line_fill, width=line_w)
    for r in range(1, rows):
        draw.line([(0, r * frag_h), (img_w, r * frag_h)],
                  fill=line_fill, width=line_w)
    idx = 0
    for row in range(rows):
        for col in range(cols):
            label = centers[idx][0]
            idx += 1
            draw_label_centered(draw,
                                col * frag_w + frag_w // 2,
                                row * frag_h + frag_h // 2,
                                label, font, color, OVERLAY_ALPHA)
    return composite_overlay(canvas, overlay)


def stitch_from_fragments(centers, cols, rows, output_dir, prefix, draw_overlay,
                          color=OVERLAY_COLOR, progress_cb=None):
    """Склеивает скачанные фрагменты в одну картинку.

    progress_cb(done, total, label) — необязательный колбэк прогресса,
    вызывается после обработки каждого фрагмента (для прогресс-бара в UI).
    """
    frag_w = frag_h = 512
    for i, (label, *_) in enumerate(centers):
        path = fragment_png_path(output_dir, prefix, label, col_label(i % cols))
        if os.path.exists(path):
            with Image.open(path) as sample:
                frag_w, frag_h = sample.size
            break

    canvas = Image.new("RGB", (cols * frag_w, rows * frag_h), "#cccccc")
    total = cols * rows
    idx = 0
    for row in range(rows):
        for col in range(cols):
            label = centers[idx][0]
            idx += 1
            path = fragment_png_path(output_dir, prefix, label, col_label(col))
            if os.path.exists(path):
                try:
                    with Image.open(path) as frag:
                        frag = frag.convert("RGB")
                        if frag.size != (frag_w, frag_h):
                            frag = frag.resize((frag_w, frag_h), Image.LANCZOS)
                        canvas.paste(frag, (col * frag_w, row * frag_h))
                except Exception:
                    pass
            if progress_cb:
                progress_cb(idx, total, label)

    if draw_overlay:
        canvas = draw_fragment_grid(canvas, centers, cols, rows, color)

    return canvas


# ============ КИЛОМЕТРОВАЯ СЕТКА И МЕРИДИАНЫ ============

def draw_km_grid(image, bbox, mpp, color=(0, 0, 0), alpha=100, line_width=1):
    """Рисует километровую сетку поверх изображения. Возвращает новое RGB."""
    import math
    img_w, img_h = image.size
    overlay = new_overlay_layer(image.size)
    draw = ImageDraw.Draw(overlay)
    fill = (*color, alpha)

    lat_c = (bbox["lat_north"] + bbox["lat_south"]) / 2
    cos_lat = max(0.01, math.cos(math.radians(lat_c)))

    # Шаг сетки 1 км = 1000 м. В пикселях:
    km_px = 1000.0 / mpp

    # Начало координат — нижний левый угол bbox.
    # Вертикальные линии (по долготе).
    deg_per_km_lon = 1.0 / (111.0 * cos_lat)
    west = bbox["lon_west"]
    east = bbox["lon_east"]
    first_lon = math.ceil(west / deg_per_km_lon) * deg_per_km_lon
    lon = first_lon
    while lon < east:
        x = (lon - west) / (east - west) * img_w
        draw.line([(x, 0), (x, img_h)], fill=fill, width=line_width)
        lon += deg_per_km_lon

    # Горизонтальные линии (по широте).
    deg_per_km_lat = 1.0 / 111.0
    south = bbox["lat_south"]
    north = bbox["lat_north"]
    first_lat = math.ceil(south / deg_per_km_lat) * deg_per_km_lat
    lat = first_lat
    while lat < north:
        y = (north - lat) / (north - south) * img_h
        draw.line([(0, y), (img_w, y)], fill=fill, width=line_width)
        lat += deg_per_km_lat

    return composite_overlay(image, overlay)


def draw_magnetic_meridians(image, bbox, declination_deg,
                            color=(200, 0, 0), alpha=80, line_width=1, step_km=2.0):
    """Рисует магнитные меридианы (наклонные линии под углом склонения).
    declination_deg: магнитное склонение в градусах (+ восток, - запад)."""
    import math
    if abs(declination_deg) < 0.01:
        return image  # склонение ~0, меридианы совпадают с вертикалями

    img_w, img_h = image.size
    overlay = new_overlay_layer(image.size)
    draw = ImageDraw.Draw(overlay)
    fill = (*color, alpha)

    lat_c = (bbox["lat_north"] + bbox["lat_south"]) / 2
    cos_lat = max(0.01, math.cos(math.radians(lat_c)))

    # Шаг между линиями (в пикселях), привязан к step_km.
    deg_per_km_lon = 1.0 / (111.0 * cos_lat)
    lon_span = bbox["lon_east"] - bbox["lon_west"]
    px_per_deg_lon = img_w / lon_span if lon_span > 0 else 1
    step_px = step_km * deg_per_km_lon * px_per_deg_lon

    angle_rad = math.radians(declination_deg)
    dx = math.sin(angle_rad)
    dy = -math.cos(angle_rad)

    # Длина линии — диагональ изображения.
    diag = math.hypot(img_w, img_h)
    n_lines = int(2 * diag / max(1, step_px)) + 2

    cx, cy = img_w / 2, img_h / 2
    for i in range(-n_lines // 2, n_lines // 2 + 1):
        # Смещение по перпендикуляру к направлению меридиана.
        px = math.cos(angle_rad)
        py = math.sin(angle_rad)
        ox = cx + i * step_px * px
        oy = cy + i * step_px * py
        x1 = ox - dx * diag
        y1 = oy - dy * diag
        x2 = ox + dx * diag
        y2 = oy + dy * diag
        draw.line([(x1, y1), (x2, y2)], fill=fill, width=line_width)

    return composite_overlay(image, overlay)


# ============ PDF ДЛЯ ПЕЧАТИ ============

def save_as_pdf(image, out_path, page_w_mm, page_h_mm,
                margin_mm, dpi, fit=True):
    """Сохраняет изображение в PDF с точным размером страницы и полями.

    image        — RGB-картинка карты (уже нужного разрешения).
    page_w/h_mm  — размер страницы (мм).
    margin_mm    — (top, bottom, left, right) поля в мм.
    dpi          — точек на дюйм для расчёта пикселей страницы.
    fit          — вписать карту в область печати с сохранением пропорций.
    """
    mt, mb, ml, mr = margin_mm

    # Размер страницы в пикселях при данном DPI.
    page_w_px = int(round(page_w_mm / 25.4 * dpi))
    page_h_px = int(round(page_h_mm / 25.4 * dpi))
    # Область печати (за вычетом полей).
    area_x = int(round(ml / 25.4 * dpi))
    area_y = int(round(mt / 25.4 * dpi))
    area_w = int(round((page_w_mm - ml - mr) / 25.4 * dpi))
    area_h = int(round((page_h_mm - mt - mb) / 25.4 * dpi))

    # Белый лист страницы.
    page = Image.new("RGB", (page_w_px, page_h_px), "white")

    img = image.convert("RGB")
    if fit:
        # Вписываем карту в область печати с сохранением пропорций.
        scale = min(area_w / img.width, area_h / img.height)
        new_w = max(1, int(img.width * scale))
        new_h = max(1, int(img.height * scale))
        img = img.resize((new_w, new_h), Image.LANCZOS)
        # Центрируем в области печати.
        off_x = area_x + (area_w - new_w) // 2
        off_y = area_y + (area_h - new_h) // 2
    else:
        img = img.resize((area_w, area_h), Image.LANCZOS)
        off_x, off_y = area_x, area_y

    page.paste(img, (off_x, off_y))
    page.save(out_path, "PDF", resolution=float(dpi))
