"""Виджет интерактивной карты на Leaflet внутри Qt (QWebEngineView + QWebChannel)."""

import json
import os

from PySide6.QtCore import QObject, Signal, Slot, QUrl
from PySide6.QtWidgets import QWidget, QVBoxLayout
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebEngineCore import QWebEngineSettings
from PySide6.QtWebChannel import QWebChannel


class _Bridge(QObject):
    """Мост: JS вызывает эти слоты, они превращаются в сигналы Qt."""

    map_ready = Signal()
    map_clicked = Signal(float, float)      # lat, lon
    zoom_changed = Signal(int)

    @Slot()
    def on_map_ready(self):
        self.map_ready.emit()

    @Slot(float, float)
    def on_map_click(self, lat, lon):
        self.map_clicked.emit(lat, lon)

    @Slot(int)
    def on_zoom_changed(self, zoom):
        self.zoom_changed.emit(zoom)


class MapView(QWidget):
    """Интерактивная Leaflet-карта. Сигналы: clicked(lat, lon), zoom_changed(z)."""

    clicked = Signal(float, float)
    zoom_changed = Signal(int)
    ready = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._is_ready = False
        self._pending = []          # команды до готовности карты

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.web = QWebEngineView()
        layout.addWidget(self.web)

        # Разрешаем локальному HTML грузить ресурсы с CDN (Leaflet, тайлы).
        settings = self.web.settings()
        settings.setAttribute(
            QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
        settings.setAttribute(
            QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
        settings.setAttribute(
            QWebEngineSettings.WebAttribute.JavascriptEnabled, True)

        # Мост.
        self.bridge = _Bridge()
        self.channel = QWebChannel()
        self.channel.registerObject("bridge", self.bridge)
        self.web.page().setWebChannel(self.channel)

        self.bridge.map_ready.connect(self._on_ready)
        self.bridge.map_clicked.connect(self.clicked)
        self.bridge.zoom_changed.connect(self.zoom_changed)

        # Загружаем HTML.
        html_path = os.path.join(os.path.dirname(__file__), "map.html")
        self.web.load(QUrl.fromLocalFile(html_path))

    def _on_ready(self):
        self._is_ready = True
        # Отдаём JS конфиг стилей ДО отложенных команд: среди них может быть
        # setStyle(), а он опирается на этот конфиг.
        self._push_styles()
        # Подгружаем иконку метки из файла ui/icons/marker.svg (если есть).
        self._load_marker_icon()
        # Выполняем отложенные команды.
        for js in self._pending:
            self.web.page().runJavaScript(js)
        self._pending = []
        self.ready.emit()

    def _push_styles(self):
        """Передаёт в JS словарь слоёв: ключ → параметры L.tileLayer.

        Единственный источник правды — config.PROVIDERS; в map.html список
        слоёв не дублируется. API-ключи резолвятся здесь, поэтому в JS уходит
        уже готовый URL.

        Провайдеры с тайлами 512px (MapTiler) требуют zoomOffset -1, иначе
        Leaflet отрисует их на зум-уровень крупнее, чем нужно."""
        from core.config import PROVIDERS, TILE_SIZES, resolve_url, has_valid_key

        styles = {}
        for key, (name, url, _retina) in PROVIDERS.items():
            # Провайдер без ключа в превью не показываем — вместо карты
            # будет серая сетка 403-х.
            if not has_valid_key(url):
                continue
            size = TILE_SIZES.get(key, 256)
            styles[key] = {
                "url": resolve_url(url),
                "tileSize": size,
                "zoomOffset": -1 if size == 512 else 0,
                "subdomains": "abc" if "{s}" in url else "",
                "maxZoom": 17 if key == "topo" else 19,
                "attribution": self._attribution(key),
            }
        self.web.page().runJavaScript(f"setStyles({json.dumps(styles)});")

    @staticmethod
    def _attribution(key):
        """Копирайт слоя (требование лицензий провайдеров)."""
        if key.startswith("mt_"):
            return '© MapTiler © OpenStreetMap'
        if key.startswith("tf_"):
            return '© Thunderforest © OpenStreetMap'
        if key in ("voyager", "positron", "dark"):
            return '© CARTO © OpenStreetMap'
        if key == "topo":
            return '© OpenTopoMap © OpenStreetMap'
        if key == "cyclosm":
            return '© CyclOSM © OpenStreetMap'
        return '© OpenStreetMap'

    def _load_marker_icon(self):
        """Читает иконку метки из ui/icons/ и передаёт её карте.
        Поддерживает marker.png/.jpg/.gif (растровые) и marker.svg (векторную).
        PNG имеет приоритет. Если ничего нет — карта использует запасную булавку."""
        import base64
        icons_dir = os.path.join(os.path.dirname(__file__), "icons")
        # Порядок поиска: сначала растровые, потом SVG.
        raster = {"marker.png": "image/png", "marker.jpg": "image/jpeg",
                  "marker.jpeg": "image/jpeg", "marker.gif": "image/gif",
                  "marker.webp": "image/webp"}
        for name, mime in raster.items():
            path = os.path.join(icons_dir, name)
            if os.path.exists(path):
                try:
                    with open(path, "rb") as f:
                        b64 = base64.b64encode(f.read()).decode("ascii")
                    data_url = f"data:{mime};base64,{b64}"
                    self.web.page().runJavaScript(
                        f"setMarkerImage({json.dumps(data_url)});")
                    return
                except OSError:
                    pass
        # SVG как текст.
        svg_path = os.path.join(icons_dir, "marker.svg")
        try:
            with open(svg_path, encoding="utf-8") as f:
                svg = f.read()
            self.web.page().runJavaScript(f"setMarkerIcon({json.dumps(svg)});")
        except OSError:
            return

    def _run(self, js):
        """Выполняет JS сразу или откладывает до готовности карты."""
        if self._is_ready:
            self.web.page().runJavaScript(js)
        else:
            self._pending.append(js)

    # ── Управление картой из Python ──

    def set_view(self, lat, lon, zoom=None):
        z = zoom if zoom is not None else "null"
        self._run(f"setView({lat}, {lon}, {z});")

    def set_marker(self, lat, lon):
        self._run(f"setMarker({lat}, {lon});")

    def clear_marker(self):
        self._run("clearMarker();")

    def set_style(self, key):
        self._run(f"setStyle({json.dumps(key)});")

    def set_rect(self, north, south, west, east, color="#2f6fed"):
        self._run(f"setRect({north}, {south}, {west}, {east}, "
                  f"{json.dumps(color)});")

    def clear_rect(self):
        self._run("clearRect();")

    def set_grid(self, cells, color="#2f6fed"):
        """cells: список [north, south, west, east, label]."""
        self._run(f"setGrid({json.dumps(cells)}, {json.dumps(color)});")

    def clear_grid(self):
        self._run("clearGrid();")

    def fit_bounds(self, north, south, west, east):
        self._run(f"fitBounds({north}, {south}, {west}, {east});")