"""Константы, настройки UI, провайдеры карт."""

import math
import os
import sys

# --- Идентификация приложения ---
# OSM Tile Usage Policy (https://operations.osmfoundation.org/policies/tiles/)
# требует ЧЕСТНЫЙ идентифицирующий User-Agent: название приложения, версия и
# РЕАЛЬНЫЙ способ связи (email или ссылка). Поддельный браузерный UA и
# плейсхолдерный контакт = причина бана. Впишите свой настоящий контакт ниже.
APP_NAME    = "MIP"                  # Map in Pocket
APP_VERSION = "1.1.0"
APP_TITLE   = "MIP — Map in Pocket"

# Контакты для обратной связи.
FEEDBACK_EMAIL    = "sadykov.michael.albertovich@yandex.ru"
FEEDBACK_TELEGRAM = "@radioactive_kaktus"
APP_CONTACT = "sadykov.michael.albertovich@yandex.ru"  # идентификация в User-Agent (OSM Tile Policy)
IDEAS_TELEGRAM = "https://t.me/Ideas_for_MIP"  # группа для идей и предложений

# Репозиторий проекта.
GITHUB_REPO     = "https://github.com/Mikhail-Sadykov/Map_in_pocket"
GITHUB_ISSUES   = f"{GITHUB_REPO}/issues/new"
GITHUB_RELEASES = f"{GITHUB_REPO}/releases"

# Заголовки для запросов тайлов и геокодинга.
#
# ЧЕСТНАЯ идентификация — требование OSM Tile Usage Policy:
# https://operations.osmfoundation.org/policies/tiles/
#
# Раньше здесь была подделка под Chrome + Referer на openstreetmap.fr. Это две
# ошибки сразу:
#   • браузерный UA — прямое нарушение политики, за него банят;
#   • чужой Referer уходил В КАЖДЫЙ запрос, включая tile.openstreetmap.org —
#     со стороны OSM это выглядит как сторонний сайт, ворующий их тайлы
#     (типовой сценарий, который они режут).
# Симптом — тайлы, не грузящиеся ни напрямую, ни через прокси/VPN.
#
# Имя приложения, версия и рабочий контакт — этого достаточно и это законно.
BROWSER_HEADERS = {
    "User-Agent": f"{APP_NAME}/{APP_VERSION} ({APP_CONTACT})",
    "Accept": "image/png,image/jpeg,image/*;q=0.8,*/*;q=0.5",
    "Accept-Language": "ru,en;q=0.9",
    "Connection": "keep-alive",
}

# Формат: ключ → (Название в UI, URL-шаблон, поддержка retina @2x)
# Шаблон может содержать {key} — реальный API-ключ подставляется функцией
# resolve_url() непосредственно перед сетевым запросом (см. ниже).
PROVIDERS = {
    # ── Без ключа ──
    "osm_orig": ("OSM Orig (стандартный стиль)",
                 "https://tile.openstreetmap.org/{z}/{x}/{y}.png", False),

    "osm_de":   ("OSM Deutschland (подробный)",
                 "https://tile.openstreetmap.de/{z}/{x}/{y}.png", False),
    "osmfr":    ("OSM France (яркий)",
                 "https://{s}.tile.openstreetmap.fr/osmfr/{z}/{x}/{y}.png", False),
    "hot":      ("OSM HOT (гуманитарный)",
                 "https://{s}.tile.openstreetmap.fr/hot/{z}/{x}/{y}.png", False),
    "cyclosm":  ("CyclOSM (велосипедный)",
                 "https://{s}.tile-cyclosm.openstreetmap.fr/cyclosm/{z}/{x}/{y}.png", False),
    "topo":     ("OpenTopoMap (топография)",
                 "https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png", False),
    # ── Нужен ключ (бесплатный тариф); без ключа стиль скрыт ──
    "tf_outdoors":  ("Thunderforest Outdoors (туризм)",
                     "https://{s}.tile.thunderforest.com/outdoors/{z}/{x}/{y}.png?apikey={key}", False),
    # MapTiler отдаёт тайлы 512×512 (см. TILE_SIZES).
    "mt_satellite": ("MapTiler Satellite (спутник)",
                     "https://api.maptiler.com/tiles/satellite-v2/{z}/{x}/{y}.jpg?key={key}", False),
}

