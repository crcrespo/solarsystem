"""A shared galactic map with explicit scale transitions and static GPU buffers."""
import json
import time

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets
from vispy import gloo, scene
from vispy.scene.visuals import create_visual_node
from vispy.visuals import Visual

from .detail import AdaptiveDetail
from .galaxy_data import (
    ESO_SOURCE,
    GAIA_SOURCE,
    GALAXY_STRUCTURE_SOURCE,
    SAGITTARIUS_MASS,
    SUN_DISTANCE_KPC,
    SUN_POSITION,
    build_galaxy,
    fetch_gaia,
)
from .navigation import NavigationCamera, OrbitCamera
from .renderer import BillboardText, MeasuredCanvas, nearest_hit
from .ui import label

VERTEX = """
attribute vec3 a_position;
attribute vec4 a_color;
attribute float a_size;
uniform float u_pixel_scale;
uniform float u_opacity;
varying vec4 v_color;
void main() {
    gl_Position = $transform(vec4(a_position, 1.0));
    gl_PointSize = a_size*u_pixel_scale;
    v_color = vec4(a_color.rgb, a_color.a*u_opacity);
}
"""
FRAGMENT = """
varying vec4 v_color;
void main() {
    vec2 p = (gl_PointCoord-0.5)*2.0;
    float r = dot(p,p);
    if (r > 1.0) discard;
    gl_FragColor = vec4(v_color.rgb, v_color.a*exp(-3.5*r));
}
"""


class StarVisual(Visual):
    def __init__(self, positions, colors, sizes, count=None):
        super().__init__(vcode=VERTEX, fcode=FRAGMENT)
        data = np.empty(len(positions), dtype=[("a_position", np.float32, 3),
                                             ("a_color", np.float32, 4),
                                             ("a_size", np.float32)])
        data["a_position"], data["a_color"], data["a_size"] = positions, colors, sizes
        self.buffer = gloo.VertexBuffer(data)
        self.shared_program.bind(self.buffer)
        self._draw_mode = "points"
        self._index_buffer = gloo.IndexBuffer(np.arange(count or len(data), dtype=np.uint32))
        self.shared_program["u_pixel_scale"] = 1.
        self.shared_program["u_opacity"] = 1.
        self.set_gl_state(depth_test=False, blend=True, blend_func=("src_alpha", "one"))
        self.freeze()

    def _prepare_transforms(self, view):
        view.view_program.vert["transform"] = view.transforms.get_transform()

    def _prepare_draw(self, view):
        view.view_program["u_pixel_scale"] = view.transforms.pixel_scale

    def set_count(self, count):
        self._index_buffer.set_data(np.arange(count, dtype=np.uint32))
        self.update()


StarNode = create_visual_node(StarVisual)


class GaiaLoader(QtCore.QThread):
    loaded = QtCore.Signal(object)
    failed = QtCore.Signal(str)

    def __init__(self, directory, parent):
        super().__init__(parent)
        self.directory = directory

    def run(self):
        try:
            self.loaded.emit(fetch_gaia(self.directory))
        except Exception as exc:  # noqa: BLE001 - network failures do not block the map
            self.failed.emit(str(exc))


