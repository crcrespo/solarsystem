"""VisPy GPU visual: immutable orbital buffers; only simulation time changes per frame."""
import time
from typing import ClassVar

import numpy as np
from vispy import gloo, scene
from vispy.scene.visuals import create_visual_node
from vispy.visuals import TextVisual, Visual

from .detail import AdaptiveDetail
from .mechanics import Elements, interpolate_vectors, map_distance
from .navigation import NavigationCamera, OrbitCamera
from .palette import BACKGROUND, COLORS, SUN, rgba
from .render_data import GROUP_NAMES, orbital_buffer, prepared_positions

VERTEX = """
attribute vec4 a_elements; // a [AU], 1-e, M at reference [rad], n [rad/day]
attribute vec3 a_p;
attribute vec3 a_q;
attribute vec4 a_color;
attribute float a_age;
attribute float a_size;
attribute float a_id;
uniform float u_days;
uniform float u_log;
uniform float u_pixel_scale;
uniform float u_pick;
varying vec4 v_color;
void main() {
    // Store 1-e directly: float32 e would round nearly parabolic ellipses to one.
    float delta = a_elements.y;
    float e = 1.0-delta;
    float M = a_elements.z + a_elements.w * (u_days-a_age);
    M -= 6.28318530718*floor((M+3.14159265359)/6.28318530718);
    float lo = -3.14159265359;
    float hi = 3.14159265359;
    float E = e < 0.8 ? M : (M >= 0.0 ? hi : lo);
    // Safeguarded Newton: converges even for very eccentric bound comets.
    for (int j=0; j<32; j++) {
        float E2 = E*E;
        float diff = abs(E) < 0.1 ? E*E2*(1.0/6.0-E2/120.0+E2*E2/5040.0) : E-sin(E);
        float f = diff+delta*sin(E)-M;
        if (abs(f) > max(0.00000001*abs(M), 0.000000000000001)) {
            if (f < 0.0) lo=E;
            if (f > 0.0) hi=E;
            float next = E-f/(delta+2.0*e*sin(E*0.5)*sin(E*0.5));
            E = (next >= lo && next <= hi) ? next : (lo+hi)*0.5;
        } else {
            break;
        }
    }
    float half_sin = sin(E*0.5);
    vec3 pos = a_elements.x * ((delta-2.0*half_sin*half_sin)*a_p
                                + sqrt(delta*(2.0-delta))*sin(E)*a_q);
    float r = length(pos);
    if (u_log > 0.5 && r > 0.0) pos *= 4.0*log(1.0+r)/r;
    gl_Position = $transform(vec4(pos, 1.0));
    gl_PointSize = a_size*u_pixel_scale;
    v_color = a_color;
    if (u_pick > 0.5) {
        v_color = vec4(mod(a_id,256.0), mod(floor(a_id/256.0),256.0),
                       floor(a_id/65536.0), 255.0)/255.0;
    }
}
"""
POINT_FRAGMENT = """
varying vec4 v_color;
uniform float u_pick;
void main() {
    float r = length(gl_PointCoord-vec2(0.5))*2.0;
    if (r > 1.0 || v_color.a < 0.001) discard;
    float alpha = u_pick > 0.5 ? 1.0 : (1.0-smoothstep(0.25,1.0,r))*v_color.a;
    gl_FragColor = vec4(v_color.rgb, alpha);
}
"""
LINE_FRAGMENT = """
varying vec4 v_color;
void main() {
    if (v_color.a < 0.001) discard;
    gl_FragColor = v_color;
}
"""
class BillboardTextVisual(TextVisual):
    """Keep text in screen units under perspective (the default shrinks with clip W)."""
    _shaders: ClassVar[dict[str, str]] = {
        "vertex": """
            attribute float a_rotation;
            attribute vec2 a_position;
            attribute vec2 a_texcoord;
            attribute vec3 a_pos;
            varying vec2 v_texcoord;
            varying vec4 v_color;
            void main() {
                mat4 rot = mat4(cos(a_rotation), -sin(a_rotation), 0, 0,
                                sin(a_rotation), cos(a_rotation), 0, 0,
                                0, 0, 1, 0, 0, 0, 0, 1);
                vec4 anchor = $transform(vec4(a_pos, 1.0));
                vec4 offset = vec4($text_scale(rot*vec4(a_position,0.0,1.0)).xyz,0.0);
                gl_Position = anchor + offset*anchor.w;
                v_texcoord = a_texcoord;
                v_color = $color;
            }
        """,
        "fragment": TextVisual._shaders["fragment"],
    }