SUBDOMAINS = ["a", "b", "c"]

# --- Провайдеры с API-ключом ---
# Ключи лежат в core/secrets.py — он в .gitignore и в репозиторий НЕ попадает.
# Шаблон для новых разработчиков: core/secrets.example.py.
#
# Без ключей стили MapTiler и Thunderforest просто не показываются в списке
# (см. available_providers) — остальные 6 работают без регистрации.
#
# ВНИМАНИЕ: ключ, вшитый в собранный .exe, извлекается тривиально (strings).
# Ограничьте суточный лимит в кабинете провайдера.
try:
    from .secrets import API_KEYS as DEFAULT_API_KEYS
except ImportError:
    # secrets.py отсутствует (свежий клон репозитория) — работаем без платных
    # стилей. Это нормальный сценарий, а не ошибка.
    DEFAULT_API_KEYS = {"maptiler": "", "thunderforest": ""}

# Прокси по умолчанию — пока пользователь не сохранил свой список. Лежит в
# secrets.py, потому что в адресе есть логин и пароль.
try:
    from .secrets import DEFAULT_PROXY
except ImportError:
    DEFAULT_PROXY = ""

# Какому провайдеру какой сервис-ключ нужен.
PROVIDER_KEY_SERVICE = {
    "mt_streets":    "maptiler",
    "mt_outdoor":    "maptiler",
    "mt_satellite":  "maptiler",
    "tf_landscape":  "thunderforest",
    "tf_outdoors":   "thunderforest",
    "tf_cycle":      "thunderforest",
}

# Размер тайла провайдера (px). По умолчанию 256.
# MapTiler отдаёт 512×512 — без этого _is_block_tile() примет нормальные тайлы
# за заглушку бана (проверка размера), а Leaflet отрисует их не в том зуме.
TILE_SIZES = {
    "mt_streets":   512,
    "mt_outdoor":   512,
    "mt_satellite": 512,
}


def api_key(service):
    """Ключ сервиса: пользовательский из QSettings, иначе — по умолчанию."""
    try:
        from PySide6.QtCore import QSettings
        val = QSettings().value(f"apikey/{service}", "", type=str)
        if val and val.strip():
            return val.strip()
    except Exception:
        pass
    return DEFAULT_API_KEYS.get(service, "")


def _service_for_url(url_template):
    """Какой сервис-ключ нужен этому URL-шаблону (или None)."""
    for provider_key, service in PROVIDER_KEY_SERVICE.items():
        tmpl = PROVIDERS.get(provider_key, (None, None, None))[1]
        if tmpl == url_template:
            return service
    return None


def resolve_url(url_template):
    """Подставляет реальный API-ключ вместо {key} в URL-шаблон.

    ВАЖНО: вызывать непосредственно перед сетевым запросом, а НЕ раньше.
    Ключ кэша тайлов считается от шаблона С {key} — иначе смена API-ключа
    инвалидировала бы весь накопленный кэш."""
    if "{key}" not in url_template:
        return url_template
    service = _service_for_url(url_template)
    if not service:
        return url_template
    return url_template.replace("{key}", api_key(service))


def needs_api_key(url_template):
    """Требует ли шаблон API-ключ."""
    return "{key}" in url_template


def has_valid_key(url_template):
    """Есть ли непустой ключ для этого шаблона.

    Для провайдеров без ключа — всегда True.

    Проверяем именно НЕПУСТОТУ ключа, а не отсутствие плейсхолдера в
    resolve_url(): при пустом ключе replace() подставит "" и даст URL вида
    `...?key=` — плейсхолдера в нём уже нет, но и ключа тоже. Такая проверка
    пропускала бы недоступные стили в список."""
    if not needs_api_key(url_template):
        return True
    service = _service_for_url(url_template)
    if not service:
        return False
    return bool(api_key(service))


def tile_size_for_url(url_template):
    """Размер тайла (px) по URL-шаблону. По умолчанию 256."""
    for key, val in PROVIDERS.items():
        if val[1] == url_template:
            return TILE_SIZES.get(key, 256)
    return 256


