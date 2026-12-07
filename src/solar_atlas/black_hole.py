"""Independent, interactive Schwarzschild laboratory (PySide6 + GPU ray lookup)."""
import json
import time
from collections import deque
from pathlib import Path

import numpy as np
from PySide6 import QtCore, QtWidgets
from vispy import app, gloo

from .black_hole_particles import LAYERS, OUTER_RADIUS, RINGS, SECTORS, build_particle_cloud
from .black_hole_physics import (
    CRITICAL_IMPACT,
    ISCO,
    build_ray_table,
    camera_basis,
    physical_scales,
)
from .ui import STYLE, label

VERTEX = """
attribute vec2 a_position;
varying vec2 v_uv;
void main() { v_uv=a_position*.5+.5; gl_Position=vec4(a_position,0.,1.); }
"""
FRAGMENT = """
varying vec2 v_uv;
uniform sampler2D u_paths;
uniform sampler2D u_ends;
uniform sampler2D u_particles;
uniform vec2 u_table_size;
uniform vec4 u_mapping;
uniform float u_max_phi;
uniform float u_radius;
uniform vec2 u_resolution;
uniform vec3 u_radial;
uniform vec3 u_right;
uniform vec3 u_up;
uniform float u_fov;
uniform float u_time;
uniform float u_temperature;
uniform float u_doppler;
uniform float u_disc;
uniform float u_lensing;
uniform vec2 u_particle_grid;
uniform float u_outer_radius;
uniform vec2 u_framing;
uniform float u_roll;
uniform float u_cinematic;
const float PI=3.141592653589793;

float hash(vec2 p) { return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453); }
vec3 sky(vec3 direction) {
    vec2 uv=vec2(atan(direction.y,direction.x)/(2.*PI)+.5,
                 asin(clamp(direction.z,-1.,1.))/PI+.5);
    vec2 cell=uv*vec2(1100.,550.);
    vec2 id=floor(cell);
    vec2 point=vec2(hash(id+19.),hash(id+73.));
    float distance=length(fract(cell)-point);
    float width=clamp(length(fwidth(cell))*.25,.035,.4);
    float star=(1.-smoothstep(.04,.04+width,distance))*step(.988,hash(id));
    float band=exp(-pow((direction.z+.22*direction.x)/.16,2.));
    vec3 tint=mix(vec3(.60,.76,1.),vec3(1.,.86,.65),hash(id+31.));
    return vec3(.0001,.00015,.0003)+band*vec3(.0002,.0003,.0005)+star*tint*.65;
}
vec3 thermal_color(float temperature) {
    // Planck spectrum at three visible wavelengths; approximate RGB, no CIE transform.
    vec3 wavelength=vec3(610.,550.,460.);
    vec3 spectrum=pow(vec3(550.)/wavelength,vec3(5.)) /
                  (exp(vec3(14387768.)/(wavelength*max(temperature,500.)))-1.);
    return spectrum/max(max(spectrum.r,spectrum.g),max(spectrum.b,.00001));
}
vec3 particle_light(float radius, vec3 position, float lambda_z, float delay, float layer) {
    float peak=6.*49./36.;
    float normalization=pow(peak,-3.)*(1.-sqrt(6./peak));
    float flux=max(pow(radius,-3.)*(1.-sqrt(6./radius))/normalization,0.);
    float tilt=(layer-1.)*.035;
    vec3 plane_y=vec3(0.,cos(tilt),sin(tilt));
    vec2 plane_point=vec2(position.x,dot(position,plane_y));
    float polar_angle=atan(plane_point.y,plane_point.x);
    float ring=floor((radius-6.)/((u_outer_radius-6.)/u_particle_grid.x));
    float emission=0.;
    // Nearby polar cells hold individual orbital positions and compact luminous kernels.
    // Empty cells emit zero: there is no continuous surface under the particles.
    for (int radial=-1; radial<=1; radial++) {
        float row=ring+float(radial);
        if (row>=0. && row<u_particle_grid.x) {
            float tex_y=(layer*u_particle_grid.x+row+.5)/(3.*u_particle_grid.x);
            float orbit_radius=texture2D(u_particles,vec2(.5/u_particle_grid.y,tex_y)).r;
            float omega=pow(orbit_radius,-1.5);
            float angle=mod(polar_angle-omega*(u_time-delay),2.*PI);
            float sector=floor(angle/(2.*PI)*u_particle_grid.y);
            for (int angular=-1; angular<=1; angular++) {
                float column=mod(sector+float(angular),u_particle_grid.y);
                vec4 tracer=texture2D(u_particles,vec2((column+.5)/u_particle_grid.y,tex_y));
                float phase=tracer.g+omega*(u_time-delay);
                vec2 point=tracer.r*vec2(cos(phase),sin(phase));
                float distance=length(plane_point-point);
                float footprint=clamp(.22*length(fwidth(plane_point)),.003,.018);
                float sigma=sqrt(tracer.a*tracer.a+footprint*footprint);
                if (distance<sigma*3. && tracer.b>0.) {
                    float kernel=exp(-.5*distance*distance/(sigma*sigma));
                    // Preserve integrated emission while filtering subpixel particles.
                    emission+=tracer.b*kernel*tracer.a*tracer.a/(sigma*sigma);
                }
            }
        }
    }
    float shift=sqrt(1.-3./radius)/sqrt(1.-2./u_radius);
    if (u_doppler>.5) shift/=1.-pow(radius,-1.5)*lambda_z;
    float fade=pow(1.-smoothstep(u_outer_radius-8.,u_outer_radius,radius),2.);
    float intensity=flux*pow(shift,4.)*emission*1.5*fade;
    float temperature=u_temperature*pow(max(flux,.00001),.25)*shift;
    vec3 color=thermal_color(temperature);
    // Optional film colour grade, distinct from the relativistic light propagation.
    float heat=clamp((temperature-2000.)/6500.,0.,1.);
    vec3 golden=vec3(1.,.18+.78*heat*heat,.025+.90*heat*heat*heat);
    color=mix(color,golden,u_cinematic);
    return color*intensity;
}
void main() {
    vec2 screen=(v_uv*2.-1.-u_framing)*tan(u_fov*.5);
    screen.x*=u_resolution.x/u_resolution.y;
    screen=mat2(cos(u_roll),sin(u_roll),-sin(u_roll),cos(u_roll))*screen;
    float length_screen=length(screen);
    float alpha=atan(length_screen);
    vec3 tangent=length_screen>1e-7 ? (screen.x*u_right+screen.y*u_up)/length_screen : u_up;
    float impact=u_radius*sin(alpha)/sqrt(1.-2./u_radius);
    vec3 light=vec3(0.);
    if (u_lensing<.5) {
        // Flat-space control image of the same orbital cloud.
        vec3 direction=normalize(-u_radial+screen.x*u_right+screen.y*u_up);
        light=sky(direction);
        if (u_radius*sin(alpha)<2.) light=vec3(0.);
        for (int sheet=0; sheet<3; sheet++) {
            float layer=float(sheet);
            float tilt=(layer-1.)*.035;
            vec3 normal=vec3(0.,-sin(tilt),cos(tilt));
            float denominator=dot(direction,normal);
            if (abs(denominator)>1e-6 && u_disc>.5) {
                float distance=-u_radius*dot(u_radial,normal)/denominator;
                vec3 point=u_radius*u_radial+distance*direction;
                float radius=length(point);
                if (distance>0. && radius>=6. && radius<=u_outer_radius) {
                    light+=particle_light(radius,point,0.,distance,layer);
                }
            }
        }
    } else {
        float value=(alpha-u_mapping.x)/u_mapping.y;
        float asinh_value=sign(value)*log(abs(value)+sqrt(value*value+1.));
        float column=clamp((asinh_value-u_mapping.z)/(u_mapping.w-u_mapping.z),0.,1.);
        float tex_x=(.5+column*(u_table_size.x-1.))/u_table_size.x;
        vec4 terminal=texture2D(u_ends,vec2(tex_x,.5));
        if (impact>5.196152423 && terminal.w>.5) {
            vec2 end_direction=normalize(terminal.yz);
            light=sky(u_radial*end_direction.x+tangent*end_direction.y);
        }
        for (int sheet=0; sheet<3; sheet++) {
            float layer=float(sheet);
            float tilt=(layer-1.)*.035;
            vec3 normal=vec3(0.,-sin(tilt),cos(tilt));
            float phi=mod(atan(-dot(u_radial,normal),dot(tangent,normal))+PI,PI);
            float lambda_z=-impact*dot(cross(u_radial,tangent),normal);
            for (int image=0; image<4; image++) {
                float crossing=phi+float(image)*PI;
                if (u_disc>.5 && crossing<terminal.x && crossing<u_max_phi) {
                    float tex_y=(.5+crossing/u_max_phi*(u_table_size.y-1.))/u_table_size.y;
                    vec2 sample_ray=texture2D(u_paths,vec2(tex_x,tex_y)).rg;
                    float radius=1./max(sample_ray.x,1e-8);
                    if (radius>=6. && radius<=u_outer_radius) {
                        vec3 point=radius*(u_radial*cos(crossing)+tangent*sin(crossing));
                        light+=particle_light(radius,point,lambda_z,sample_ray.y,layer);
                    }
                }
            }
        }
    }
    gl_FragColor=vec4(light,1.); // Linear HDR; tone mapping and lens bloom are separate passes.
}
"""

