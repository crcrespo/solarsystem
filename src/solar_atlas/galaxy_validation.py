"""Native inputs, real Gaia positions, and round trips through all three scales."""
import json
import time

import numpy as np
from PySide6 import QtCore, QtGui, QtTest, QtWidgets
from vispy.io import write_png

from .galaxy_data import SAGITTARIUS_MASS


def wait_until(condition, seconds=10):
    deadline = time.perf_counter()+seconds
    while not condition() and time.perf_counter() < deadline:
        QtTest.QTest.qWait(20)
    assert condition(), "La escena no quedó lista a tiempo"


def drag(native, button, first, last):
    # Explicit button state avoids macOS QTest.mouseMove depending on OS cursor state.
    for kind, point, changed, held in [
            (QtCore.QEvent.Type.MouseButtonPress, first, button, button),
            (QtCore.QEvent.Type.MouseMove, last, QtCore.Qt.MouseButton.NoButton, button),
            (QtCore.QEvent.Type.MouseButtonRelease, last, button, QtCore.Qt.MouseButton.NoButton)]:
        event = QtGui.QMouseEvent(kind, QtCore.QPointF(*point),
                                 QtCore.QPointF(native.mapToGlobal(QtCore.QPoint(*point))),
                                 changed, held, QtCore.Qt.KeyboardModifier.NoModifier)
        QtWidgets.QApplication.sendEvent(native, event)
        QtTest.QTest.qWait(20)  # VisPy intentionally throttles mouse moves to 10 ms.
    QtTest.QTest.qWait(50)