def available_providers():
    """Провайдеры, доступные при текущих ключах.

    Стили без валидного ключа отсеиваются: показывать их в списке бессмысленно —
    превью будет серым (403 на каждый тайл), а скачивание упадёт с
    MissingApiKeyError. Бесплатные стили есть всегда, поэтому пустым результат
    не бывает."""
    return {k: v for k, v in PROVIDERS.items() if has_valid_key(v[1])}


# --- Пользовательские стили ---
# Добавляются кнопкой «+» рядом со списком стилей, хранятся в QSettings
# (JSON-список {key, name, url}) и дописываются в конец PROVIDERS. Порядок
# стабилен — сохранённые индексы стиля на вкладках не съезжают.
CUSTOM_STYLES_SETTING = "styles/custom"
CUSTOM_KEY_PREFIX = "custom_"

# Копирайт пользовательских стилей: ключ → строка для подписи на карте.
CUSTOM_ATTRIBUTIONS = {}

# Готовые стили для окна добавления: (название, URL-шаблон, копирайт).
# Stamen Toner — чёрно-белые стили из https://wiki.openstreetmap.org/wiki/OSM_on_Paper;
# сейчас их раздаёт Stadia Maps, нужен бесплатный ключ (stadiamaps.com) —
# {key} в шаблоне заменяется введённым ключом при добавлении.
# Соблюдайте правила использования сервиса (без массового скачивания).
STYLE_PRESETS = [
    ("Stamen Toner (ч/б, для печати)",
     "https://tiles.stadiamaps.com/tiles/stamen_toner/{z}/{x}/{y}.png?api_key={key}",
     "© Stadia Maps © Stamen Design © OpenStreetMap"),
    ("Stamen Toner Lite (светлый ч/б)",
     "https://tiles.stadiamaps.com/tiles/stamen_toner_lite/{z}/{x}/{y}.png?api_key={key}",
     "© Stadia Maps © Stamen Design © OpenStreetMap"),
    ("Stamen Toner Lines (только линии)",
     "https://tiles.stadiamaps.com/tiles/stamen_toner_lines/{z}/{x}/{y}.png?api_key={key}",
     "© Stadia Maps © Stamen Design © OpenStreetMap"),
]


def _read_custom_styles():
    import json
    from PySide6.QtCore import QSettings
    raw = QSettings().value(CUSTOM_STYLES_SETTING, "", type=str)
    try:
        items = json.loads(raw) if raw else []
    except ValueError:
        return []
    return [i for i in items if isinstance(i, dict)
            and i.get("key") and i.get("name") and i.get("url")]


def load_custom_providers():
    """Подмешивает сохранённые пользовательские стили в PROVIDERS.

    Вызывать после QApplication.setOrganizationName() (иначе QSettings
    читает не тот файл) и до создания вкладок."""
    for item in _read_custom_styles():
        PROVIDERS[item["key"]] = (item["name"], item["url"], False)
        if item.get("attribution"):
            CUSTOM_ATTRIBUTIONS[item["key"]] = item["attribution"]


def mask_tile_url(url):
    """Адрес конкретного тайла → URL-шаблон.

    Пользователь копирует из браузера (F12 → Network) адрес вида
    .../14/5655/8547.png — последние три числа пути заменяются на {z}/{x}/{y}.
    У ArcGIS (/MapServer/tile/) порядок обратный: {z}/{y}/{x}. Поддомен
    a/b/c (a.tile..., tile-b...) → {s}. Готовый шаблон возвращается как есть."""
    import re
    if "{z}" in url:
        return url
    path, sep, query = url.partition("?")
    order = ("{z}", "{y}", "{x}") if "/MapServer/tile/" in path else ("{z}", "{x}", "{y}")
    # Три числовых сегмента подряд в конце пути; у последнего может быть
    # расширение (.png). Суффикс @2x отбрасываем: свои стили — 256 px.
    m = re.search(r"/(\d{1,2})/(\d+)/(\d+)(?:@\dx)?(\.\w+)?$", path)
    if m:
        path = (path[:m.start()] + "/" + "/".join(order) + (m.group(4) or ""))
    elif query:
        # Координаты в параметрах: ?x=…&y=…&z=…
        query = re.sub(r"(?<![\w])([xyz])=\d+", r"\1={\1}", query)
    # Поддомен-шард: https://a.host…, https://tile-b.host…
    path = re.sub(r"^(https?://(?:[\w-]*-)?)[abc]\.", r"\1{s}.", path)
    return path + sep + query