BillboardText = create_visual_node(BillboardTextVisual)


class KeplerVisual(Visual):
    def __init__(self, data, indices=None, mode=None):
        mode = mode or ("points" if indices is None else "lines")
        super().__init__(vcode=VERTEX, fcode=POINT_FRAGMENT if mode == "points" else LINE_FRAGMENT)
        self._draw_mode = mode
        self._index_buffer = None if indices is None else gloo.IndexBuffer(indices)
        self.buffer = gloo.VertexBuffer(data)
        self.shared_program.bind(self.buffer)
        self.shared_program["u_days"] = 0.0
        self.shared_program["u_log"] = 1.0
        self.shared_program["u_pixel_scale"] = 1.0
        self.shared_program["u_pick"] = 0.0
        self.set_gl_state("translucent", depth_test=True, depth_mask=False,
                          blend=True, blend_func=("src_alpha", "one_minus_src_alpha"))
        self.freeze()

    def _prepare_transforms(self, view):
        view.view_program.vert["transform"] = view.transforms.get_transform()

    def _prepare_draw(self, view):
        view.view_program["u_pixel_scale"] = view.transforms.pixel_scale

    def set_time(self, days):
        self.shared_program["u_days"] = float(days)
        self.update()

    def set_log(self, enabled):
        self.shared_program["u_log"] = float(enabled)
        self.update()

    def set_data(self, data):
        self.buffer.set_data(data)
        self.update()

    def set_indices(self, indices):
        self._index_buffer.set_data(indices)
        self.visible = bool(len(indices))
        self.update()

    def set_id_pass(self, enabled):
        self.shared_program["u_pick"] = float(enabled)
        self.set_gl_state(depth_test=True, depth_mask=enabled, blend=not enabled,
                          blend_func=("src_alpha", "one_minus_src_alpha"), dither=not enabled)


KeplerNode = create_visual_node(KeplerVisual)


class MeasuredCanvas(scene.SceneCanvas):
    """Occasional synchronized samples include actual GPU work, excluding buffer swaps."""
    def __init__(self, *args, **kwargs):
        self.render_observer = None
        self.last_probe = 0.
        self.warmup_draws = 8
        super().__init__(*args, **kwargs)

    def on_draw(self, event):
        now = time.perf_counter()
        probe = self.render_observer is not None and now-self.last_probe >= .1
        if self.warmup_draws:
            self.warmup_draws -= 1
            probe = False
        if probe:
            # Drain older frames before starting; finish this frame before reporting it.
            self.context.finish()
            start = time.perf_counter()
        super().on_draw(event)
        if probe:
            self.context.finish()
            finished = time.perf_counter()
            self.last_probe = finished
            self.render_observer((finished-start)*1000, finished)