BRIGHT_FRAGMENT = """
varying vec2 v_uv;
uniform sampler2D u_image;
uniform vec2 u_texel;
uniform float u_exposure;
void main() {
    vec3 color=vec3(0.);
    for (int y=-1; y<=1; y++) for (int x=-1; x<=1; x++) {
        vec3 value=texture2D(u_image,v_uv+vec2(float(x),float(y))*u_texel*1.5).rgb*u_exposure;
        float brightness=max(max(value.r,value.g),value.b);
        color+=value*smoothstep(.65,2.,brightness)/9.;
    }
    gl_FragColor=vec4(color,1.);
}
"""
BLUR_FRAGMENT = """
varying vec2 v_uv;
uniform sampler2D u_image;
uniform vec2 u_direction;
void main() {
    vec3 color=texture2D(u_image,v_uv).rgb*.227027;
    color+=texture2D(u_image,v_uv+u_direction*1.384615).rgb*.316216;
    color+=texture2D(u_image,v_uv-u_direction*1.384615).rgb*.316216;
    color+=texture2D(u_image,v_uv+u_direction*3.230769).rgb*.070270;
    color+=texture2D(u_image,v_uv-u_direction*3.230769).rgb*.070270;
    gl_FragColor=vec4(color,1.);
}
"""
POST_FRAGMENT = """
varying vec2 v_uv;
uniform sampler2D u_image;
uniform sampler2D u_bloom;
uniform vec2 u_texel;
uniform float u_exposure;
uniform float u_glow;
void main() {
    vec3 glow=texture2D(u_bloom,v_uv).rgb*.50;
    glow+=texture2D(u_bloom,v_uv+vec2(8.,0.)*u_texel).rgb*.08;
    glow+=texture2D(u_bloom,v_uv-vec2(8.,0.)*u_texel).rgb*.08;
    glow+=texture2D(u_bloom,v_uv+vec2(0.,8.)*u_texel).rgb*.08;
    glow+=texture2D(u_bloom,v_uv-vec2(0.,8.)*u_texel).rgb*.08;
    glow+=texture2D(u_bloom,v_uv+vec2(14.,0.)*u_texel).rgb*.045;
    glow+=texture2D(u_bloom,v_uv-vec2(14.,0.)*u_texel).rgb*.045;
    glow+=texture2D(u_bloom,v_uv+vec2(0.,14.)*u_texel).rgb*.045;
    glow+=texture2D(u_bloom,v_uv-vec2(0.,14.)*u_texel).rgb*.045;
    vec3 light=texture2D(u_image,v_uv).rgb*u_exposure+glow*u_glow*.16;
    vec3 mapped=1.-exp(-light);
    gl_FragColor=vec4(pow(mapped,vec3(1./2.2)),1.);
}
"""