class GalaxyScene:
    def __init__(self):
        cloud = build_galaxy()
        self.cloud = cloud
        self.canvas = MeasuredCanvas(keys=None, bgcolor="#040911", size=(1126, 739), show=False)
        self.view = self.canvas.central_widget.add_view()
        self.orbit_camera = OrbitCamera(fov=42, elevation=42, azimuth=-36, up="+z")
        self.view.camera = self.orbit_camera
        self.orbit_camera.set_range(x=(-16, 16), y=(-16, 16), z=(-2, 2))
        self.orbit_camera.center = (0, 0, 0)
        self.fly_camera = NavigationCamera()
        self.flying = False
        self.detail = AdaptiveDetail(len(cloud.positions), initial=240000)
        self.canvas.render_observer = self.detail.observe
        self.stars = StarNode(cloud.positions, cloud.colors, cloud.sizes, count=self.detail.count,
                              parent=self.view.scene)
        self.anchor_positions = np.array([SUN_POSITION, [0., 0., 0.]], np.float32)
        self.anchors = scene.visuals.Markers(parent=self.view.scene)
        self.anchors.set_data(self.anchor_positions, face_color=["#ffd393", "#00ada7"],
                              edge_color="#eee8d9", edge_width=1, size=13)
        self.anchors.set_gl_state(depth_test=False, blend=True,
                                   blend_func=("src_alpha", "one_minus_src_alpha"))
        self.anchors.order = 10
        self.labels = BillboardText(text=["  Sistema solar", "  Sagittarius A*"],
                                    pos=self.anchor_positions, color="#eee8d9", font_size=11,
                                    anchor_x="left", anchor_y="bottom", parent=self.view.scene)
        self.labels.order = 11
        self.selected = scene.visuals.Markers(parent=self.view.scene)
        self.selected.visible = False
        self.selected.order = 12
        self.gaia = None
        self.observed = None
        self.travel = None
        self.last_idle = 0.
        self.overview()

    @property
    def camera(self):
        return self.view.camera

    def add_gaia(self, sample):
        self.gaia = sample
        if self.observed is not None:
            self.observed.parent = None
        heat = np.clip(np.nan_to_num(sample.colors, nan=1.)/3., 0, 1)
        colors = np.ones((len(sample.ids), 4), np.float32)
        colors[:, :3] = np.column_stack([.65+.35*heat, .85-.20*heat, 1.-.55*heat])
        colors[:, 3] = .45
        sizes = np.clip(4.5-sample.magnitudes*.25, 1.5, 4.5).astype(np.float32)
        self.observed = StarNode(sample.positions.astype(np.float32), colors, sizes,
                                 parent=self.view.scene)

    def set_flight(self, enabled):
        self.travel = None
        if enabled and not self.flying:
            eye, front, _, _ = self.orbit_camera.frame()
            speed = float(np.clip(self.orbit_camera.scale_factor*.25, .005, 2.))
            self.view.camera = self.fly_camera
            self.fly_camera.interactive = True
            self.fly_camera.look_at(eye, eye+front)
            self.fly_camera.scale_factor = speed
        elif not enabled and self.flying:
            eye = np.asarray(self.fly_camera.center)
            front = self.fly_camera._get_directions()[0]
            self.fly_camera.stop()
            self.fly_camera.interactive = False
            self.view.camera = self.orbit_camera
            distance = max(.05, self.orbit_camera.distance or 15.)
            self.orbit_camera.center = tuple(eye+front*distance)
        self.flying = enabled
        self.canvas.update()

    def focus(self, kind):
        self.set_flight(False)
        target = SUN_POSITION if kind == "solar" else np.zeros(3)
        self.orbit_camera.center = tuple(target)
        self.orbit_camera.distance = 1.5 if kind == "solar" else 4.
        self.orbit_camera.scale_factor = 1.2 if kind == "solar" else 3.
        self.orbit_camera.elevation = 30
        self.canvas.update()

    def overview(self):
        self.set_flight(False)
        self.orbit_camera.center = (0, 0, 0)
        self.orbit_camera.distance = 34.
        self.orbit_camera.scale_factor = 26.
        self.orbit_camera.elevation, self.orbit_camera.azimuth = 42., -36.
        self.canvas.update()

    def select_position(self, position):
        self.selected.set_data(np.asarray(position, np.float32)[None, :], size=23,
                               face_color=(0, 0, 0, 0), edge_color="#76ddd2", edge_width=1.5)
        self.selected.set_gl_state(depth_test=False, blend=True,
                                    blend_func=("src_alpha", "one_minus_src_alpha"))
        self.selected.visible = True

    def pick(self, position):
        transform = self.view.scene.node_transform(self.canvas.scene)
        anchor = nearest_hit(transform.map(self.anchor_positions), position, 18)
        if anchor is not None:
            return "solar" if anchor == 0 else "black-hole", anchor
        if self.gaia is not None and self.observed.visible:
            index = nearest_hit(transform.map(self.gaia.positions), position, 8)
            if index is not None:
                return "gaia", index
        return None

    def enter(self, kind, callback):
        self.set_flight(False)
        target = SUN_POSITION if kind == "solar" else np.zeros(3)
        # Keep kpc precision in float64 until replacing the origin with AU or r_g.
        self.travel = (time.perf_counter(), np.asarray(self.orbit_camera.center, np.float64),
                       float(self.orbit_camera.distance), float(self.orbit_camera.scale_factor),
                       target.copy(), callback)

    def tick(self, now):
        active = False
        if self.travel:
            start, origin, distance, scale, target, callback = self.travel
            t = min(1., (now-start)/1.6)
            ease = t*t*(3-2*t)
            self.orbit_camera.center = tuple(origin*(1-ease)+target*ease)
            self.orbit_camera.distance = float(np.exp(np.log(distance)*(1-ease)+np.log(.012)*ease))
            self.orbit_camera.scale_factor = float(np.exp(np.log(scale)*(1-ease)+np.log(.008)*ease))
            active = True
            if t >= 1:
                self.travel = None
                callback()
        scale = self.camera.scale_factor
        # Fade the illustrative particles near a destination, revealing real nearby Gaia stars.
        self.stars.shared_program["u_opacity"] = float(np.clip(scale/.6, .06, 1.))
        if self.observed is not None:
            self.observed.visible = scale < 5.
        if self.detail.update(now):
            self.stars.set_count(self.detail.count)
        if active or now-self.last_idle > .12:
            self.canvas.update()
            self.last_idle = now