def choose_trails(records, maximum=650):
    """Deterministic, balanced per-group sampling; avoids main-belt domination."""
    selected = []
    groups = sorted({row["group"] for row in records})
    for group in groups:
        members = np.array([i for i, row in enumerate(records) if row["group"] == group])
        count = min(len(members), maximum // len(groups))
        selected.extend(members[np.linspace(0, len(members)-1, count, dtype=int)].tolist())
    return np.array(selected, dtype=int)


PLANET_SIZES = np.array([7, 9, 10, 8, 16, 14, 11, 11])


def nearest_hit(projected, screen_pos, radius, allowed=None):
    """Find a visible marker near the click, ignoring invalid/behind-eye points."""
    if not len(projected):
        return None
    valid = np.isfinite(projected).all(axis=1) & (projected[:, 3] > 0)
    if allowed is not None:
        valid &= allowed
    distance = np.full(len(projected), np.inf)
    xy = projected[valid, :2]/projected[valid, 3:4]
    distance[valid] = np.linalg.norm(xy-np.asarray(screen_pos), axis=1)
    index = int(np.argmin(distance))
    return index if distance[index] < radius else None


class AtlasScene:
    def __init__(self, snapshot):
        self.snapshot = snapshot
        self.elements = Elements.from_records(snapshot.records)
        self.logarithmic = True
        self.days = 0.0
        self.selected = None
        self.selected_planet = None
        self.selected_external = None
        self.enabled = {row["group"] for row in snapshot.records}
        self.canvas = MeasuredCanvas(keys=None, bgcolor=BACKGROUND, size=(1100, 850),
                                        config={"samples": 4}, show=False)
        self.view = self.canvas.central_widget.add_view()
        self.camera = OrbitCamera(fov=38, elevation=38, azimuth=-28,
                                                    up="+z", center=(0, 0, 0))
        self.view.camera = self.camera
        self.camera.set_range(x=(-17, 17), y=(-17, 17), z=(-5, 5))
        self.orbit_camera = self.camera
        self.fly_camera = NavigationCamera()
        self.flying = False
        self.colors = np.array([rgba(COLORS.get(row["class"], "#e6dfcf"), .65)
                                for row in snapshot.records])
        diameters = np.array([row["diameter"] or 0 for row in snapshot.records])
        sizes = np.where(diameters > 0, np.clip(1.2+np.log1p(diameters)*.4, 1.2, 5), 1.4)
        overview_data = orbital_buffer(self.elements, snapshot.reference_jd, self.colors, sizes)
        self.prepared = getattr(snapshot, "prepared", None)
        self.overview_indices = {str(row["spkid"]): i for i, row in enumerate(snapshot.records)}
        self.point_data = self.prepared.vertices if self.prepared else overview_data
        self.point_groups = (self.prepared.groups if self.prepared else np.array([
            GROUP_NAMES.index(row["group"]) for row in snapshot.records], dtype=np.uint8))
        self.group_counts = np.bincount(self.point_groups, minlength=len(GROUP_NAMES))
        self.detail = AdaptiveDetail(len(self.point_data))
        self.allowed_indices = np.arange(len(self.point_data), dtype=np.uint32)
        self.visible_indices = self.allowed_indices[:self.detail.count]
        self.points = KeplerNode(self.point_data, indices=self.visible_indices, mode="points",
                                parent=self.view.scene)
        self.last_idle_probe = 0.
        self.canvas.render_observer = self.detail.observe
        self.trail_ids = choose_trails(snapshot.records)
        samples = 72
        base = overview_data[self.trail_ids]
        self.trail_data = np.repeat(base, samples)
        fractions = np.linspace(1, 0, samples)
        ages = np.minimum(90/self.elements.n[self.trail_ids], 3652.5)
        self.trail_data["a_age"] = (ages[:, None]*fractions).ravel()
        self.trail_alpha = np.tile(np.linspace(.008, .24, samples), len(base))
        self.trail_data["a_color"][:, 3] = self.trail_alpha
        pairs = np.arange(len(self.trail_data)).reshape(-1, samples)
        indices = np.stack([pairs[:, :-1], pairs[:, 1:]], axis=-1).ravel().astype(np.uint32)
        self.trails = KeplerNode(self.trail_data, indices=indices, parent=self.view.scene)
        self.planet_elements = Elements.from_records([p["elements"] for p in snapshot.planets])
        self.planet_colors = np.array([rgba(COLORS[p["name"]]) for p in snapshot.planets])
        self.planet_orbits = []
        for i in range(8):
            line = scene.visuals.Line(map_distance(self.planet_elements.orbit(i), True),
                                      color=rgba(COLORS[snapshot.planets[i]["name"]], .26),
                                      width=1, method="gl", parent=self.view.scene)
            self.planet_orbits.append(line)
        self.planet_markers = scene.visuals.Markers(parent=self.view.scene, spherical=True)
        self.labels = BillboardText(text=[p["label"] for p in snapshot.planets],
                                        color="#e6dfcf", font_size=9, anchor_x="left",
                                        anchor_y="bottom", parent=self.view.scene)
        self.sun = scene.visuals.Markers(parent=self.view.scene)
        self.sun.set_data(pos=np.zeros((1, 3)), size=18, face_color=SUN, edge_width=0)
        self.sun_halo = scene.visuals.Markers(parent=self.view.scene)
        self.sun_halo.set_data(pos=np.zeros((1, 3)), size=40,
                               face_color=rgba(SUN, .055), edge_width=0)
        self.rings = scene.visuals.Line(parent=self.view.scene, method="gl", width=1)
        self.ring_labels = BillboardText(color="#465866", font_size=8,
                                             anchor_x="left", parent=self.view.scene)
        self.selection_orbit = scene.visuals.Line(parent=self.view.scene, method="gl",
                                                  color="#ffffff", width=1.5)
        self.selection_marker = scene.visuals.Markers(parent=self.view.scene)
        self.draw_times = []
        self.canvas.events.draw.connect(self._on_draw)
        self._last_day = None
        self.set_time(0)
        self._update_rings()

    def _on_draw(self, event):
        self.draw_times.append(time.perf_counter())
        self.draw_times = self.draw_times[-120:]

    @property
    def fps(self):
        if len(self.draw_times) < 2:
            return 0
        span = self.draw_times[-1] - self.draw_times[0]
        return (len(self.draw_times)-1)/span if span else 0

    def set_time(self, days):
        if days == self._last_day:
            return
        self._last_day = days
        self.days = days
        self.points.set_time(days)
        self.trails.set_time(days)
        jd = self.snapshot.reference_jd + days
        pos = np.array([interpolate_vectors(p["vectors"], jd) for p in self.snapshot.planets])
        pos = map_distance(pos, self.logarithmic)
        self.planet_positions = pos
        self.planet_markers.set_data(pos=pos, size=PLANET_SIZES,
                                     face_color=self.planet_colors, edge_width=0)
        self.labels.pos = pos + np.array([.16, 0, .16])
        self._update_selection()

    def _update_rings(self):
        radii = [1, 3, 5, 10, 20, 40, 80] if self.logarithmic else [1, 5, 10, 20, 30, 40]
        theta = np.linspace(0, 2*np.pi, 160)
        paths, labels = [], []
        for r in radii:
            ring = np.column_stack([r*np.cos(theta), r*np.sin(theta), np.zeros_like(theta)])
            paths.append(map_distance(ring, self.logarithmic))
            labels.append(map_distance(np.array([r, 0., 0.]), self.logarithmic))
        positions = np.concatenate(paths)
        connect = np.ones(len(positions), dtype=bool)
        connect[np.arange(1, len(radii)+1)*len(theta)-1] = False
        self.rings.set_data(pos=positions, color=rgba("#304553", .26), connect=connect)
        self.ring_labels.text = [f"{r} UA" for r in radii]
        self.ring_labels.pos = np.array(labels)

    def set_log(self, enabled):
        self.logarithmic = enabled
        self.points.set_log(enabled)
        self.trails.set_log(enabled)
        for i, line in enumerate(self.planet_orbits):
            line.set_data(pos=map_distance(self.planet_elements.orbit(i), enabled))
        self._update_rings()
        self._last_day = None  # Same date, but planet/selection display coordinates must change.
        self.set_time(self.days)
        if self.selected_planet is not None:
            self.select_planet(self.selected_planet)
        elif self.selected_external is not None:
            self.selection_orbit.set_data(pos=map_distance(self.selected_external.orbit(0), enabled))
        if self.flying:
            self.enter_flight()
        else:
            self.preset("atlas")

    def filter_groups(self, enabled):
        self.enabled = enabled
        visible = np.array([row["group"] in enabled for row in self.snapshot.records])
        codes = [GROUP_NAMES.index(group) for group in enabled]
        self.allowed_indices = np.flatnonzero(np.isin(self.point_groups, codes)).astype(np.uint32)
        self.detail.set_maximum(len(self.allowed_indices), time.perf_counter())
        self.apply_detail()
        self.trail_data["a_color"][:, 3] = np.repeat(visible[self.trail_ids], 72)*self.trail_alpha
        self.trails.set_data(self.trail_data)
        if self.selected is not None and not visible[self.selected]:
            self.select(None)

    @property
    def visible_count(self):
        return len(self.visible_indices)

    def apply_detail(self):
        self.visible_indices = self.allowed_indices[:self.detail.count]
        self.points.set_indices(self.visible_indices)

    def update_detail(self, now):
        if self.detail.update(now):
            self.apply_detail()
        # A quiet scene still needs real render samples, rather than inflated idle FPS.
        if now-self.last_idle_probe >= .1:
            self.canvas.update()
            self.last_idle_probe = now

    def select(self, index):
        self.selected = index
        self.selected_planet = None
        self.selected_external = None
        self.selection_orbit.visible = index is not None
        self.selection_marker.visible = index is not None
        if index is not None:
            self.selection_orbit.set_data(pos=map_distance(self.elements.orbit(index),
                                                           self.logarithmic))
            self._update_selection()

    def select_planet(self, index):
        self.selected = None
        self.selected_planet = index
        self.selected_external = None
        self.selection_orbit.visible = True
        self.selection_marker.visible = True
        self.selection_orbit.set_data(pos=map_distance(self.planet_elements.orbit(index),
                                                       self.logarithmic))
        self._update_selection()

    def select_record(self, record):
        """Display an indexed catalogue object even outside the overview cloud."""
        self.select(None)
        if not record.get("renderable"):
            return
        self.selected_external = Elements.from_records([record])
        self.selection_orbit.visible = True
        self.selection_marker.visible = True
        self.selection_orbit.set_data(pos=map_distance(self.selected_external.orbit(0), self.logarithmic))
        self._update_selection()

    def _update_selection(self):
        if self.selected_external is not None:
            point = self.selected_external.positions(self.snapshot.reference_jd+self.days)
            self.selection_marker.set_data(pos=map_distance(point, self.logarithmic), size=14,
                                            face_color=rgba("#ffffff", .12),
                                            edge_color="#ffffff", edge_width=1.5)
        elif self.selected_planet is not None:
            index = self.selected_planet
            self.selection_marker.set_data(pos=self.planet_positions[index:index+1],
                                            size=float(PLANET_SIZES[index]+8),
                                            face_color=rgba("#ffffff", .12),
                                            edge_color="#ffffff", edge_width=1.5)
        elif self.selected is not None:
            point = self.elements.take([self.selected]).positions(self.snapshot.reference_jd+self.days)
            self.selection_marker.set_data(pos=map_distance(point, self.logarithmic), size=14,
                                            face_color=rgba("#ffffff", .12),
                                            edge_color="#ffffff", edge_width=1.5)

    def preset(self, name):
        self.exit_flight()
        self.camera.center = (0, 0, 0)
        self.camera.elevation = 90 if name == "top" else 38
        self.camera.azimuth = -28
        radius = {"inner": 6., "outer": 38., "atlas": 80., "top": 80.}[name]
        extent = 4*np.log1p(radius) if self.logarithmic else radius
        self.camera.set_range(x=(-extent, extent), y=(-extent, extent),
                              z=(-extent*.3, extent*.3), margin=.03)
        self.camera.scale_factor *= .77

    def enter_flight(self):
        self.flying = True
        self.orbit_camera.interactive = False
        self.camera = self.fly_camera
        self.view.camera = self.camera
        self.camera.stop()
        self.camera.interactive = True
        radius = float(map_distance(np.array([2.7, 0., 0.]), self.logarithmic)[0])
        self.camera.look_at([0, -radius, radius*.16], [0, 0, 0])
        self.camera.scale_factor = 1.0

    def exit_flight(self):
        self.fly_camera.stop()
        self.fly_camera.interactive = False
        self.flying = False
        self.camera = self.orbit_camera
        self.orbit_camera.interactive = True
        if self.view.camera is not self.orbit_camera:
            self.view.camera = self.orbit_camera

    def pick(self, screen_pos):
        """CPU projection only on clicks, not every frame; respect visible layers."""
        transform = self.view.scene.node_transform(self.canvas.scene)
        # Planets have larger visible markers; prioritize them over the dense
        # asteroid cloud so a click on Earth cannot select a nearby minor body.
        planet = nearest_hit(transform.map(self.planet_positions), screen_pos, 12)
        if planet is not None:
            return "planet", planet
        if getattr(self, "prepared", None) is not None:
            return self.pick_gpu(screen_pos)
        physical = self.elements.positions(self.snapshot.reference_jd+self.days)
        displayed = map_distance(physical, self.logarithmic)
        projected = transform.map(displayed)
        allowed = np.array([row["group"] in self.enabled for row in self.snapshot.records])
        if hasattr(self, "visible_indices"):
            drawn = np.zeros(len(allowed), dtype=bool)
            drawn[self.visible_indices] = True
            allowed &= drawn
        index = nearest_hit(projected, screen_pos, 12, allowed)
        return ("asteroid", index) if index is not None else None

    def pick_gpu(self, screen_pos):
        if not self.visible_count:
            return None
        # An ID pass with a small pixel read avoids propagating a million orbits on CPU.
        x, y = screen_pos
        width, height = self.canvas.size
        left, top = max(0, int(x)-12), max(0, int(y)-12)
        right, bottom = min(width, int(x)+13), min(height, int(y)+13)
        if right <= left or bottom <= top:
            return None
        nodes = [self.trails, self.planet_markers, self.labels, self.sun, self.sun_halo,
                 self.rings, self.ring_labels, self.selection_orbit, self.selection_marker,
                 *self.planet_orbits]
        visibility = [node.visible for node in nodes]
        try:
            for node in nodes:
                node.visible = False
            self.points.set_id_pass(True)
            # Keep the full viewport: shrinking the FBO changes ViewBox/camera transforms.
            # Read only the small physical-pixel rectangle around the click (GL origin below).
            scale = self.canvas.pixel_scale
            crop = (int(left*scale), int((height-bottom)*scale),
                    int((right-left)*scale), int((bottom-top)*scale))
            image = self.canvas.render(crop=crop, bgcolor="black")
        finally:
            self.points.set_id_pass(False)
            for node, visible in zip(nodes, visibility):
                node.visible = visible
        ids = image[:, :, 0].astype(np.uint32) + image[:, :, 1].astype(np.uint32)*256 + \
            image[:, :, 2].astype(np.uint32)*65536
        candidates = np.unique(ids[(ids > 0) & (ids <= self.prepared.count)])-1
        if not len(candidates):
            return None
        # Compare marker centers, rather than letting a larger marker's edge win a click.
        physical = prepared_positions(self.point_data[candidates], self.days)
        transform = self.view.scene.node_transform(self.canvas.scene)
        projected = transform.map(map_distance(physical, self.logarithmic))
        nearest = nearest_hit(projected, screen_pos, 12)
        if nearest is None:
            return None
        index = int(candidates[nearest])
        spkid = str(self.prepared.spkids[index])
        if spkid in self.overview_indices:
            return "asteroid", self.overview_indices[spkid]
        return "catalog", spkid