class RayWorker(QtCore.QThread):
    ready = QtCore.Signal(object)
    failed = QtCore.Signal(str)

    def __init__(self, radius, parent=None):
        super().__init__(parent)
        self.radius = radius

    def run(self):
        try:
            self.ready.emit(build_ray_table(self.radius))
        except Exception as exc:  # noqa: BLE001 - report worker errors to the GUI
            self.failed.emit(str(exc))


class BlackHoleCanvas(app.Canvas):
    def __init__(self, view_changed, zoom_changed):
        super().__init__(keys=None, size=(1100, 760), show=False)
        self.view_changed, self.zoom_changed = view_changed, zoom_changed
        self.table = None
        self.azimuth, self.elevation = -90., 5.
        self.fov = np.radians(20.)
        self.framing = (.85, .32)
        self.roll = np.radians(-8.)
        self.exposure = 2.
        self.glow = 1.
        self._buffers_size = None
        self.simulation_time = 0.
        self.mass = 1e8
        self.speed = 1000.
        self.playing = True
        self.last_tick = time.perf_counter()
        self.timings = deque(maxlen=60)
        self.last_probe = 0.
        self.program = gloo.Program(VERTEX, FRAGMENT)
        quad = np.array([[-1,-1], [1,-1], [-1,1], [1,1]], np.float32)
        self.program['a_position'] = quad
        self.bright = gloo.Program(VERTEX, BRIGHT_FRAGMENT)
        self.blur = gloo.Program(VERTEX, BLUR_FRAGMENT)
        self.post = gloo.Program(VERTEX, POST_FRAGMENT)
        for program in (self.bright, self.blur, self.post):
            program['a_position'] = quad
        self.program['u_fov'] = self.fov
        self.program['u_framing'] = self.framing
        self.program['u_roll'] = self.roll
        self.program['u_cinematic'] = 1.
        self.program['u_particle_grid'] = (RINGS, SECTORS)
        self.program['u_outer_radius'] = OUTER_RADIUS
        self.program['u_time'] = 0.
        self.bright['u_exposure'] = self.exposure
        self.post['u_exposure'] = self.exposure
        self.post['u_glow'] = self.glow
        self.program['u_temperature'] = 5000.
        self.set_particles(.85)
        for name in ('disc', 'doppler', 'lensing'):
            self.program['u_'+name] = 1.
        self.timer = app.Timer(1/60, connect=self.tick, start=True)
        self.update_basis()

    def set_particles(self, density):
        self.cloud = build_particle_cloud(density)
        self.set_current()
        self.program['u_particles'] = gloo.Texture2D(self.cloud.texture, internalformat='rgba32f',
                                                   interpolation='nearest', wrapping='clamp_to_edge')
        self.update()

    def set_table(self, table):
        self.set_current()
        self.table = table
        self.program['u_paths'] = gloo.Texture2D(table.paths, format='rg', internalformat='rg32f',
                                               interpolation='linear', wrapping='clamp_to_edge')
        self.program['u_ends'] = gloo.Texture2D(table.ends[None, ...], internalformat='rgba32f',
                                              interpolation='linear', wrapping='clamp_to_edge')
        self.program['u_table_size'] = table.paths.shape[1::-1]
        self.program['u_mapping'] = table.mapping
        self.program['u_max_phi'] = table.max_phi
        self.program['u_radius'] = table.radius
        self.update()

    def update_basis(self):
        radial, right, up = camera_basis(self.azimuth, self.elevation)
        for name, vector in [('radial', radial), ('right', right), ('up', up)]:
            self.program['u_'+name] = vector.astype(np.float32)
        self.update()

    def tick(self, _):
        now = time.perf_counter()
        dt = min(now-self.last_tick, .1)
        self.last_tick = now
        if self.playing and self.table and self.native.isVisible():
            scales = physical_scales(self.mass)
            self.simulation_time += dt*self.speed/(scales['time_seconds']*
                                                  np.sqrt(1-2/self.table.radius))
            self.program['u_time'] = self.simulation_time
            self.update()

    def on_draw(self, _):
        gloo.set_viewport(0, 0, *self.physical_size)
        gloo.clear(color=(0.002, .003, .007, 1.))
        if self.table:
            self.program['u_resolution'] = self.physical_size
            gloo.set_state(depth_test=False, blend=False)
            probe = time.perf_counter()-self.last_probe > .5
            if probe:
                self.context.finish()
                start = time.perf_counter()
            self.render_pipeline()
            if probe:
                self.context.finish()
                self.last_probe = time.perf_counter()
                self.timings.append((self.last_probe-start)*1000)

    def prepare_buffers(self):
        width, height = self.physical_size
        if self._buffers_size == (width, height):
            return
        self._buffers_size = (width, height)
        small = (max(1, width//4), max(1, height//4))
        self.targets = []
        for w, h in ((width, height), small, small, small):
            texture = gloo.Texture2D(shape=(h, w, 4), format='rgba', internalformat='rgba16f',
                                     interpolation='linear', wrapping='clamp_to_edge')
            self.targets.append((gloo.FrameBuffer(color=texture), texture))
        self.bright['u_image'] = self.targets[0][1]
        self.bright['u_texel'] = (1/width, 1/height)
        self.post['u_image'] = self.targets[0][1]
        self.post['u_bloom'] = self.targets[3][1]
        self.post['u_texel'] = (1/small[0], 1/small[1])

    def render_pipeline(self):
        self.prepare_buffers()
        width, height = self.physical_size
        small = (max(1, width//4), max(1, height//4))
        with self.targets[0][0]:
            gloo.set_viewport(0, 0, width, height)
            self.program.draw('triangle_strip')
        with self.targets[1][0]:
            gloo.set_viewport(0, 0, *small)
            self.bright.draw('triangle_strip')
        self.blur['u_image'] = self.targets[1][1]
        self.blur['u_direction'] = (1/small[0], 0.)
        with self.targets[2][0]:
            self.blur.draw('triangle_strip')
        self.blur['u_image'] = self.targets[2][1]
        self.blur['u_direction'] = (0., 1/small[1])
        with self.targets[3][0]:
            self.blur.draw('triangle_strip')
        gloo.set_viewport(0, 0, width, height)
        self.post.draw('triangle_strip')

    def on_resize(self, _):
        self.update()

    def on_mouse_move(self, event):
        if event.is_dragging and 1 in event.buttons and event.press_event.button == 1:
            delta = np.asarray(event.pos)-np.asarray(event.last_event.pos)
            self.azimuth -= delta[0]*.25
            self.elevation = float(np.clip(self.elevation+delta[1]*.18, 2, 85))
            self.update_basis()
            self.view_changed(self.elevation)

    def on_mouse_wheel(self, event):
        self.zoom_changed(-event.delta[1]*5)


class BlackHoleWindow(QtWidgets.QMainWindow):
    """An embedded scene or standalone lab, with reusable computed rays."""
    def __init__(self, parent=None, embedded=False, on_back=None):
        super().__init__(parent)
        self.embedded, self.on_back = embedded, on_back
        if embedded:
            self.setWindowFlags(QtCore.Qt.WindowType.Widget)
        else:
            self.setWindowFlag(QtCore.Qt.WindowType.Window, True)
        self.setWindowTitle('Solar Atlas · Agujero negro')
        self.setStyleSheet(STYLE)
        self.resize(1500, 920)
        self.setMinimumSize(1000, 720)
        self.worker = None
        self.worker_error = False
        self.cache = {}
        root = QtWidgets.QWidget()
        self.setCentralWidget(root)
        layout = QtWidgets.QVBoxLayout(root)
        layout.setContentsMargins(28, 22, 28, 16)
        heading = QtWidgets.QHBoxLayout()
        titles = QtWidgets.QVBoxLayout()
        titles.addWidget(label('RELATIVIDAD GENERAL  /  02', 'eyebrow'))
        titles.addWidget(label('Sagittarius A*' if embedded else 'Al borde del infinito', 'title'))
        titles.addWidget(label('Centro de la Vía Láctea · Simulación idealizada de la luz.' if embedded
                               else 'La luz revela la geometría del espacio y el tiempo.', 'muted'))
        heading.addLayout(titles)
        heading.addStretch()
        back = QtWidgets.QPushButton('Volver' if embedded else 'Volver al atlas' if parent else 'Cerrar')
        back.clicked.connect(on_back if on_back else self.close)
        heading.addWidget(back)
        layout.addLayout(heading)
        content = QtWidgets.QHBoxLayout()
        layout.addLayout(content, 1)
        view = QtWidgets.QVBoxLayout()
        self.status = label('Preparando las trayectorias de la luz…', 'muted')
        self.canvas = BlackHoleCanvas(self.camera_changed, self.zoom)
        view.addWidget(self.canvas.native, 1)
        view.addWidget(label('Izquierdo + arrastrar: orbitar · Rueda: cambiar distancia · '
                             'La cámara mira al agujero negro.', 'muted'))
        view.addWidget(self.status)
        content.addLayout(view, 1)
        panel = QtWidgets.QFrame()
        panel.setObjectName('panel')
        panel.setMinimumWidth(280)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(308)
        scroll.setWidget(panel)
        controls = QtWidgets.QVBoxLayout(panel)
        controls.setContentsMargins(18, 18, 18, 18)
        controls.setSpacing(9)
        content.addWidget(scroll)
        controls.addWidget(label('EL OBSERVADOR', 'section'))
        self.inclination = self.add_slider(controls, 'Ángulo sobre el disco', 2, 85, 5, '°')
        self.inclination.valueChanged.connect(self.change_inclination)
        self.distance = self.add_slider(controls, 'Distancia', 45, 180, 45, ' r_g')
        self.distance.valueChanged.connect(self.schedule_table)
        reset = QtWidgets.QPushButton('Vista cinematográfica')
        reset.clicked.connect(self.reset_view)
        controls.addWidget(reset)
        general = QtWidgets.QPushButton('Plano general')
        general.clicked.connect(self.overview)
        controls.addWidget(general)
        self.field = self.add_slider(controls, 'Campo de visión', 18, 60, 20, '°')
        self.field.valueChanged.connect(self.change_field)
        controls.addWidget(label('PARTÍCULAS ORBITALES', 'section'))
        self.density = self.add_slider(controls, 'Densidad de partículas', 5, 100, 85, ' %')
        self.density.valueChanged.connect(self.change_density)
        self.exposure = self.add_slider(controls, 'Exposición', 20, 800, 200, ' %')
        self.exposure.valueChanged.connect(lambda value: self.set_uniform('exposure', value/100))
        self.temperature = self.add_slider(controls, 'Temperatura máxima', 4000, 30000, 5000, ' K')
        self.temperature.valueChanged.connect(lambda value: self.set_uniform('temperature', value))
        for title, name in [('Mostrar partículas', 'disc'), ('Doppler relativista', 'doppler'),
                            ('Lente gravitacional', 'lensing'), ('Color cinematográfico', 'cinematic'),
                            ('Resplandor', 'glow')]:
            checkbox = QtWidgets.QCheckBox(title)
            checkbox.setChecked(True)
            checkbox.toggled.connect(lambda enabled, n=name: self.set_uniform(n, float(enabled)))
            controls.addWidget(checkbox)
        controls.addWidget(label('MASA Y TIEMPO', 'section'))
        self.mass = QtWidgets.QComboBox()
        for title, mass in [('10 masas solares', 10.), ('4,30 millones · Sagittarius A*', 4.30e6),
                            ('100 millones de masas solares', 1e8)]:
            self.mass.addItem(title, mass)
        self.mass.setCurrentIndex(2)
        self.mass.currentIndexChanged.connect(self.change_mass)
        controls.addWidget(self.mass)
        self.speed = QtWidgets.QComboBox()
        for factor in (1, 100, 1000, 10000):
            self.speed.addItem(f'Tiempo ×{factor:,}', factor)
        self.speed.setCurrentIndex(2)
        self.speed.currentIndexChanged.connect(lambda: setattr(self.canvas, 'speed', self.speed.currentData()))
        controls.addWidget(self.speed)
        self.play = QtWidgets.QPushButton('Pausar partículas')
        self.play.clicked.connect(self.toggle_play)
        controls.addWidget(self.play)
        self.scales = label('', 'muted', True)
        controls.addWidget(self.scales)
        controls.addStretch()
        controls.addWidget(label('Schwarzschild · sin rotación\nPartículas sintéticas · '
                                  'colores aproximados\nFondo estelar sintético', 'muted', True))
        method = QtWidgets.QPushButton('Física y fuentes')
        method.clicked.connect(self.show_method)
        controls.addWidget(method)
        export = QtWidgets.QPushButton('Guardar imagen')
        export.clicked.connect(self.export_image)
        controls.addWidget(export)
        self.debounce = QtCore.QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.setInterval(180)
        self.debounce.timeout.connect(self.prepare_table)
        self.hud = QtCore.QTimer(self)
        self.hud.setInterval(1000)
        self.hud.timeout.connect(self.update_status)
        self.hud.start()
        self.change_mass()
        QtCore.QTimer.singleShot(0, self.prepare_table)

    @staticmethod
    def add_slider(layout, title, minimum, maximum, value, suffix):
        caption = label(f'{title} · {value:,}{suffix}', 'muted')
        layout.addWidget(caption)
        slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        slider.setRange(minimum, maximum)
        slider.setValue(value)
        slider.caption = caption
        slider.valueChanged.connect(lambda n: caption.setText(f'{title} · {n:,}{suffix}'))
        layout.addWidget(slider)
        return slider

    def set_uniform(self, name, value):
        if name == 'exposure':
            self.canvas.exposure = float(value)
            self.canvas.post['u_exposure'] = float(value)
            self.canvas.bright['u_exposure'] = float(value)
        elif name == 'glow':
            self.canvas.glow = float(value)
            self.canvas.post['u_glow'] = float(value)
        else:
            self.canvas.program['u_'+name] = float(value)
        self.canvas.update()

    def change_field(self, degrees):
        self.canvas.fov = np.radians(degrees)
        self.canvas.program['u_fov'] = self.canvas.fov
        self.canvas.update()

    def change_density(self, value):
        self.canvas.set_particles(value/100)
        self.update_status()

    def camera_changed(self, elevation):
        self.inclination.blockSignals(True)
        self.inclination.setValue(round(elevation))
        self.inclination.blockSignals(False)
        self.inclination.caption.setText(f'Ángulo sobre el disco · {elevation:.0f}°')

    def change_inclination(self, value):
        self.canvas.elevation = float(value)
        self.canvas.update_basis()

    def zoom(self, amount):
        self.distance.setValue(round(self.distance.value()+amount))

    def schedule_table(self, _):
        self.status.setText('Preparando la nueva distancia…')
        self.debounce.start()

    def prepare_table(self):
        radius = self.distance.value()
        if self.worker is not None and self.worker.isRunning():
            return
        if radius in self.cache:
            self.canvas.set_table(self.cache[radius])
            self.update_status()
            return
        self.worker = RayWorker(radius, self)
        self.worker_error = False
        self.worker.ready.connect(self.table_ready)
        self.worker.failed.connect(self.table_failed)
        self.worker.finished.connect(self.worker_finished)
        self.worker.start()

    def table_ready(self, table):
        # Two recent tables, at most ~67 MB of RAM. No persistent bulk data.
        self.cache[table.radius] = table
        while len(self.cache) > 2:
            del self.cache[next(iter(self.cache))]
        if self.distance.value() == table.radius:
            self.canvas.set_table(table)
            self.update_status()

    def worker_finished(self):
        if self.worker_error:
            return
        if self.canvas.table is None or self.canvas.table.radius != self.distance.value():
            self.debounce.start()

    def table_failed(self, text):
        self.worker_error = True
        self.status.setText('No se pudo preparar la luz: '+text)

    def change_mass(self):
        self.canvas.mass = self.mass.currentData()
        scales = physical_scales(self.canvas.mass)
        self.scales.setText(f'Horizonte: {scales["horizon_km"]:,.0f} km\n'
                           'r_g = GM/c² · horizonte = 2 r_g\n'
                           'Esfera de fotones = 3 r_g\nBorde interior del disco = 6 r_g')

    def toggle_play(self):
        self.canvas.playing = not self.canvas.playing
        self.play.setText('Pausar partículas' if self.canvas.playing else 'Reproducir partículas')

    def reset_view(self):
        self.canvas.azimuth = -90.
        self.canvas.elevation = 5.
        self.inclination.setValue(5)
        self.distance.setValue(45)
        self.field.setValue(20)
        self.canvas.framing = (.85, .32)
        self.canvas.roll = np.radians(-8.)
        self.canvas.program['u_framing'] = self.canvas.framing
        self.canvas.program['u_roll'] = self.canvas.roll
        self.canvas.update_basis()

    def overview(self):
        self.canvas.azimuth = -90.
        self.canvas.elevation = 12.
        self.inclination.setValue(12)
        self.distance.setValue(80)
        self.field.setValue(40)
        self.canvas.framing = (0., 0.)
        self.canvas.roll = 0.
        self.canvas.program['u_framing'] = self.canvas.framing
        self.canvas.program['u_roll'] = self.canvas.roll
        self.canvas.update_basis()

    def update_status(self):
        if self.canvas.table is None:
            return
        if self.canvas.table.radius != self.distance.value():
            return
        milliseconds = np.median(self.canvas.timings) if self.canvas.timings else None
        timing = f' · dibujo GPU {milliseconds:.1f} ms' if milliseconds is not None else ''
        self.status.setText(f'{self.canvas.cloud.count:,} partículas orbitales · cámara a '
                            f'{self.canvas.table.radius:g} r_g{timing}')

    def show_method(self):
        box = QtWidgets.QMessageBox(self)
        box.setWindowTitle('Física y fuentes')
        box.setTextFormat(QtCore.Qt.TextFormat.RichText)
        box.setText(
            '<b>Relatividad general: modelo de Schwarzschild, sin rotación.</b><br><br>'
            'Cada píxel sigue una geodésica nula. Integramos u″ + u = 3u² con '
            'u = 1/r en unidades GM/c², y reutilizamos sus trayectorias en GPU. '
            'Incluye lente gravitacional, captura en el horizonte, imágenes del disco, '
            'corrimiento gravitatorio y Doppler de gas en órbitas circulares.<br><br>'
            f'Se dibujan partículas discretas entre 6 y {OUTER_RADIUS:g} r_g, en tres planos ligeramente '
            'inclinados. Cada trazador describe una órbita circular y emite con un perfil '
            'térmico idealizado. Hay espacio vacío entre las partículas, sin una superficie '
            'opaca debajo; sus contribuciones de luz se suman. Es una nube emisiva idealizada, '
            'no una simulación del gas. Las posiciones iniciales y las estrellas son sintéticas. '
            'Los colores aproximan el espectro con tres longitudes de onda. '
            'Color cinematográfico aplica una paleta dorada y Resplandor añade bloom '
            'en HDR, como un efecto de lente de cámara; ambos se pueden desactivar '
            'y no modifican las geodésicas. La exposición adapta el brillo a la pantalla.<br><br>'
            'Observador estático en cada posición: el movimiento de cámara no calcula '
            'aberración ni una órbita de nave. La animación incluye el retraso de propagación '
            'de luz en las partículas. Se calculan hasta dos vueltas y cuatro cruces por '
            'plano; las imágenes de orden superior se omiten.<br><br>'
            'Desactivar lente muestra una comparación sin curvatura; desactivar Doppler '
            'elimina la asimetría por rotación del disco. Esas vistas son controles educativos.<br><br>'
            'Gargantua en Interstellar usa Kerr, con rotación: esta pantalla no implementa '
            'arrastre del espacio-tiempo ni reproduce exactamente la película.<br><br>'
            '<a href="https://arxiv.org/abs/2010.08735">Bruneton: renderizado relativista</a><br>'
            '<a href="https://arxiv.org/abs/1502.03808">James, von Tunzelmann, Franklin y Thorne: Interstellar</a><br>'
            '<a href="https://www.nasa.gov/universe/nasa-visualization-shows-a-black-holes-warped-world/">'
            'NASA: disco y lente gravitacional</a>')
        box.exec()

    def metadata(self):
        return {'model': 'Schwarzschild', 'spin': 0, 'mass_solar': self.canvas.mass,
                'observer': 'static local tetrad; positions changed interactively',
                'radius_rg': self.canvas.table.radius if self.canvas.table else None,
                'azimuth_degrees': self.canvas.azimuth, 'elevation_degrees': self.canvas.elevation,
                'disc_inner_rg': ISCO, 'disc_outer_rg': OUTER_RADIUS, 'critical_impact_rg': CRITICAL_IMPACT,
                'emission': 'optically thin discrete orbital tracers; no continuous surface',
                'particle_count': self.canvas.cloud.count, 'particle_density': self.density.value()/100,
                'particle_grid': {'rings': RINGS, 'sectors': SECTORS, 'planes': LAYERS},
                'fov_degrees': float(np.degrees(self.canvas.fov)),
                'framing_offset': list(self.canvas.framing),
                'camera_roll_degrees': float(np.degrees(self.canvas.roll)),
                'lens_bloom': bool(self.canvas.glow),
                'temperature_peak_kelvin': self.temperature.value(),
                'exposure': self.exposure.value()/100, 'time_multiplier': self.canvas.speed,
                'time_coordinate_rg': self.canvas.simulation_time,
                'controls': {name: float(np.asarray(self.canvas.program['u_'+name]).item())
                             for name in ('disc', 'doppler', 'lensing', 'cinematic')},
                'limitations': 'Synthetic discrete circular tracers, idealized Newtonian thermal emissivity and stars, '
                               'approximate RGB, two-turn ray cutoff; no Kerr or hydrodynamics.'}

    def export_image(self):
        if self.canvas.table is None:
            return
        filename, _ = QtWidgets.QFileDialog.getSaveFileName(self, 'Guardar agujero negro',
                                                          'agujero-negro.png', 'Imagen PNG (*.png)')
        if filename:
            from vispy.io import write_png
            write_png(filename, self.canvas.render())
            Path(filename).with_suffix('.json').write_text(json.dumps(self.metadata(), indent=2))

    def closeEvent(self, event):
        if self.embedded and self.on_back:
            self.on_back()
            event.ignore()
            return
        if self.worker is not None and self.worker.isRunning():
            self.worker.finished.connect(self.close)
            event.ignore()
            return
        self.debounce.stop()
        self.hud.stop()
        self.canvas.timer.stop()
        self.hide()  # Reopening the same window preserves the view and computed rays.
        if self.parent() is None:
            self.canvas.close()
            event.accept()
        else:
            event.ignore()

    def showEvent(self, event):
        self.canvas.last_tick = time.perf_counter()
        self.canvas.timer.start()
        self.hud.start()
        super().showEvent(event)

    def hideEvent(self, event):
        self.canvas.timer.stop()
        self.hud.stop()
        super().hideEvent(event)
