"""Spanish desktop interface; network loading stays off the GUI thread."""
import html
import json
import time
from collections import Counter
from pathlib import Path
from urllib.parse import quote

import numpy as np
from astropy.time import Time
from PySide6 import QtCore, QtGui, QtWidgets

from .data import DataError, fetch_snapshot, load_snapshot
from .mechanics import interpolate_vectors
from .palette import COLORS, GROUPS
from .satellites import satellite_label

STYLE = """
QWidget { background: #080e15; color: #e6dfcf; font-family: 'Helvetica Neue', Arial;
          font-size: 13px; }
QLabel { background: transparent; }
QLabel#eyebrow { color: #00ada7; font-size: 11px; font-weight: 600; letter-spacing: 3px; }
QLabel#title { font-family: Georgia; font-size: 34px; color: #eee8d9; }
QLabel#muted { color: #8b9aa5; font-size: 12px; }
QLabel#section { color: #8b9aa5; font-size: 10px; letter-spacing: 2px; font-weight: bold; }
QFrame#panel { background: #0e1720; border: 1px solid #1b2b35; border-radius: 8px; }
QFrame#rule { background: #20313d; max-height: 1px; }
QPushButton { background: #13212c; border: 1px solid #293c48; border-radius: 5px;
              padding: 7px 11px; }
QPushButton:hover { background: #203641; border-color: #00ada7; }
QPushButton:checked { background: #123330; border-color: #00ada7; color: #76ddd2; }
QPushButton#play { background: #00ada7; color: #061719; font-weight: bold; border: none; }
QLineEdit, QComboBox { background: #101c25; border: 1px solid #293c48;
                      border-radius: 5px; padding: 7px; }
QComboBox::drop-down { border: none; width: 20px; }
QListWidget { background: #101c25; border: 1px solid #293c48; border-radius: 5px; }
QListWidget::item { padding: 6px; }
QListWidget::item:selected { background: #123b3b; }
QCheckBox { spacing: 8px; background: transparent; }
QCheckBox::indicator { width: 12px; height: 12px; border: 1px solid #47616a;
                      border-radius: 3px; background: #0e1720; }
QCheckBox::indicator:checked { background: #00ada7; border-color: #00ada7; }
QSlider::groove:horizontal { background: #263843; height: 3px; border-radius: 1px; }
QSlider::handle:horizontal { background: #ffd393; width: 12px; margin: -5px 0;
                            border-radius: 6px; }
QScrollArea { border: none; background: #0e1720; }
QScrollBar:vertical { background: #0e1720; width: 6px; }
QScrollBar::handle:vertical { background: #304553; border-radius: 3px; min-height: 20px; }
QToolTip { background: #172a35; color: #e6dfcf; border: 1px solid #304553; }
"""


def label(text, name=None, wrap=False):
    widget = QtWidgets.QLabel(text)
    if name:
        widget.setObjectName(name)
    widget.setWordWrap(wrap)
    return widget


class Loader(QtCore.QThread):
    progress = QtCore.Signal(str)
    loaded = QtCore.Signal(object)
    failed = QtCore.Signal(str)

    def __init__(self, directory, profile, refresh=False):
        super().__init__()
        self.directory, self.profile, self.refresh = directory, profile, refresh

    def run(self):
        try:
            if not self.refresh:
                try:
                    snapshot = load_snapshot(self.directory, self.profile)
                except DataError:
                    snapshot = fetch_snapshot(self.directory, self.profile,
                                              progress=self.progress.emit)
            else:
                snapshot = fetch_snapshot(self.directory, self.profile, refresh=True,
                                          progress=self.progress.emit)
            if snapshot.catalog:
                from .render_data import prepare_cloud
                snapshot.prepared = prepare_cloud(snapshot.catalog, snapshot.reference_jd,
                                                  self.progress.emit)
            self.loaded.emit(snapshot)
        except Exception as exc:  # noqa: BLE001 - report failures across the Qt worker boundary
            self.failed.emit(str(exc))


