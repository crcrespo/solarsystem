"""Native GPU and input validation for the Schwarzschild laboratory."""
import json
import time
from pathlib import Path

import numpy as np
from PySide6 import QtCore, QtGui, QtTest, QtWidgets

from .black_hole_physics import shadow_angle


def smoke_black_hole(window):
    canvas = window.canvas
    assert canvas.table is not None
    canvas.playing = False
    canvas.simulation_time = 0.
    canvas.program['u_time'] = 0.
    window.overview()
    deadline = time.perf_counter()+5
    while canvas.table.radius != 80 and time.perf_counter() < deadline:
        QtTest.QTest.qWait(20)
    image = canvas.render()
    assert image[..., :3].max() > 100, 'El disco no se dibuja'
    canvas.program['u_cinematic'] = 0.
    physical_color = canvas.render()
    assert np.mean(np.abs(image.astype(float)-physical_color)) > .2, 'La paleta cinematográfica no cambia'
    canvas.program['u_cinematic'] = 1.
    window.set_uniform('glow', 0.)
    no_glow = canvas.render()
    assert np.mean(np.abs(image.astype(float)-no_glow)) > .05, 'El resplandor no cambia'
    window.set_uniform('glow', 1.)
    canvas.program['u_doppler'] = 0.
    symmetric = canvas.render()
    assert np.mean(np.abs(image.astype(float)-symmetric)) > .2, 'Doppler no cambia el disco'
    canvas.program['u_doppler'] = 1.
    canvas.program['u_lensing'] = 0.
    flat = canvas.render()
    assert np.mean(np.abs(image.astype(float)-flat)) > 1., 'La lente no cambia el disco'
    canvas.program['u_lensing'] = 1.
    canvas.program['u_disc'] = 0.
    window.set_uniform('glow', 0.)
    shadow = canvas.render()
    height, width = shadow.shape[:2]
    center = shadow[height//2, :, :3]
    dark = np.max(center, axis=1) <= 1
    expected = height/(2*np.tan(canvas.fov/2))*np.tan(shadow_angle(canvas.table.radius))
    measured = np.sum(dark)/2
    assert abs(measured-expected) <= 2, f'Sombra: {measured:.2f} px frente a {expected:.2f} px'
    assert np.max(shadow[height//2, width//2, :3]) == 0
    canvas.program['u_disc'] = 1.
    # An empty cloud must be exactly the unobstructed sky/shadow: no hidden solid disc.
    canvas.set_particles(0.)
    empty_cloud = canvas.render()
    np.testing.assert_array_equal(empty_cloud, shadow,
                                  err_msg='Queda una superficie continua al quitar las partículas')
    window.set_uniform('glow', 1.)
    window.density.setValue(5)
    sparse_count = canvas.cloud.count
    sparse = canvas.render()
    window.density.setValue(55)
    dense_count = canvas.cloud.count
    dense = canvas.render()
    assert sparse_count < dense_count
    assert np.mean(dense[..., :3]) > np.mean(sparse[..., :3]), 'Densidad no cambia la nube'
    window.density.setValue(85)
    original = canvas.render()
    canvas.program['u_time'] = 40.
    moved = canvas.render()
    assert np.mean(np.abs(original.astype(float)-moved)) > .2, 'No cambian las posiciones orbitales'
    canvas.program['u_time'] = 0.
    # Native drag and wheel, rather than changing camera values in place.
    native = canvas.native
    before = canvas.azimuth, canvas.elevation
    QtTest.QTest.mousePress(native, QtCore.Qt.MouseButton.LeftButton, pos=QtCore.QPoint(200, 200))
    QtTest.QTest.mouseMove(native, QtCore.QPoint(300, 225))
    QtTest.QTest.mouseRelease(native, QtCore.Qt.MouseButton.LeftButton, pos=QtCore.QPoint(300, 225))
    QtTest.QTest.qWait(50)
    assert (canvas.azimuth, canvas.elevation) != before, 'Arrastrar no gira la cámara'
    distance = window.distance.value()
    wheel = QtGui.QWheelEvent(QtCore.QPointF(100, 100), QtCore.QPointF(100, 100),
                             QtCore.QPoint(), QtCore.QPoint(0, 120),
                             QtCore.Qt.MouseButton.NoButton, QtCore.Qt.KeyboardModifier.NoModifier,
                             QtCore.Qt.ScrollPhase.NoScrollPhase, False)
    QtWidgets.QApplication.sendEvent(native, wheel)
    assert window.distance.value() < distance, 'La rueda no cambia distancia'
    deadline = time.perf_counter()+5
    while canvas.table.radius != window.distance.value() and time.perf_counter() < deadline:
        QtTest.QTest.qWait(20)
    assert canvas.table.radius == window.distance.value(), 'No se actualiza la tabla'
    window.overview()
    deadline = time.perf_counter()+5
    while canvas.table.radius != 80 and time.perf_counter() < deadline:
        QtTest.QTest.qWait(20)
    assert canvas.table.radius == 80 and canvas.elevation == 12, \
        f'Vista inicial: distancia {canvas.table.radius}, ángulo {canvas.elevation}, selector {window.distance.value()}'
    window.toggle_play()
    old_time = canvas.simulation_time
    QtTest.QTest.qWait(80)
    assert canvas.simulation_time > old_time, 'El disco no anima'
    window.toggle_play()
    old_time = canvas.simulation_time
    QtTest.QTest.qWait(80)
    assert canvas.simulation_time == old_time, 'Pausar no detiene el disco'
    canvas.simulation_time = 0.
    canvas.program['u_time'] = 0.
    # Restore the close, off-centre film framing for the actual performance measurement.
    window.reset_view()
    deadline = time.perf_counter()+5
    while canvas.table.radius != 45 and time.perf_counter() < deadline:
        QtTest.QTest.qWait(20)
    assert canvas.table.radius == 45
    # Report actual render + synchronous readback, not inferred UI FPS.
    for _ in range(5):
        canvas.render()
    timings = []
    for _ in range(30):
        start = time.perf_counter()
        canvas.render()
        timings.append((time.perf_counter()-start)*1000)
    report = {**window.metadata(), 'native_smoke_passed': True,
              'empty_cloud_matches_background': True,
              'particle_density_and_motion_verified': True,
              'film_color_and_hdr_bloom_verified': True,
              'shadow_radius_expected_px': expected, 'shadow_radius_measured_px': measured,
              'shadow_test_radius_rg': 80., 'shadow_test_fov_degrees': 40., 'shadow_test_bloom': False,
              'particle_texture_bytes': canvas.cloud.texture.nbytes,
              'table_bytes': canvas.table.paths.nbytes+canvas.table.ends.nbytes,
              'logical_canvas_size': list(canvas.size), 'physical_canvas_size': list(canvas.physical_size),
              'benchmark': {'frames': len(timings), 'method': 'render and synchronous framebuffer readback',
                            'median_ms': float(np.median(timings)),
                            'p95_ms': float(np.percentile(timings, 95))}}
    path = Path('exports/black-hole-validation.json')
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(report, indent=2)+'\n')
    from vispy.io import write_png
    write_png(str(path.with_name('black-hole-scene.png')), canvas.render())
    print(f'SMOKE OK: partículas sin superficie continua, sombra {measured:.1f}/{expected:.1f} px, lente, Doppler, órbita, '
          f'distancia, pausa · mediana {np.median(timings):.2f} ms', flush=True)
    window.toggle_play()


def smoke_lab_switch(window):
    """Entering/leaving the relativistic scene preserves the loaded atlas and its view."""
    atlas = window.atlas
    state = window.days, window.selected_item, atlas.logarithmic
    window.open_black_hole()
    lab = window.black_hole_window
    deadline = time.perf_counter()+5
    while lab.canvas.table is None and time.perf_counter() < deadline:
        QtTest.QTest.qWait(20)
    assert lab.canvas.table is not None and lab.isVisible()
    table = lab.canvas.table
    lab.close()
    assert not lab.isVisible() and not lab.canvas.timer.running
    window.open_black_hole()
    QtWidgets.QApplication.processEvents()
    assert window.black_hole_window is lab and lab.canvas.table is table
    assert lab.canvas.timer.running
    assert window.atlas is atlas and (window.days, window.selected_item, atlas.logarithmic) == state
    lab.close()
    print('SMOKE OK: pantalla de agujero negro, regreso y reapertura sin perder el atlas', flush=True)