def smoke_galaxy(window):
    window.open_solar()
    atlas = window.atlas
    window.set_day(47.25)
    window.select_item("planet", 2)
    solar_state = window.days, window.selected_item, atlas.logarithmic
    solar_eye = np.asarray(atlas.camera.center).copy()
    window.open_galaxy()
    page = window.galaxy_page
    world = page.scene
    native = world.canvas.native
    wait_until(lambda: world.gaia is not None or not page.worker.isRunning(), seconds=50)
    assert world.gaia is not None, "No se cargó la muestra real de Gaia"
    assert page.window() is window and window.scene_stack.currentWidget() is page
    page.overview()
    window.raise_()
    window.activateWindow()
    native.setFocus()
    QtTest.QTest.qWait(100)
    image = world.canvas.render()
    assert image[:, :, :3].std() > 4, "La galaxia no se dibuja"
    transform = world.view.scene.node_transform(world.canvas.scene)
    projected = transform.map(world.anchor_positions)
    pixels = projected[:, :2]/projected[:, 3:4]
    for index, name in enumerate(("solar", "black-hole")):
        assert world.pick(pixels[index]) == (name, index), "No se selecciona el destino"
    QtTest.QTest.mouseClick(native, QtCore.Qt.MouseButton.LeftButton,
                           pos=QtCore.QPoint(*pixels[0].astype(int)))
    assert page.selection == ("solar", 0)
    QtTest.QTest.keyClick(native, QtCore.Qt.Key.Key_Escape)
    QtWidgets.QApplication.processEvents()
    assert page.selection is None and not world.selected.visible
    camera = world.orbit_camera
    eye, forward, _, _ = camera.frame()
    before = np.asarray(camera.center).copy()
    distance = camera.distance
    drag(native, QtCore.Qt.MouseButton.MiddleButton, (200, 200), (200, 300))
    movement = np.asarray(camera.center)-before
    assert np.linalg.norm(movement) > .1, "El central vertical no desplaza"
    assert abs(np.dot(movement, forward)) < 1e-9, "El central vertical hace zoom"
    assert camera.distance == distance
    eye = camera.frame()[0].copy()
    drag(native, QtCore.Qt.MouseButton.LeftButton, (200, 200), (290, 235))
    np.testing.assert_allclose(camera.frame()[0], eye, atol=1e-7,
                               err_msg="El izquierdo mueve el observador en lugar de su mirada")
    assert np.linalg.norm(camera.frame()[1]-forward) > .01
    page.flight.setChecked(True)
    QtTest.QTest.qWait(50)
    position = np.asarray(world.fly_camera.center).copy()
    QtTest.QTest.keyPress(native, QtCore.Qt.Key.Key_W)
    QtTest.QTest.qWait(150)
    QtTest.QTest.keyRelease(native, QtCore.Qt.Key.Key_W)
    assert np.linalg.norm(np.asarray(world.fly_camera.center)-position) > .05
    assert not world.fly_camera._held
    np.testing.assert_array_equal(atlas.camera.center, solar_eye,
                                   err_msg="El vuelo galáctico mueve también la cámara solar")
    page.focus("solar")
    QtTest.QTest.qWait(180)
    assert world.observed.visible and len(world.gaia.ids) > 0
    assert world.canvas.render()[:, :, :3].std() > 3
    # A real observed star has a selectable identifier and its own catalogue details.
    projected = transform.map(world.gaia.positions)
    pixels = projected[:, :2]/projected[:, 3:4]
    width, height = world.canvas.size
    candidates = np.flatnonzero((projected[:, 3] > 0) & (pixels[:, 0] > 30) &
                                (pixels[:, 0] < width-30) & (pixels[:, 1] > 30) &
                                (pixels[:, 1] < height-30))
    picked = next((world.pick(pixels[i]) for i in candidates if
                   world.pick(pixels[i]) is not None and world.pick(pixels[i])[0] == "gaia"), None)
    assert picked is not None
    page.select(picked)
    assert str(world.gaia.ids[picked[1]]) in page.object_title.text()
    QtTest.QTest.qWait(450)  # Let wrapped labels and the HUD settle before the visual receipt.
    path = window.directory.parent/"exports"
    path.mkdir(parents=True, exist_ok=True)
    window.grab().save(str(path/"galaxy-near-sun.png"))
    page.enter("solar")
    wait_until(lambda: window.active_scene == "solar")
    assert not page.timer.isActive() and not world.canvas.native.isVisible()
    assert (window.days, window.selected_item, atlas.logarithmic) == solar_state
    assert window.atlas is atlas
    # Actual native double-click followed by release must not cancel the trip.
    window.open_galaxy()
    page.overview()
    world.canvas.render()
    point = transform.map(world.anchor_positions)[1]
    point = QtCore.QPoint(*(point[:2]/point[3]).astype(int))
    QtTest.QTest.mouseDClick(native, QtCore.Qt.MouseButton.LeftButton, pos=point)
    QtTest.QTest.mouseRelease(native, QtCore.Qt.MouseButton.LeftButton, pos=point)
    wait_until(lambda: window.active_scene == "black-hole")
    lab = window.black_hole_window
    wait_until(lambda: lab.canvas.table is not None)
    assert lab.window() is window and not lab.isWindow()
    assert lab.canvas.mass == SAGITTARIUS_MASS
    assert lab.canvas.render()[:, :, :3].std() > 20
    assert not page.timer.isActive()
    table = lab.canvas.table
    lab.close()
    assert window.active_scene == "galaxy" and not lab.canvas.timer.running
    window.open_black_hole()
    assert lab.canvas.table is table and lab.canvas.timer.running
    window.open_galaxy()
    assert not lab.canvas.timer.running
    frozen = lab.canvas.simulation_time
    QtTest.QTest.qWait(100)
    assert lab.canvas.simulation_time == frozen, "La escena oculta sigue animándose"
    # Wheel zoom into the solar anchor crosses the scale boundary too.
    page.focus("solar")
    camera.distance, camera.scale_factor = .036, .026
    wheel = QtGui.QWheelEvent(QtCore.QPointF(200, 200), QtCore.QPointF(200, 200),
                             QtCore.QPoint(), QtCore.QPoint(0, 120),
                             QtCore.Qt.MouseButton.NoButton, QtCore.Qt.KeyboardModifier.NoModifier,
                             QtCore.Qt.ScrollPhase.NoScrollPhase, False)
    QtWidgets.QApplication.sendEvent(native, wheel)
    wait_until(lambda: window.active_scene == "solar")
    assert (window.days, window.selected_item, atlas.logarithmic) == solar_state
    # Measure the complete illustrative cloud, including synchronized framebuffer readback.
    window.open_galaxy()
    page.overview()
    world.detail.count = len(world.cloud.positions)
    world.stars.set_count(world.detail.count)
    world.detail.reset(time.perf_counter())
    for _ in range(5):
        world.canvas.render()
    timings = []
    for _ in range(30):
        start = time.perf_counter()
        world.canvas.render()
        timings.append((time.perf_counter()-start)*1000)
    write_png(str(path/"galaxy-scene.png"), world.canvas.render())
    report = page.metadata()
    report.update(native_smoke_passed=True, three_scales_one_window=True,
                  solar_state_preserved=True, hidden_animations_stopped=True,
                  middle_vertical_pan_not_zoom=True, fixed_eye_left_drag=True,
                  native_flight_verified=True, double_click_trip_verified=True,
                  wheel_scale_transition_verified=True, observed_gaia_selection_verified=True,
                  canvas_physical_pixels=list(world.canvas.physical_size),
                  benchmark={"frames": 30, "median_ms": float(np.median(timings)),
                             "p95_ms": float(np.percentile(timings, 95)),
                             "includes": "render, GPU synchronization and framebuffer readback"})
    (path/"galaxy-validation.json").write_text(json.dumps(report, indent=2))
    page.select(None)
    QtTest.QTest.qWait(450)
    print("SMOKE OK: Vía Láctea, Gaia, vuelo, ratón y viajes entre las tres escalas", flush=True)