def update_custom_provider(key, name, url):
    """Меняет название и адрес пользовательского стиля (копирайт остаётся)."""
    import json
    from PySide6.QtCore import QSettings
    items = _read_custom_styles()
    for item in items:
        if item["key"] == key:
            item["name"], item["url"] = name, url
    QSettings().setValue(CUSTOM_STYLES_SETTING,
                         json.dumps(items, ensure_ascii=False))
    PROVIDERS[key] = (name, url, False)


def is_custom_provider(key):
    return key.startswith(CUSTOM_KEY_PREFIX)


def remove_custom_provider(key):
    """Удаляет пользовательский стиль из настроек и PROVIDERS."""
    import json
    from PySide6.QtCore import QSettings
    items = [i for i in _read_custom_styles() if i["key"] != key]
    QSettings().setValue(CUSTOM_STYLES_SETTING,
                         json.dumps(items, ensure_ascii=False))
    PROVIDERS.pop(key, None)
    CUSTOM_ATTRIBUTIONS.pop(key, None)


def validate_tile_url(url, exclude_key=None):
    """Текст ошибки для URL-шаблона тайлов или None, если шаблон годный.
    exclude_key — редактируемый стиль: его собственный адрес не дубликат."""
    if not url.startswith(("http://", "https://")):
        return "Адрес должен начинаться с http:// или https://"
    missing = [p for p in ("{z}", "{x}", "{y}") if p not in url]
    if missing:
        return "В адресе нет " + ", ".join(missing)
    if "{key}" in url:
        # {key} резолвится только для встроенных сервисов (PROVIDER_KEY_SERVICE).
        return "Вставьте API-ключ прямо в адрес вместо {key}"
    if any(v[1] == url for k, v in PROVIDERS.items() if k != exclude_key):
        return "Стиль с таким адресом уже есть в списке"
    return None


def add_custom_provider(name, url, attribution=None):
    """Сохраняет новый стиль и регистрирует его в PROVIDERS. Возвращает ключ."""
    import json
    from PySide6.QtCore import QSettings
    items = _read_custom_styles()
    n = 1
    while f"{CUSTOM_KEY_PREFIX}{n}" in PROVIDERS:
        n += 1
    key = f"{CUSTOM_KEY_PREFIX}{n}"
    item = {"key": key, "name": name, "url": url}
    if attribution:
        item["attribution"] = attribution
        CUSTOM_ATTRIBUTIONS[key] = attribution
    items.append(item)
    QSettings().setValue(CUSTOM_STYLES_SETTING,
                         json.dumps(items, ensure_ascii=False))
    PROVIDERS[key] = (name, url, False)
    return key