class GalaxyPage(QtWidgets.QWidget):
    def __init__(self, directory, on_solar, on_black_hole, parent=None):
        super().__init__(parent)
        self.on_solar, self.on_black_hole = on_solar, on_black_hole
        self.selection = None
        self.scene = GalaxyScene()
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(30, 24, 30, 16)
        heading = QtWidgets.QHBoxLayout()
        titles = QtWidgets.QVBoxLayout()
        titles.addWidget(label("CARTOGRAFÍA GALÁCTICA  /  00", "eyebrow"))
        titles.addWidget(label("Nuestro lugar en la Vía Láctea", "title"))
        titles.addWidget(label("De los brazos de la galaxia al corazón de nuestro sistema solar.", "muted"))
        heading.addLayout(titles)
        heading.addStretch()
        self.data_status = label("Preparando estrellas cercanas de Gaia…", "muted")
        heading.addWidget(self.data_status)
        outer.addLayout(heading)
        body = QtWidgets.QHBoxLayout()
        body.setSpacing(20)
        left = QtWidgets.QVBoxLayout()
        views = QtWidgets.QHBoxLayout()
        for title, callback in [("Galaxia completa", self.overview),
                                ("Cerca del Sol", lambda: self.focus("solar")),
                                ("Centro galáctico", lambda: self.focus("black-hole"))]:
            button = QtWidgets.QPushButton(title)
            button.clicked.connect(callback)
            views.addWidget(button)
        views.addStretch()
        self.flight = QtWidgets.QPushButton("Volar por dentro")
        self.flight.setCheckable(True)
        self.flight.toggled.connect(self.set_flight)
        views.addWidget(self.flight)
        left.addLayout(views)
        self.scene.canvas.native.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        left.addWidget(self.scene.canvas.native, 1)
        left.addWidget(label("Izquierdo + arrastrar: mirar · Central + arrastrar: mover ↔ ↕ · "
                             "Rueda: acercar · WASD y Q/E en vuelo · Mayús + rueda: velocidad · "
                             "Esc: quitar selección",
                             "muted", True))
        self.status = label("", "muted")
        left.addWidget(self.status)
        left.addWidget(label("Mapa galáctico ilustrativo · Estrellas cercanas: Gaia DR3 · "
                             "Posiciones en kpc · Marcadores ampliados", "muted", True))
        body.addLayout(left, 1)
        panel = QtWidgets.QFrame()
        panel.setObjectName("panel")
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(300)
        scroll.setWidget(panel)
        side = QtWidgets.QVBoxLayout(panel)
        self.side_layout = side
        side.setContentsMargins(18, 20, 18, 18)
        side.setSpacing(14)
        side.addWidget(label("DOS DESTINOS · UN UNIVERSO", "section"))
        side.addWidget(label("Sistema solar", "title"))
        side.addWidget(label("Nuestro Sol se encuentra a unos 27.000 años luz del centro. "
                             "Entra para explorar los planetas y el catálogo NASA/JPL que ya tienes.",
                             "muted", True))
        solar = QtWidgets.QPushButton("Entrar al sistema solar →")
        solar.clicked.connect(lambda: self.enter("solar"))
        side.addWidget(solar)
        side.addWidget(label("Sagittarius A*", "title"))
        side.addWidget(label("El agujero negro del centro galáctico: 4,30 millones de masas solares. "
                             "Entra en la simulación de la luz y las partículas orbitales.", "muted", True))
        black_hole = QtWidgets.QPushButton("Viajar al agujero negro →")
        black_hole.clicked.connect(lambda: self.enter("black-hole"))
        side.addWidget(black_hole)
        rule = QtWidgets.QFrame()
        rule.setObjectName("rule")
        side.addWidget(rule)
        self.object_title = label("Selecciona un destino", wrap=True)
        self.object_title.setStyleSheet("font-family: Georgia; font-size: 22px")
        side.addWidget(self.object_title)
        self.object_info = label("Clic para ver la ficha; doble clic sobre un destino para entrar.",
                                 "muted", True)
        side.addWidget(self.object_info)
        self.source_button = QtWidgets.QPushButton("Abrir fuente oficial ↗")
        self.source_button.clicked.connect(self.open_source)
        self.source_button.setEnabled(False)
        side.addWidget(self.source_button)
        side.addStretch()
        method = QtWidgets.QPushButton("Fuentes y escalas")
        method.clicked.connect(self.show_sources)
        side.addWidget(method)
        save = QtWidgets.QPushButton("Guardar imagen…")
        save.clicked.connect(self.export_image)
        side.addWidget(save)
        body.addWidget(scroll)
        outer.addLayout(body, 1)
        self.scene.canvas.events.mouse_release.connect(self.click)
        self.scene.canvas.events.mouse_press.connect(self.begin_pointer)
        self.scene.canvas.events.mouse_double_click.connect(self.double_click)
        self.scene.canvas.events.mouse_wheel.connect(self.zoom_event)
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self.tick)
        self.last_hud = 0.
        self.worker = GaiaLoader(directory/"galaxy", self)
        self.worker.loaded.connect(self.loaded)
        self.worker.failed.connect(self.failed)
        self.worker.start()
        self.fit_panel()

    def fit_panel(self):
        # Wrapped labels otherwise shrink below their text height in a scroll area.
        for index in range(self.side_layout.count()):
            widget = self.side_layout.itemAt(index).widget()
            if isinstance(widget, QtWidgets.QLabel) and widget.wordWrap():
                widget.setMinimumHeight(widget.heightForWidth(256))

    def loaded(self, sample):
        self.scene.add_gaia(sample)
        self.data_status.setText(f"ESA / Gaia DR3 · {len(sample.ids):,} estrellas reales cercanas")
        self.data_status.setToolTip(sample.metadata["selection"])

    def failed(self, reason):
        self.data_status.setText("Gaia no disponible · Mapa ilustrativo")
        self.data_status.setToolTip(reason)

    def set_flight(self, enabled):
        self.scene.set_flight(enabled)
        self.flight.setText("Volver al mapa" if enabled else "Volar por dentro")
        self.scene.canvas.native.setFocus()

    def overview(self):
        self.flight.setChecked(False)
        self.scene.overview()

    def focus(self, kind):
        self.flight.setChecked(False)
        self.scene.focus(kind)
        self.select((kind, 0 if kind == "solar" else 1))

    def enter(self, kind):
        self.flight.setChecked(False)
        self.select((kind, 0 if kind == "solar" else 1))
        callback = self.on_solar if kind == "solar" else self.on_black_hole
        def arrive():
            callback()
            # Returning to the map reveals the neighborhood rather than a 12-pc crop.
            self.scene.focus(kind)
        self.scene.enter(kind, arrive)
        self.status.setText("Viajando… cambiamos la escala al llegar al destino.")

    def select(self, picked):
        self.selection = picked
        if picked is None:
            self.scene.selected.visible = False
            self.object_title.setText("Selecciona un destino")
            self.object_info.setText("Clic para ver la ficha; doble clic sobre un destino para entrar.")
            self.source_button.setEnabled(False)
            self.fit_panel()
            return
        kind, index = picked
        self.source_button.setEnabled(True)
        if kind == "gaia":
            sample = self.scene.gaia
            distance = np.linalg.norm(sample.positions[index]-SUN_POSITION)*1000
            self.object_title.setText(f"Gaia DR3\n{sample.ids[index]}")
            self.object_info.setText(f"Estrella observada por ESA/Gaia.\n\n"
                                     f"Distancia aproximada al Sol: {distance:.2f} pc\n"
                                     f"Magnitud G: {sample.magnitudes[index]:.2f}\n\n"
                                     "Posición estática en la época del catálogo. "
                                     "Distancia por inversa de paralaje; sin corrección del cero.")
            self.scene.select_position(sample.positions[index])
        else:
            self.object_title.setText("Sistema solar" if kind == "solar" else "Sagittarius A*")
            self.object_info.setText("Nuestro sistema NASA/JPL, anclado en la posición del Sol.\n\n"
                                     "Distancia al centro: ≈27.000 años luz. Doble clic para entrar."
                                     if kind == "solar" else
                                     "Centro de la Vía Láctea.\n\n4,30 millones de masas solares "
                                     "(ESO/GRAVITY). Simulación idealizada de Schwarzschild; "
                                     "el disco brillante es ilustrativo. Doble clic para entrar.")
            self.scene.select_position(self.scene.anchor_positions[index])
        self.fit_panel()

    def click(self, event):
        if event.button != 1 or event.press_event is None:
            return
        if np.linalg.norm(np.asarray(event.pos)-event.press_event.pos) > 5:
            return
        self.select(self.scene.pick(event.pos))
        self.scene.canvas.native.setFocus()

    def begin_pointer(self, event):
        self.scene.travel = None
        self.scene.canvas.native.setFocus()

    def double_click(self, event):
        picked = self.scene.pick(event.pos)
        if event.button == 1 and picked and picked[0] != "gaia":
            self.enter(picked[0])

    def zoom_event(self, event):
        if event.delta[1] > 0:
            QtCore.QTimer.singleShot(0, self.check_zoom_entry)

    def check_zoom_entry(self):
        if not self.isVisible() or self.scene.travel or self.scene.flying:
            return
        camera = self.scene.orbit_camera
        if camera.distance is None or camera.distance > .035:
            return
        center = np.asarray(camera.center)
        distances = np.linalg.norm(self.scene.anchor_positions-center, axis=1)
        index = int(np.argmin(distances))
        if distances[index] < .02:
            self.enter("solar" if index == 0 else "black-hole")

    def tick(self):
        if not self.isVisible() or self.window().isMinimized():
            return
        now = time.perf_counter()
        self.scene.tick(now)
        if now-self.last_hud > .4 and self.scene.travel is None:
            timing = self.scene.detail.render_ms
            camera = self.scene.camera
            field = (f"Velocidad {camera.scale_factor:.3g} kpc/s" if self.scene.flying else
                     f"Campo ≈ {camera.scale_factor:.3g} kpc")
            self.status.setText(f"{self.scene.detail.count:,} partículas del mapa · " +
                                field +
                                (f" · {timing:.1f} ms" if timing is not None else ""))
            self.last_hud = now

    def hideEvent(self, event):
        self.timer.stop()
        self.scene.fly_camera.stop()
        self.scene.travel = None
        super().hideEvent(event)

    def showEvent(self, event):
        self.timer.start()
        self.scene.canvas.update()
        super().showEvent(event)

    def open_source(self):
        if self.selection:
            url = GAIA_SOURCE if self.selection[0] == "gaia" else ESO_SOURCE
            QtGui.QDesktopServices.openUrl(QtCore.QUrl(url))

    def metadata(self):
        return {"scene": "Milky Way", "coordinate_units": "kpc",
                "illustrative_particles": len(self.scene.cloud.positions),
                "visible_illustrative_particles": self.scene.detail.count,
                "sun_position_kpc": SUN_POSITION.tolist(), "sun_distance_kpc": SUN_DISTANCE_KPC,
                "sagittarius_mass_solar": SAGITTARIUS_MASS, "mass_distance_source": ESO_SOURCE,
                "structure_reference": GALAXY_STRUCTURE_SOURCE,
                "gaia": self.scene.gaia.metadata if self.scene.gaia else None,
                "camera_center_kpc": list(self.scene.camera.center),
                "limitations": "Illustrative static arms/bar/bulge, not measured stars or N-body; "
                "Gaia sample is incomplete and static, inverse-parallax distances uncorrected; "
                "local AU and r_g scenes use separate origins and explicit scale transitions."}

    def export_image(self):
        from pathlib import Path

        from vispy.io import write_png
        filename, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Guardar Vía Láctea",
                                                          "via-lactea.png", "Imagen PNG (*.png)")
        if filename:
            write_png(filename, self.scene.canvas.render())
            Path(filename).with_suffix(".json").write_text(json.dumps(self.metadata(), indent=2))

    def show_sources(self):
        message = QtWidgets.QMessageBox(self)
        message.setWindowTitle("Fuentes y escalas")
        message.setTextFormat(QtCore.Qt.TextFormat.RichText)
        message.setText(
            f'<a href="{ESO_SOURCE}">ESO/GRAVITY</a>: masa de Sagittarius A* '
            '(4,30 millones de masas solares) y distancia al Sol (≈27.000 años luz).<br><br>'
            f'<a href="{GAIA_SOURCE}">ESA/Gaia DR3</a>: muestra de hasta 12.000 estrellas '
            'con G&lt;10, paralaje&gt;2 mas y señal/ruido&gt;20. Distancia por inversa de paralaje, '
            'sin corrección del cero; posición estática de la época Gaia. No es un censo completo. '
            'Crédito: ESA/Gaia/DPAC.<br><br>'
            f'<a href="{GALAXY_STRUCTURE_SOURCE}">NASA/Spitzer</a>: referencia conceptual '
            'de la barra, brazos estelares principales y brazos menores.<br><br>'
            'Los brazos, barra y bulbo son una reconstrucción ilustrativa de partículas, '
            'no posiciones medidas ni una simulación de la dinámica galáctica. '
            'Colores aproximados y marcadores ampliados.<br><br>'
            'El mapa usa kpc y un marco Galactocentric de Astropy con la distancia anterior '
            'y altura solar de 20,8 pc. Al entrar en un destino, el origen y las unidades '
            'cambian a UA (sistema solar) o r_g (agujero negro). El viaje es una transición '
            'visual, no una trayectoria física en tiempo real.<br><br>'
            'El agujero negro conserva el modelo idealizado de Schwarzschild. Su disco '
            'cinematográfico no representa el flujo observado de Sagittarius A*.')
        message.exec()