class AtlasWindow(QtWidgets.QMainWindow):
    def __init__(self, directory, profile="standard", refresh=False):
        super().__init__()
        self.directory, self.profile = Path(directory), profile
        self.atlas = None
        self.black_hole_window = None
        self.galaxy_page = None
        self.active_scene = "solar"
        self.black_hole_return = "solar"
        self.snapshot = None
        self.selected_item = None
        self.playing = False
        self.days = 0.
        self.last_tick = time.perf_counter()
        self.last_hud = 0.
        self.setWindowTitle("Solar Atlas · NASA / JPL")
        self.resize(1540, 980)
        self.setMinimumSize(1100, 760)
        self.setStyleSheet(STYLE)
        root = QtWidgets.QWidget()
        shell = QtWidgets.QWidget()
        self.setCentralWidget(shell)
        shell_layout = QtWidgets.QVBoxLayout(shell)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)
        universe_bar = QtWidgets.QHBoxLayout()
        universe_bar.setContentsMargins(30, 12, 30, 0)
        universe_bar.addWidget(label("EXPLORAR EL UNIVERSO", "eyebrow"))
        universe_bar.addStretch()
        self.scene_buttons = {}
        for title, name, callback in [("Vía Láctea", "galaxy", self.open_galaxy),
                                      ("Sistema solar", "solar", self.open_solar),
                                      ("Sagittarius A*", "black-hole", self.open_black_hole)]:
            button = QtWidgets.QPushButton(title)
            button.setCheckable(True)
            button.setChecked(name == "solar")
            button.clicked.connect(callback)
            universe_bar.addWidget(button)
            self.scene_buttons[name] = button
        shell_layout.addLayout(universe_bar)
        self.scene_stack = QtWidgets.QStackedWidget()
        self.solar_page = root
        self.scene_stack.addWidget(root)
        shell_layout.addWidget(self.scene_stack, 1)
        outer = QtWidgets.QVBoxLayout(root)
        outer.setContentsMargins(30, 24, 30, 16)
        outer.setSpacing(16)
        header = QtWidgets.QHBoxLayout()
        titles = QtWidgets.QVBoxLayout()
        titles.addWidget(label("CARTOGRAFÍA ORBITAL  /  01", "eyebrow"))
        titles.addWidget(label("Atlas del sistema solar", "title"))
        titles.addWidget(label("Un mapa vivo de nuestros vecinos cósmicos.", "muted"))
        header.addLayout(titles)
        header.addStretch()
        black_hole = QtWidgets.QPushButton("Agujero negro")
        black_hole.clicked.connect(self.open_black_hole)
        header.addWidget(black_hole)
        badges = QtWidgets.QVBoxLayout()
        badges.addWidget(label("NASA / JPL  ·  DATOS OFICIALES", "eyebrow"))
        self.dataset_label = label("Preparando el catálogo…", "muted")
        badges.addWidget(self.dataset_label)
        self.stats = label("GPU · OpenGL", "muted")
        badges.addWidget(self.stats)
        header.addLayout(badges)
        outer.addLayout(header)
        body = QtWidgets.QHBoxLayout()
        body.setSpacing(20)
        left = QtWidgets.QVBoxLayout()
        views = QtWidgets.QHBoxLayout()
        self.preset_buttons = []
        for title, preset in [("Atlas completo", "atlas"), ("Interior", "inner"),
                              ("Exterior", "outer"), ("Vista cenital", "top")]:
            button = QtWidgets.QPushButton(title)
            button.clicked.connect(lambda checked=False, name=preset: self.preset(name))
            views.addWidget(button)
            self.preset_buttons.append(button)
        views.addStretch()
        self.fly_button = QtWidgets.QPushButton("Volar por dentro")
        self.fly_button.setMinimumWidth(145)
        self.fly_button.setCheckable(True)
        self.fly_button.setEnabled(False)
        self.fly_button.toggled.connect(self.toggle_flight)
        views.addWidget(self.fly_button)
        self.log_button = QtWidgets.QPushButton("Escala logarítmica")
        self.log_button.setCheckable(True)
        self.log_button.setChecked(True)
        self.log_button.toggled.connect(self.change_scale)
        self.log_button.setToolTip("Transformación radial visual: r → 4·ln(1+r).\n"
                                   "Las fichas siempre muestran distancias reales en UA.")
        views.addWidget(self.log_button)
        left.addLayout(views)
        self.canvas_container = QtWidgets.QVBoxLayout()
        self.loading = label("Conectando con NASA / JPL…", "muted", True)
        self.loading.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.canvas_container.addWidget(self.loading)
        self.retry = QtWidgets.QPushButton("Reintentar descarga")
        self.retry.clicked.connect(lambda: self.start_loading())
        self.retry.hide()
        self.canvas_container.addWidget(self.retry)
        left.addLayout(self.canvas_container, 1)
        navigation_bar = QtWidgets.QHBoxLayout()
        self.navigation_help = label("Central + arrastrar: mover vista ↔ ↕ · Izquierdo + arrastrar: mirar · "
                                     "Rueda: acercar · Clic: seleccionar · Esc: quitar selección",
                                     "muted", True)
        navigation_bar.addWidget(self.navigation_help, 1)
        self.flight_speed = QtWidgets.QComboBox()
        for title, speed in [("Vuelo lento", .25), ("Vuelo normal", 1.), ("Vuelo rápido", 5.)]:
            self.flight_speed.addItem(title, speed)
        self.flight_speed.setCurrentIndex(1)
        self.flight_speed.currentIndexChanged.connect(self.change_flight_speed)
        self.flight_speed.hide()
        navigation_bar.addWidget(self.flight_speed)
        left.addLayout(navigation_bar)
        timeline = QtWidgets.QFrame()
        timeline.setObjectName("panel")
        tl = QtWidgets.QVBoxLayout(timeline)
        tl.setContentsMargins(16, 12, 16, 12)
        time_head = QtWidgets.QHBoxLayout()
        self.play = QtWidgets.QPushButton("▶  Reproducir")
        self.play.setObjectName("play")
        self.play.clicked.connect(self.toggle_play)
        time_head.addWidget(self.play)
        self.speed = QtWidgets.QComboBox()
        for speed in [-365, -30, 1, 10, 30, 100, 365]:
            self.speed.addItem(f"{speed:+} días / segundo", speed)
        self.speed.setCurrentIndex(4)
        time_head.addWidget(self.speed)
        time_head.addStretch()
        self.date_label = label("— UTC", "eyebrow")
        time_head.addWidget(self.date_label)
        home = QtWidgets.QPushButton("Fecha inicial")
        home.clicked.connect(lambda: self.set_day(0))
        time_head.addWidget(home)
        tl.addLayout(time_head)
        self.slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.slider.setRange(-73000, 73000)
        self.slider.valueChanged.connect(lambda value: self.set_day(value/100, slider=False))
        tl.addWidget(self.slider)
        limits = QtWidgets.QHBoxLayout()
        self.first_date = label("", "muted")
        self.last_date = label("", "muted")
        limits.addWidget(self.first_date)
        limits.addStretch()
        limits.addWidget(self.last_date)
        tl.addLayout(limits)
        left.addWidget(timeline)
        left.addWidget(label("Planetas: Horizons interpolado  ·  Asteroides: aproximación de dos cuerpos"
                             "  ·  Tamaños de los marcadores ampliados", "muted", True))
        body.addLayout(left, 1)
        panel = QtWidgets.QFrame()
        panel.setObjectName("panel")
        panel.setFixedWidth(300)
        pl = QtWidgets.QVBoxLayout(panel)
        pl.setContentsMargins(0, 0, 0, 0)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QtWidgets.QWidget()
        inner.setStyleSheet("background: #0e1720;")
        side = QtWidgets.QVBoxLayout(inner)
        side.setContentsMargins(18, 20, 18, 18)
        side.setSpacing(12)
        side.addWidget(label("EXPLORAR EL CATÁLOGO", "section"))
        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText("Ceres, Halley, Tierra, 433…")
        self.search.textChanged.connect(self.search_catalog)
        side.addWidget(self.search)
        self.results = QtWidgets.QListWidget()
        self.results.setMaximumHeight(155)
        self.results.itemClicked.connect(self.choose_result)
        self.results.hide()
        side.addWidget(self.results)
        side.addWidget(label("FAMILIAS ORBITALES", "section"))
        self.filters = {}
        for group, (title, color_class) in GROUPS.items():
            check = QtWidgets.QCheckBox(title)
            check.setChecked(True)
            check.setStyleSheet(f"color: {COLORS[color_class]}; background: transparent;")
            check.toggled.connect(self.apply_filters)
            self.filters[group] = check
            side.addWidget(check)
        self.trail_check = QtWidgets.QCheckBox("Estelas orbitales")
        self.trail_check.setChecked(True)
        self.trail_check.toggled.connect(self.toggle_trails)
        self.trail_check.setToolTip("Muestra una selección equilibrada de hasta 650 estelas.\n"
                                    "Cada una cubre hasta ¼ de órbita o 10 años.")
        side.addWidget(self.trail_check)
        self.label_check = QtWidgets.QCheckBox("Nombres de planetas")
        self.label_check.setChecked(True)
        self.label_check.toggled.connect(self.toggle_labels)
        side.addWidget(self.label_check)
        rule = QtWidgets.QFrame()
        rule.setObjectName("rule")
        side.addWidget(rule)
        side.addWidget(label("FICHA DEL OBJETO", "section"))
        self.object_title = label("Selecciona un objeto", wrap=True)
        self.object_title.setStyleSheet("font-family: Georgia; font-size: 24px;")
        side.addWidget(self.object_title)
        self.object_info = label("Busca un nombre o pulsa sobre el mapa.", "muted", True)
        self.object_info.setTextFormat(QtCore.Qt.TextFormat.RichText)
        side.addWidget(self.object_info)
        self.object_source = QtWidgets.QPushButton("Abrir ficha oficial ↗")
        self.object_source.clicked.connect(self.open_object_source)
        self.object_source.setEnabled(False)
        side.addWidget(self.object_source)
        side.addStretch()
        export = QtWidgets.QPushButton("Guardar imagen…")
        export.clicked.connect(self.export_image)
        side.addWidget(export)
        sources = QtWidgets.QPushButton("Fuentes y método")
        sources.clicked.connect(self.show_sources)
        side.addWidget(sources)
        scroll.setWidget(inner)
        pl.addWidget(scroll)
        body.addWidget(panel)
        outer.addLayout(body, 1)
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self.tick)
        self.timer.start()
        self.shortcut = QtGui.QShortcut(QtGui.QKeySequence("Space"), self)
        self.shortcut.activated.connect(self.toggle_play)
        self.escape_shortcut = QtGui.QShortcut(QtGui.QKeySequence("Escape"), self)
        self.escape_shortcut.activated.connect(self.clear_selection)
        self.loader = None
        QtWidgets.QApplication.instance().installEventFilter(self)
        QtCore.QTimer.singleShot(0, lambda: self.start_loading(refresh))

    def switch_scene(self, name, page):
        if name != "solar":
            if self.playing:
                self.toggle_play()
            if self.atlas:
                self.atlas.fly_camera.stop()
        self.active_scene = name
        self.scene_stack.setCurrentWidget(page)
        for key, button in self.scene_buttons.items():
            button.setChecked(key == name)
        self.shortcut.setEnabled(name == "solar" and not (self.atlas and self.atlas.flying))
        canvas = (self.atlas.canvas if name == "solar" and self.atlas else
                  self.galaxy_page.scene.canvas if name == "galaxy" else
                  self.black_hole_window.canvas if name == "black-hole" else None)
        if canvas is not None:
            canvas.native.setFocus()
            canvas.update()

    def open_galaxy(self):
        if self.galaxy_page is None:
            from .galaxy import GalaxyPage
            self.galaxy_page = GalaxyPage(self.directory, self.open_solar,
                                          self.open_black_hole, self)
            self.scene_stack.addWidget(self.galaxy_page)
        self.switch_scene("galaxy", self.galaxy_page)

    def open_solar(self):
        self.switch_scene("solar", self.solar_page)

    def return_from_black_hole(self):
        if self.black_hole_return == "galaxy":
            self.open_galaxy()
        else:
            self.open_solar()

    def open_black_hole(self):
        from .black_hole import BlackHoleWindow
        if self.active_scene != "black-hole":
            self.black_hole_return = self.active_scene
        if self.black_hole_window is None:
            self.black_hole_window = BlackHoleWindow(self, embedded=True,
                                                     on_back=self.return_from_black_hole)
            self.black_hole_window.mass.setCurrentIndex(1)
            self.scene_stack.addWidget(self.black_hole_window)
        self.switch_scene("black-hole", self.black_hole_window)

    def start_loading(self, refresh=False):
        if self.loader is not None and self.loader.isRunning():
            return
        self.retry.hide()
        self.loading.setText("Preparando datos oficiales…")
        self.loader = Loader(self.directory, self.profile, refresh)
        self.loader.progress.connect(self.loading.setText)
        self.loader.loaded.connect(self.loaded)
        self.loader.failed.connect(self.failed)
        self.loader.start()

    def failed(self, message):
        self.loading.setText("No se pudieron cargar los datos.\n\n"+message)
        self.retry.show()

    def loaded(self, snapshot):
        from .renderer import AtlasScene
        try:
            self.atlas = AtlasScene(snapshot)
        except Exception as exc:  # noqa: BLE001 - preserve the UI when OpenGL initialization fails
            self.atlas = None
            self.failed(f"No se pudo iniciar la vista OpenGL: {exc}")
            return
        self.snapshot = snapshot
        if not self.log_button.isChecked():
            self.atlas.set_log(False)
        self.atlas.trails.visible = self.trail_check.isChecked()
        self.atlas.labels.visible = self.label_check.isChecked()
        self.loading.hide()
        self.canvas_container.addWidget(self.atlas.canvas.native, 1)
        self.atlas.canvas.native.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        self.fly_button.setEnabled(True)
        self.atlas.canvas.events.mouse_release.connect(self.canvas_click)
        counts = Counter(row["group"] for row in snapshot.records)
        for group, check in self.filters.items():
            total = snapshot.catalog.manifest["groups"].get(group, 0) if snapshot.catalog else counts[group]
            check.setText(f"{GROUPS[group][0]}   {total:,}")
            if snapshot.catalog:
                check.setToolTip(f"{total:,} objetos en el catálogo completo · Detalle ajustado automáticamente")
            check.setEnabled(counts[group] > 0)
        self.search_names = ([] if snapshot.catalog else
                             [f"{row['full_name']} {row['pdes']}".casefold()
                              for row in snapshot.records])
        self.display_indices = self.atlas.overview_indices
        self.satellite_catalog = []
        if snapshot.satellites:
            self.satellite_catalog = list(snapshot.satellites.get("horizons_satellites", []))
            self.satellite_catalog += [
                {"name": satellite_label(entry),
                 "parent_name": entry["sat"].get("fullname"),
                 "parent_designation": entry["sat"]["pdes"], "details": entry}
                for entry in snapshot.satellites.get("small_body_satellites", [])]
        self.dataset_label.setText(f"{snapshot.manifest['count']:,} cuerpos menores · 8 planetas"+
                                  (f" · {len(self.satellite_catalog):,} registros de satélites"
                                   if self.satellite_catalog else ""))
        bounds = snapshot.time_bounds
        reference = snapshot.reference_jd
        self.slider.setRange(int(np.ceil((bounds[0]-reference)*100)),
                             int(np.floor((bounds[1]-reference)*100)))
        self.first_date.setText(self.utc_date(bounds[0]))
        self.last_date.setText(self.utc_date(bounds[1]))
        self.set_day(0)
        self.preset("atlas")
        self.select_item("asteroid", 0)
        if self.active_scene != "solar":
            self.atlas.fly_camera.stop()

    @staticmethod
    def utc_date(jd):
        return Time(jd, format="jd", scale="tdb").utc.strftime("%d %b %Y")

    def set_day(self, days, slider=True):
        if self.atlas is None:
            return
        low, high = self.snapshot.time_bounds
        self.days = float(np.clip(days, low-self.snapshot.reference_jd,
                                  high-self.snapshot.reference_jd))
        self.atlas.set_time(self.days)
        if slider:
            blocker = QtCore.QSignalBlocker(self.slider)
            self.slider.setValue(round(self.days*100))
            del blocker
        if not self.playing:
            self.update_hud()

    def toggle_play(self):
        if self.atlas is None:
            return
        self.playing = not self.playing
        self.play.setText("Ⅱ  Pausar" if self.playing else "▶  Reproducir")
        self.last_tick = time.perf_counter()

    def tick(self):
        now = time.perf_counter()
        elapsed = min(now-self.last_tick, .1)
        self.last_tick = now
        if self.atlas is not None and self.playing and self.active_scene == "solar":
            next_day = self.days + elapsed*self.speed.currentData()
            low, high = self.snapshot.time_bounds
            if not low <= self.snapshot.reference_jd+next_day <= high:
                self.toggle_play()
            self.set_day(next_day)
        if (self.atlas is not None and self.active_scene == "solar" and
                self.isVisible() and not self.isMinimized()):
            self.atlas.update_detail(now)
        if self.atlas is not None and self.active_scene == "solar" and now-self.last_hud > .3:
            self.update_hud()
            self.last_hud = now

    def update_hud(self):
        if not self.snapshot:
            return
        self.date_label.setText(self.utc_date(self.snapshot.reference_jd+self.days)+" · UTC")
        fps = self.atlas.fps
        active = self.atlas.visible_count
        scale = "logarítmica" if self.atlas.logarithmic else "lineal · UA"
        mode = "Vuelo · " if self.atlas.flying else ""
        self.stats.setText(f"{mode}{active:,} visibles · Escala {scale}" +
                           (f" · {fps:.0f} FPS" if self.playing and fps else ""))
        if self.snapshot.catalog:
            render_ms = self.atlas.detail.render_ms
            timing = f" · {render_ms:.1f} ms" if render_ms is not None else " · Calibrando…"
            self.stats.setText(f"{mode}{active:,} visibles · Detalle automático · Escala {scale}"+timing)
        self.update_object_info()

    def preset(self, name):
        if self.atlas:
            self.fly_button.setChecked(False)
            self.atlas.preset(name)

    def toggle_flight(self, enabled):
        if not self.atlas:
            return
        if enabled:
            self.atlas.enter_flight()
            self.change_flight_speed()
            self.fly_button.setText("Volver al mapa")
            self.navigation_help.setText("Central + arrastrar: mover vista ↔ ↕ · Izquierdo + arrastrar: mirar · "
                                         "Rueda: avanzar · WASD: moverte · Q/E: altura · Esc: quitar selección")
            self.atlas.canvas.native.setFocus()
        else:
            self.atlas.exit_flight()
            self.fly_button.setText("Volar por dentro")
            self.navigation_help.setText("Central + arrastrar: mover vista ↔ ↕ · Izquierdo + arrastrar: mirar · "
                                         "Rueda: acercar · Clic: seleccionar · Esc: quitar selección")
        self.flight_speed.setVisible(enabled)
        self.shortcut.setEnabled(not enabled)
        self.update_hud()

    def change_flight_speed(self):
        if self.atlas and self.atlas.flying:
            self.atlas.fly_camera.scale_factor = self.flight_speed.currentData()
            self.atlas.canvas.native.setFocus()

    def eventFilter(self, watched, event):
        flight_scene = (self.atlas if self.active_scene == "solar" else
                        self.galaxy_page.scene if self.active_scene == "galaxy" and
                        self.galaxy_page else None)
        if flight_scene and flight_scene.flying:
            camera = flight_scene.fly_camera
            event_type = event.type()
            if event_type == QtCore.QEvent.Type.ApplicationDeactivate or (
                    event_type == QtCore.QEvent.Type.WindowDeactivate and watched is self):
                camera.stop()
            if watched is flight_scene.canvas.native and event_type == QtCore.QEvent.Type.MouseButtonPress:
                flight_scene.canvas.native.setFocus()
            if isinstance(watched, QtWidgets.QWidget) and watched.window() is self and event_type in {
                    QtCore.QEvent.Type.FocusOut, QtCore.QEvent.Type.FocusIn}:
                camera.stop()
            if isinstance(watched, QtWidgets.QWidget) and watched.window() is self and event_type in {
                    QtCore.QEvent.Type.KeyPress, QtCore.QEvent.Type.KeyRelease,
                    QtCore.QEvent.Type.ShortcutOverride}:
                key_names = {QtCore.Qt.Key.Key_W: "W", QtCore.Qt.Key.Key_S: "S",
                             QtCore.Qt.Key.Key_A: "A", QtCore.Qt.Key.Key_D: "D",
                             QtCore.Qt.Key.Key_Q: "Q", QtCore.Qt.Key.Key_E: "E",
                             QtCore.Qt.Key.Key_Up: "UP", QtCore.Qt.Key.Key_Down: "DOWN",
                             QtCore.Qt.Key.Key_Left: "LEFT", QtCore.Qt.Key.Key_Right: "RIGHT",
                             QtCore.Qt.Key.Key_Shift: "SHIFT", QtCore.Qt.Key.Key_Space: "SPACE"}
                name = key_names.get(event.key())
                if name:
                    # Typing in the search field must never move the observer.
                    text_inputs = (QtWidgets.QLineEdit, QtWidgets.QTextEdit, QtWidgets.QPlainTextEdit)
                    editing = isinstance(watched, text_inputs) or isinstance(
                        QtWidgets.QApplication.focusWidget(), text_inputs)
                    if editing:
                        if event_type == QtCore.QEvent.Type.KeyRelease:
                            camera.set_key(name, False)
                        return super().eventFilter(watched, event)
                    if event_type == QtCore.QEvent.Type.ShortcutOverride:
                        event.accept()
                        return True
                    if not event.isAutoRepeat():
                        camera.set_key(name, event_type == QtCore.QEvent.Type.KeyPress)
                    event.accept()
                    return True
        return super().eventFilter(watched, event)

    def change_scale(self, checked):
        self.log_button.setText("Escala logarítmica" if checked else "Escala lineal")
        if self.atlas:
            self.atlas.set_log(checked)
            if self.atlas.flying:
                self.change_flight_speed()
            self.update_hud()

    def apply_filters(self):
        if self.atlas:
            enabled = {group for group, check in self.filters.items() if check.isChecked()}
            self.atlas.filter_groups(enabled)
            if self.selected_item:
                kind, index = self.selected_item
                record = (self.snapshot.records[index] if kind == "asteroid" else
                          self.selected_record if kind == "catalog" else None)
                if record is not None and record["group"] not in enabled:
                    self.clear_selection()
            self.update_hud()

    def toggle_trails(self, checked):
        if self.atlas:
            self.atlas.trails.visible = checked

    def toggle_labels(self, checked):
        if self.atlas:
            self.atlas.labels.visible = checked

    def search_catalog(self, text):
        self.results.clear()
        if not self.snapshot or not text.strip():
            self.results.hide()
            return
        query = text.strip().casefold()
        matches = [("planet", i, p["label"]) for i, p in enumerate(self.snapshot.planets)
                   if query in (p["label"]+" "+p["name"]).casefold()]
        if self.snapshot.catalog:
            matches += [("catalog", row["spkid"], row["full_name"])
                        for row in self.snapshot.catalog.search(text)]
            matches += [("satellite", i, row.get("label", row["name"]))
                        for i, row in enumerate(self.satellite_catalog)
                        if query in (row["name"]+" "+row.get("label", "")+" "+
                                     row.get("aliases", "")+" "+row.get("designation", "")).casefold()][:15]
        else:
            matches += [("asteroid", i, row["full_name"])
                        for i, row in enumerate(self.snapshot.records) if query in self.search_names[i]][:15]
        for kind, i, title in matches:
            item = QtWidgets.QListWidgetItem(title)
            item.setData(QtCore.Qt.ItemDataRole.UserRole, (kind, i))
            self.results.addItem(item)
        if not matches:
            item = QtWidgets.QListWidgetItem("Sin resultados en este catálogo")
            self.results.addItem(item)
        self.results.show()

    def choose_result(self, item):
        data = item.data(QtCore.Qt.ItemDataRole.UserRole)
        if data:
            self.select_item(*data)

    def select_item(self, kind, index):
        if kind == "catalog" and index in self.display_indices:
            kind, index = "asteroid", self.display_indices[index]
        self.selected_item = (kind, index)
        self.object_source.setEnabled(True)
        if kind == "asteroid":
            group = self.snapshot.records[index]["group"]
            self.filters[group].setChecked(True)
            self.atlas.select(index)
            self.object_title.setText(self.snapshot.records[index]["full_name"])
        elif kind == "planet":
            self.atlas.select_planet(index)
            self.object_title.setText(self.snapshot.planets[index]["label"])
        elif kind == "catalog":
            self.selected_record = self.snapshot.catalog.get(index)
            self.atlas.select_record(self.selected_record)
            self.filters[self.selected_record["group"]].setChecked(True)
            self.object_title.setText(self.selected_record["full_name"])
        else:
            self.atlas.select(None)
            moon = self.satellite_catalog[index]
            self.object_title.setText(moon.get("label", moon["name"]))
        self.update_object_info()

    def clear_selection(self):
        if self.active_scene == "galaxy" and self.galaxy_page:
            self.galaxy_page.select(None)
            return
        if self.active_scene != "solar":
            return
        self.selected_item = None
        if self.atlas:
            self.atlas.select(None)
        self.object_title.setText("Selecciona un objeto")
        self.object_info.setText("Busca un nombre o pulsa sobre el mapa.")
        self.object_source.setEnabled(False)

    def canvas_click(self, event):
        if event.button != 1 or not self.atlas:
            return
        if event.press_event is not None and np.linalg.norm(
                np.array(event.pos)-np.array(event.press_event.pos)) > 4:
            return
        item = self.atlas.pick(event.pos)
        if item is not None:
            self.select_item(*item)
        else:
            self.clear_selection()

    def update_object_info(self):
        if not self.selected_item:
            return
        kind, index = self.selected_item
        jd = self.snapshot.reference_jd+self.days
        if kind == "planet":
            planet = self.snapshot.planets[index]
            radius = np.linalg.norm(interpolate_vectors(planet["vectors"], jd))
            self.object_info.setText(f"<b>Planeta · NASA/JPL Horizons</b><br><br>"
                                     f"Distancia al Sol: {radius:.4f} UA<br>"
                                     "Posición: vectores interpolados<br>"
                                     "Órbita dibujada: elipse osculante<br>"
                                     "Plano: eclíptica J2000")
        elif kind == "satellite":
            moon = self.satellite_catalog[index]
            parent = moon.get("parent_name") or moon.get("parent_command") or moon.get("parent_designation")
            parent = {"399": "Tierra", "499": "Marte", "599": "Júpiter", "699": "Saturno",
                      "799": "Urano", "899": "Neptuno", "999": "Plutón"}.get(str(parent), parent)
            mean = moon.get("mean_elements")
            description = "<b>Satélite natural · NASA/JPL</b><br><br>"
            description += f"Cuerpo principal: {html.escape(str(parent))}<br>"
            if mean:
                description += (f"Semieje mayor: {html.escape(mean['a(km)'])} km<br>"
                                f"Periodo: {html.escape(mean['P(days)'])} días<br>"
                                f"Referencia orbital: {html.escape(mean['Frame'])}<br>")
            description += ("<br>Datos oficiales descargados.<br>"
                            "La posición del satélite aún no se dibuja en esta vista.<br>"
                            "Los elementos medios describen la órbita; no son efemérides.")
            self.object_info.setText(description)
        else:
            row = self.snapshot.records[index] if kind == "asteroid" else self.selected_record
            if kind == "catalog" and not row.get("renderable"):
                self.object_info.setText("<b>Cuerpo menor · NASA/JPL SBDB</b><br><br>"
                                         f"Clase orbital: {html.escape(str(row.get('class')))}<br>"
                                         f"Excentricidad: {row.get('e')}<br><br>"
                                         "Incluido en el catálogo completo descargado.<br>"
                                         "La vista actual admite elipses; este objeto no tiene una elipse dibujable.")
                return
            elements = self.atlas.elements.take([index]) if kind == "asteroid" else self.atlas.selected_external
            radius = np.linalg.norm(elements.positions(jd))
            diameter = f"{row['diameter']:g} km" if row["diameter"] else "No disponible"
            epoch = self.utc_date(row["epoch"])
            self.object_info.setText(
                f"<b>{html.escape(GROUPS[row['group']][0])} · {html.escape(row['class'])}</b><br><br>"
                f"Distancia al Sol ≈ {radius:.4f} UA<br>"
                f"Semieje mayor: {row['a']:.4f} UA<br>"
                f"Excentricidad: {row['e']:.5f}<br>"
                f"Inclinación: {row['i']:.3f}°<br>"
                f"Diámetro: {diameter}<br>"
                f"NEO: {'Sí' if row['neo'] == 'Y' else 'No'} · "
                f"PHA: {'Sí' if row['pha'] == 'Y' else 'No'}<br>"
                f"Código de incertidumbre: {html.escape(str(row['condition_code'] or 'N/D'))}<br>"
                f"Época de elementos: {epoch}<br><br>"
                "NASA/JPL SBDB<br>Posición aproximada · Dos cuerpos")

    def open_object_source(self):
        if not self.selected_item:
            return
        kind, index = self.selected_item
        if kind in {"planet", "satellite"}:
            url = "https://ssd.jpl.nasa.gov/horizons/"
        else:
            record = self.snapshot.records[index] if kind == "asteroid" else self.selected_record
            url = "https://ssd.jpl.nasa.gov/tools/sbdb_lookup.html#/?sstr=" + quote(str(record["pdes"]))
        QtGui.QDesktopServices.openUrl(QtCore.QUrl(url))

    def show_sources(self):
        manifest = self.snapshot.manifest if self.snapshot else {}
        message = QtWidgets.QMessageBox(self)
        message.setWindowTitle("Fuentes y método")
        message.setTextFormat(QtCore.Qt.TextFormat.RichText)
        message.setText(
            '<b>Datos reales; posiciones con dos niveles de aproximación.</b><br><br>'
            '<a href="https://ssd-api.jpl.nasa.gov/doc/sbdb_query.html">NASA/JPL SBDB</a>: '
            'elementos orbitales, clases y diámetros disponibles. Propagación kepleriana en GPU, '
            'sin perturbaciones gravitatorias. Menor fidelidad cuanto más lejos de la época orbital.<br><br>'
            '<a href="https://ssd-api.jpl.nasa.gov/doc/horizons.html">NASA/JPL Horizons</a>: '
            'vectores planetarios diarios, interpolados con posiciones y velocidades. '
            'No se extrapolan. Las líneas completas son elipses osculantes de referencia.<br><br>'
            'Marco: heliocéntrico, eclíptica J2000; AU y TDB. Fechas visibles convertidas a UTC.<br><br>'
            'El detalle automático ajusta cuántos cuerpos se dibujan para mantener margen de fluidez. '
            'La muestra es estable, con representación reforzada de familias pequeñas; '
            'no representa proporciones del catálogo completo. '
            'Se dibujan órbitas elípticas; parábolas e hipérbolas permanecen en el buscador del catálogo completo. '
            'Los marcadores tienen tamaños ampliados y los colores representan clases orbitales.<br><br>'
            f"Catálogo: {manifest.get('created_utc', 'pendiente')}<br>"
            f"Perfil: {self.profile}<br>Manifiesto: {html.escape(str(self.directory))}")
        message.exec()

    def export_image(self):
        if not self.atlas:
            return
        filename, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Guardar atlas", "solar-atlas.png",
                                                          "Imagen PNG (*.png)")
        if filename:
            from vispy.io import write_png
            write_png(filename, self.atlas.canvas.render())
            metadata = {"manifest": self.snapshot.manifest,
                        "display_jd_tdb": self.snapshot.reference_jd+self.days,
                        "scale": "logarithmic" if self.atlas.logarithmic else "linear",
                        "visible_groups": sorted(self.atlas.enabled),
                        "displayed_minor_bodies": self.atlas.visible_count,
                        "available_minor_bodies": len(self.atlas.point_data),
                        "adaptive_detail": {"target_fps": self.atlas.detail.target_fps,
                                            "reserved_margin": self.atlas.detail.margin}}
            Path(filename).with_suffix(".json").write_text(json.dumps(metadata, indent=2))

    def closeEvent(self, event):
        if self.galaxy_page:
            worker = self.galaxy_page.worker
            if worker.isRunning():
                worker.finished.connect(self.close)
                event.ignore()
                return
        if self.black_hole_window:
            worker = self.black_hole_window.worker
            if worker is not None and worker.isRunning():
                worker.finished.connect(self.close)
                event.ignore()
                return
        if self.loader is not None and self.loader.isRunning():
            # Never destroy a live QThread. Download can finish safely before the window closes.
            self.loading.setText("La descarga sigue activa. La ventana se cerrará al terminar.")
            self.loader.finished.connect(self.close)
            event.ignore()
            return
        self.timer.stop()
        QtWidgets.QApplication.instance().removeEventFilter(self)
        if self.galaxy_page:
            self.galaxy_page.timer.stop()
            self.galaxy_page.scene.fly_camera.stop()
            self.galaxy_page.scene.canvas.close()
        if self.black_hole_window:
            self.black_hole_window.canvas.timer.stop()
            self.black_hole_window.hud.stop()
            self.black_hole_window.canvas.close()
        if self.atlas:
            self.atlas.fly_camera.stop()
            self.atlas.canvas.close()
        event.accept()