# --- Зеркала провайдеров ---
# При бане (403 или заглушка-403) download.py пробует следующий URL из этого
# списка ДЛЯ ТОГО ЖЕ стиля — меняется только хост, рендер карты не меняется.
# Первым идёт основной URL (тот же, что в PROVIDERS), дальше — запасные зеркала.
# Впишите свои зеркала при необходимости; для стилей без зеркал список из
# одного URL — тогда переключаться не на что, сработает обычная остановка.
PROVIDER_MIRRORS = {
    "osm_orig": [
        "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
        "https://a.tile.openstreetmap.org/{z}/{x}/{y}.png",
        "https://b.tile.openstreetmap.org/{z}/{x}/{y}.png",
        "https://c.tile.openstreetmap.org/{z}/{x}/{y}.png",
    ],

    # ─────────────────────────────────────────────────────────────────────
    # ВРЕМЕННО ОТКЛЮЧЕНО вместе с соответствующими стилями в PROVIDERS.
    # Французские хосты (openstreetmap.fr) убраны: не отвечают ни напрямую,
    # ни через прокси/VPN.
    # ─────────────────────────────────────────────────────────────────────
    # "voyager": [
    #     "https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}.png",
    # ],
    # "positron": [
    #     "https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png",
    # ],
    # "dark": [
    #     "https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}.png",
    # ],
    # "topo": [
    #     "https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png",
    # ],
    # ── Платные провайдеры: зеркал нет, единственный официальный хост ──
    # "mt_streets": [
    #     "https://api.maptiler.com/maps/streets-v2/{z}/{x}/{y}.png?key={key}",
    # ],
    # "mt_outdoor": [
    #     "https://api.maptiler.com/maps/outdoor-v2/{z}/{x}/{y}.png?key={key}",
    # ],
    # "mt_satellite": [
    #     "https://api.maptiler.com/tiles/satellite-v2/{z}/{x}/{y}.jpg?key={key}",
    # ],
    # "tf_landscape": [
    #     "https://{s}.tile.thunderforest.com/landscape/{z}/{x}/{y}.png?apikey={key}",
    # ],
    # "tf_outdoors": [
    #     "https://{s}.tile.thunderforest.com/outdoors/{z}/{x}/{y}.png?apikey={key}",
    # ],
    # "tf_cycle": [
    #     "https://{s}.tile.thunderforest.com/cycle/{z}/{x}/{y}.png?apikey={key}",
    # ],
}


def mirrors_for_url(tile_url_template):
    """По основному URL стиля возвращает список зеркал (включая сам URL).
    Если стиль не найден в PROVIDER_MIRRORS — возвращает список из одного URL."""
    for urls in PROVIDER_MIRRORS.values():
        if urls and urls[0] == tile_url_template:
            return list(urls)
    return [tile_url_template]

DELAY      = 1.2   # средняя пауза между запросами тайлов, с (см. download._throttle)

# --- Пути хранения ---
# ВАЖНО: в собранном виде (PyInstaller) приложение живёт в Program Files,
# куда Windows запрещает запись. Поэтому результаты и кэш кладём в
# пользовательские папки. При запуске из исходников — рядом с кодом
# (удобно для разработки).
_FROZEN = getattr(sys, "frozen", False)

def _desktop_dir():
    """Путь к рабочему столу.

    Через WinAPI, а не «~/Desktop»: рабочий стол может быть перенесён
    (OneDrive, другой диск), и жёсткий путь тогда указал бы не туда."""
    if os.name == "nt":
        try:
            import ctypes
            import ctypes.wintypes
            CSIDL_DESKTOP = 0x0000
            buf = ctypes.create_unicode_buffer(ctypes.wintypes.MAX_PATH)
            ctypes.windll.shell32.SHGetFolderPathW(
                None, CSIDL_DESKTOP, None, 0, buf)
            if buf.value and os.path.isdir(buf.value):
                return buf.value
        except Exception:
            pass
    return os.path.join(os.path.expanduser("~"), "Desktop")


if _FROZEN:
    # Результаты — в папку MIP на РАБОЧЕМ СТОЛЕ (пользователь сразу их видит).
    # Кэш — в LOCALAPPDATA (служебные данные, глаза не мозолят).
    _BASE_DIR = os.path.join(_desktop_dir(), APP_NAME)
    _CACHE_BASE = os.environ.get(
        "LOCALAPPDATA", os.path.join(os.path.expanduser("~"), ".cache"))
    CACHE_DIR = os.path.join(_CACHE_BASE, APP_NAME, "cache")
else:
    # Базовая папка = родитель пакета osm_app (т.е. корень mapp/).
    _BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    CACHE_DIR = os.path.join(_BASE_DIR, "cache")

# Раздельные папки результатов по вкладкам.
OUTPUT_DIR       = os.path.join(_BASE_DIR, "results")
OUTPUT_FULLMAP   = os.path.join(OUTPUT_DIR, "fullmap")    # вкладка 2
OUTPUT_PRINT     = os.path.join(OUTPUT_DIR, "print")      # вкладка 3
OUTPUT_FRAGMENTS = os.path.join(OUTPUT_DIR, "fragments")  # вкладка 4
OUTPUT_OVERVIEW  = os.path.join(OUTPUT_DIR, "overview")   # вкладка 5


