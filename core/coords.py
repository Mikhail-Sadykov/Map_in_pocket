"""Разбор и вывод координат в разных форматах.

Внутри приложения координаты всегда десятичные градусы (float), формат
касается только полей ввода.
"""

import re

DECIMAL = "dd"      # 56.83890
DEG_MIN = "dm"      # 56°50.3340' N
DEG_MIN_SEC = "dms"  # 56°50'20.04" N

# Полушарие → (это широта?, знак). Длинные русские записи — раньше коротких.
_HEMISPHERES = [
    ("С.Ш.", True, 1), ("Ю.Ш.", True, -1), ("В.Д.", False, 1), ("З.Д.", False, -1),
    ("N", True, 1), ("S", True, -1), ("E", False, 1), ("W", False, -1),
    ("С", True, 1), ("Ю", True, -1), ("В", False, 1), ("З", False, -1),
]
_HEMI_RE = re.compile("|".join(re.escape(h[0]) for h in _HEMISPHERES))

# Градусы [минуты [секунды]]. Между частями обязателен значок или пробел.
_VALUE_RE = re.compile(
    r"""^([+-])?\s*(\d+(?:\.\d*)?)
        (?:(?:\s*°\s*|\s+)(?:(\d+(?:\.\d*)?)
        (?:(?:\s*'\s*|\s+)(?:(\d+(?:\.\d*)?)\s*"?)?)?)?)?$""",
    re.VERBOSE)


def _normalize(text):
    text = text.strip().upper()
    for old, new in (("º", "°"), ("′", "'"), ("’", "'"), ("‘", "'"),
                     ("''", '"'), ("″", '"'), ("”", '"'), ("“", '"'),
                     ("−", "-")):
        text = text.replace(old, new)
    return text


def parse_coord(text, is_lat):
    """Координата в любом из форматов → десятичные градусы или None."""
    text = _normalize(text).replace(",", ".")

    sign = 1
    found = _HEMI_RE.findall(text)
    if found:
        if len(found) > 1:
            return None
        _name, hemi_is_lat, sign = next(
            h for h in _HEMISPHERES if h[0] == found[0])
        if hemi_is_lat != is_lat:
            return None                    # «E» в поле широты и т.п.
        rest = _HEMI_RE.sub("", text).strip()
        # Буква стоит только в начале или в конце.
        if not (text.startswith(found[0]) or text.endswith(found[0])):
            return None
        text = rest

    m = _VALUE_RE.match(text)
    if not m:
        return None
    minus, deg, minutes, seconds = m.groups()
    if minus and found:
        return None                        # и «-», и буква — неоднозначно
    # Дробной может быть только последняя часть.
    if (minutes is not None and "." in deg) or \
            (seconds is not None and "." in minutes):
        return None
    if float(minutes or 0) >= 60 or float(seconds or 0) >= 60:
        return None

    value = float(deg) + float(minutes or 0) / 60 + float(seconds or 0) / 3600
    if minus == "-":
        sign = -1
    if value > (90 if is_lat else 180):
        return None
    return sign * value


def format_coord(value, fmt, is_lat, precision=5):
    """Десятичные градусы → строка выбранного формата."""
    if fmt == DECIMAL:
        return f"{value:.{precision}f}"
    hemi = ("N" if value >= 0 else "S") if is_lat else \
           ("E" if value >= 0 else "W")
    # Считаем в целых долях последнего знака, чтобы не получить 60.0000'.
    if fmt == DEG_MIN:
        total = round(abs(value) * 60 * 10000)
        deg, rest = divmod(total, 60 * 10000)
        return f"{deg}°{rest / 10000:07.4f}' {hemi}"
    total = round(abs(value) * 3600 * 100)
    deg, rest = divmod(total, 3600 * 100)
    minutes, rest = divmod(rest, 60 * 100)
    return f"{deg}°{minutes:02d}'{rest / 100:05.2f}\" {hemi}"


def parse_pair(text):
    """«Широта, долгота» одной строкой (из буфера) → (lat, lon) или None."""
    norm = _normalize(text)
    # Запятая — десятичный разделитель, только если точек в строке нет.
    if "." not in norm:
        norm = re.sub(r"(?<=\d),(?=\d)", ".", norm)
    tokens = re.sub(r"[;,]", " ", norm).split()

    best = None
    for i in range(1, len(tokens)):
        left, right = " ".join(tokens[:i]), " ".join(tokens[i:])
        lat, lon = parse_coord(left, True), parse_coord(right, False)
        if lat is None or lon is None:
            continue
        # Из возможных разбиений берём то, где чисел поровну.
        balance = abs(len(re.findall(r"\d+(?:\.\d+)?", left))
                      - len(re.findall(r"\d+(?:\.\d+)?", right)))
        if best is None or balance < best[0]:
            best = (balance, lat, lon)
    if best:
        # Неравные части («56 50 20 60») — это не пара координат.
        return (best[1], best[2]) if best[0] == 0 else None

    # Обычные десятичные числа с посторонним текстом («Широта: 56.8 …»).
    if re.search(r"[°'\"]", norm):
        return None
    nums = re.findall(r"[-+]?\d+(?:\.\d+)?", norm)
    if len(nums) != 2:
        return None
    lat, lon = float(nums[0]), float(nums[1])
    if abs(lat) > 90 or abs(lon) > 180:
        return None
    return lat, lon