def resource_path(rel):
    """Путь к ресурсу (иконки, style.qss, map.html), который работает
    и в исходниках, и в собранном .exe (PyInstaller распаковывает во
    временную папку sys._MEIPASS)."""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return os.path.join(base, rel)
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(root, rel)


def ensure_dirs():
    """Создаёт все папки хранения, если их нет."""
    for d in (CACHE_DIR, OUTPUT_FULLMAP, OUTPUT_PRINT,
              OUTPUT_FRAGMENTS, OUTPUT_OVERVIEW):
        os.makedirs(d, exist_ok=True)

EARTH_CIRCUMFERENCE_M = 2 * math.pi * 6378137
MERCATOR_LAT_LIMIT = 85.05112878

# --- Стиль сетки/подписей ---
OVERLAY_COLOR = (0, 90, 200)
OVERLAY_ALPHA = 191
LABEL_SIZE_FRACTION = 0.10
LABEL_HALO_COLOR = (255, 255, 255)
LABEL_HALO_ALPHA = 180

OVERLAY_PALETTE = {
    "Синий":   (0, 90, 200),
    "Красный": (200, 0, 0),
    "Зелёный": (0, 150, 60),
    "Жёлтый":  (240, 200, 20),
    "Серый":   (140, 140, 140),
}
DEFAULT_OVERLAY_NAME = "Синий"

OVERVIEW_WITH_GRID    = os.path.join(OUTPUT_OVERVIEW, "map_frag_overview.png")
OVERVIEW_WITHOUT_GRID = os.path.join(OUTPUT_OVERVIEW, "map_overview.png")
SETTINGS_FILE = "osm_map_gui_settings.json"

# --- UI ---
UI = {
    "bg":          "#f4f6fa",
    "surface":     "#ffffff",
    "border":      "#dde2ec",
    "text":        "#1d2433",
    "text_muted":  "#697184",
    "accent":      "#2f6fed",
    "accent_hover":"#2558c4",
    "accent_press":"#1d49a8",
    "accent_soft": "#e8eefd",
    "success":     "#1aa66b",
    "warn":        "#c47a00",
    "danger":      "#d23b3b",
    "track":       "#e3e8f2",
}
UI_FONT_FAMILY = "Segoe UI"

ZOOM_HINTS = {
    10: "~150 м/пикс — крупный регион",
    11: "~75 м/пикс — агломерация",
    12: "~40 м/пикс — город целиком",
    13: "~20 м/пикс — область целиком",
    14: "~10 м/пикс — крупные районы",
    15: "~5 м/пикс — улицы",
    16: "~2.5 м/пикс — кварталы",
    17: "~1.2 м/пикс — дома",
    18: "~0.6 м/пикс — тропинки, разметка",
    19: "~0.3 м/пикс — максимальная детализация",
}

POPULAR_SCALES = [
    ("1:1 000",    1_000),
    ("1:2 000",    2_000),
    ("1:5 000",    5_000),
    ("1:10 000",  10_000),
    ("1:25 000",  25_000),
    ("1:50 000",  50_000),
    ("1:100 000", 100_000),
]
DEFAULT_DPI = 300

# --- Форматы бумаги (мм) ---
PAGE_SIZES = {
    "A5": (148, 210),
    "A4": (210, 297),
    "A3": (297, 420),
    "A2": (420, 594),
    "A1": (594, 841),
}

PRINT_SCALE_PRESETS = [
    ("100 м в 1 см", 100),
    ("250 м в 1 см", 250),
    ("500 м в 1 см", 500),
    ("1000 м в 1 см", 1000),
]

# Картографические масштабы для вкладки 2 (задают детализацию = зум).
# Значение — знаменатель масштаба 1:N.
MAP_SCALE_PRESETS = [
    ("1:5 000", 5000),
    ("1:10 000", 10000),
    ("1:25 000", 25000),
    ("1:50 000", 50000),
    ("1:100 000", 100000),
]
