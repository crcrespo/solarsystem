"""Live OpenGL/UI checks invoked with --smoke, using actual downloaded records."""
import numpy as np

from .mechanics import Elements, interpolate_vectors, map_distance
from .renderer import KeplerNode, orbital_buffer


def smoke_scene(window):
    from PySide6 import QtCore, QtTest, QtWidgets
    atlas = window.atlas
    snapshot = window.snapshot
    window.raise_()
    window.activateWindow()
    atlas.canvas.native.setFocus()
    QtTest.QTest.qWait(80)
    original_day = window.days
    for enabled in [False, True]:
        window.log_button.setChecked(enabled)
        expected_planets = np.array([interpolate_vectors(planet["vectors"],
                                    snapshot.reference_jd+window.days) for planet in snapshot.planets])
        np.testing.assert_allclose(atlas.planet_positions, map_distance(expected_planets, enabled))
        window.preset("inner")
        image = atlas.canvas.render()
        assert image.shape[0] > 100 and image[:, :, :3].std() > 5, "Escena vacía"
        for day in [-730, 0, 730]:
            window.set_day(day)
            atlas.canvas.render()
    window.filters["MBA"].setChecked(False)
    from .render_data import GROUP_NAMES
    assert not np.any(atlas.point_groups[atlas.visible_indices] == GROUP_NAMES.index("MBA"))
    window.filters["MBA"].setChecked(True)
    window.search.setText("Ceres")
    assert window.results.count() >= 1
    window.choose_result(window.results.item(0))
    assert window.selected_item == ("asteroid", 0)
    window.filters["MBA"].setChecked(False)
    assert window.selected_item is None and atlas.selected is None
    window.filters["MBA"].setChecked(True)
    window.search.setText("Tierra")
    window.choose_result(window.results.item(0))
    assert window.selected_item == ("planet", 2)
    if snapshot.catalog:
        # Search must reach an ellipse excluded from the overview cloud.
        with snapshot.catalog.connect() as connection:
            candidates = connection.execute("SELECT spkid,pdes FROM bodies WHERE renderable=1 "
                                            "AND CAST(pdes AS INTEGER)>1000 LIMIT 5000").fetchall()
        external = next((str(spkid), designation) for spkid, designation in candidates
                        if str(spkid) not in window.display_indices)
        window.select_item("catalog", external[0])
        assert window.selected_item[0] == "catalog" and atlas.selected_external is not None
        assert atlas.selection_marker.visible and atlas.selection_orbit.visible
        window.search.setText("Luna")
        moon = next(window.results.item(i) for i in range(window.results.count())
                    if window.results.item(i).data(QtCore.Qt.ItemDataRole.UserRole)[0] == "satellite")
        window.choose_result(moon)
        assert window.object_title.text() == "Luna" and "Tierra" in window.object_info.text()
        assert atlas.selected_external is None and not atlas.selection_marker.visible
    window.search.clear()
    window.set_day(0)
    window.preset("inner")
    window.select_item("asteroid", 0)
    QtTest.QTest.keyClick(atlas.canvas.native, QtCore.Qt.Key.Key_Escape)
    QtWidgets.QApplication.processEvents()
    assert window.selected_item is None and atlas.selected is None
    window.select_item("asteroid", 0)
    blank = next(QtCore.QPoint(x, y)
                 for y in range(5, atlas.canvas.native.height(), 30)
                 for x in range(5, atlas.canvas.native.width(), 30)
                 if atlas.pick((x, y)) is None)
    QtTest.QTest.mouseClick(atlas.canvas.native, QtCore.Qt.MouseButton.LeftButton,
                          pos=blank)
    assert window.selected_item is None and atlas.selected is None
    window.select_item("asteroid", 0)
    # Verify picking by projecting a known asteroid to the canvas.
    positions = map_distance(atlas.elements.take([0]).positions(snapshot.reference_jd), True)
    transform = atlas.view.scene.node_transform(atlas.canvas.scene)
    projected = transform.map(positions)[0]
    screen = projected[:2]/projected[3]
    picked = atlas.pick(screen)
    assert picked == ("asteroid", 0), f"Selección inesperada: {picked}"
    # Every planet can be selected by its current rendered position.
    for i, point in enumerate(atlas.planet_positions):
        projected = transform.map(point)
        picked = atlas.pick(projected[:2]/projected[3])
        assert picked == ("planet", i), f"Selección planetaria inesperada: {picked}"
        window.select_item(*picked)
        assert atlas.selected_planet == i and atlas.selection_marker.visible
    window.clear_selection()
    assert atlas.selected_planet is None and not atlas.selection_marker.visible

    # Exercise the real GLSL solver independently of the CPU: draw a single object,
    # then compare the brightest pixel with a CPU-predicted projection.
    scene_nodes = [atlas.points, atlas.trails, atlas.planet_markers, atlas.labels,
                   atlas.sun, atlas.sun_halo, atlas.rings, atlas.ring_labels,
                   atlas.selection_orbit, atlas.selection_marker, *atlas.planet_orbits]
    old_visibility = [node.visible for node in scene_nodes]
    for node in scene_nodes:
        node.visible = False
    rows = [snapshot.records[0],
            max(snapshot.records, key=lambda r: r["e"]),
            {"a": 1e6, "e": .9999999, "i": 23., "om": 40., "w": 12.,
             "ma": 0., "n": 1e-9, "epoch": snapshot.reference_jd}]
    try:
        for row in rows:
            elements = Elements.from_records([row])
            data = orbital_buffer(elements, snapshot.reference_jd,
                                  np.array([[1., 1., 1., 1.]], dtype=np.float32), [12])
            node = KeplerNode(data, parent=atlas.view.scene)
            try:
                physical = elements.positions(snapshot.reference_jd)
                displayed = map_distance(physical, True)
                atlas.camera.center = displayed[0]
                atlas.camera.set_range(x=(displayed[0, 0]-2, displayed[0, 0]+2),
                                       y=(displayed[0, 1]-2, displayed[0, 1]+2),
                                       z=(displayed[0, 2]-1, displayed[0, 2]+1))
                image = atlas.canvas.render()
                predicted = transform.map(displayed)[0]
                xy = predicted[:2]/predicted[3] * atlas.canvas.pixel_scale
                bright = image[:, :, :3].sum(axis=2)
                y, x = np.unravel_index(np.argmax(bright), bright.shape)
                error = np.linalg.norm(np.array([x, y])-xy)
                assert error < 10, f"GPU/CPU: error de {error:.1f} píxeles para e={row['e']}"
                assert bright[y, x] > 600, "El shader no produjo el punto esperado"
            finally:
                node.parent = None
    finally:
        for node, visible in zip(scene_nodes, old_visibility):
            node.visible = visible
    window.set_day(original_day)
    window.preset("atlas")
    window.select_item("asteroid", 0)
    QtWidgets.QApplication.processEvents()
    if atlas.prepared:
        smoke_full_detail(window)
    smoke_navigation(window)
    from .black_hole_validation import smoke_lab_switch
    smoke_lab_switch(window)
    print("SMOKE OK: escalas, fechas, capas, búsqueda, selección, shader GPU/CPU y vuelo", flush=True)


def smoke_full_detail(window):
    from .render_data import prepared_positions

    atlas = window.atlas
    original_count = atlas.detail.count
    maximum = len(atlas.allowed_indices)
    try:
        atlas.detail.count = min(300000, maximum)
        atlas.apply_detail()
        first = atlas.visible_indices.copy()
        atlas.detail.count = min(750000, maximum)
        atlas.apply_detail()
        np.testing.assert_array_equal(first, atlas.visible_indices[:len(first)])
        atlas.canvas.render()
        # Round-trip actual GPU identifiers across byte boundaries and near the full limit.
        for index in (0, min(70000, maximum-1), maximum-1):
            atlas.visible_indices = np.array([index], dtype=np.uint32)
            atlas.points.set_indices(atlas.visible_indices)
            position = prepared_positions(atlas.point_data[index:index+1], atlas.days)
            displayed = map_distance(position, atlas.logarithmic)
            atlas.camera.center = displayed[0]
            atlas.camera.set_range(x=(displayed[0, 0]-2, displayed[0, 0]+2),
                                   y=(displayed[0, 1]-2, displayed[0, 1]+2),
                                   z=(displayed[0, 2]-1, displayed[0, 2]+1))
            atlas.canvas.render()
            transform = atlas.view.scene.node_transform(atlas.canvas.scene)
            projected = transform.map(displayed)[0]
            picked = atlas.pick_gpu(projected[:2]/projected[3])
            spkid = str(atlas.prepared.spkids[index])
            expected = (("asteroid", atlas.overview_indices[spkid]) if spkid in atlas.overview_indices
                        else ("catalog", spkid))
            assert picked == expected, f"Identificador GPU {index+1}: {picked}, esperado {expected}"
        enabled = set(atlas.enabled)
        atlas.filter_groups(set())
        assert atlas.visible_count == 0 and not atlas.points.visible
        atlas.filter_groups(enabled)
    finally:
        atlas.detail.count = min(original_count, len(atlas.allowed_indices))
        atlas.apply_detail()
        window.preset("atlas")
    print("SMOKE OK: detalle anidado, filtros sin puntos transparentes e IDs GPU del catálogo completo", flush=True)


def smoke_navigation(window):
    from PySide6 import QtCore, QtGui, QtTest, QtWidgets
    from vispy.io import write_png

    atlas = window.atlas
    native = atlas.canvas.native
    QtTest.QTest.mouseClick(window.fly_button, QtCore.Qt.MouseButton.LeftButton)
    window.raise_()
    window.activateWindow()
    native.setFocus()
    QtTest.QTest.qWait(80)
    QtWidgets.QApplication.processEvents()
    assert atlas.flying and atlas.view.camera is atlas.fly_camera
    assert not window.shortcut.isEnabled(), "Espacio no debe activar la animación en vuelo"
    image = atlas.canvas.render()
    assert image[:, :, :3].std() > 3, "Vista de vuelo vacía"
    camera = atlas.fly_camera
    before = np.array(camera.center)
    focused = QtWidgets.QApplication.focusWidget()
    assert focused is not None
    QtTest.QTest.keyClick(focused, QtCore.Qt.Key.Key_W)
    assert np.linalg.norm(np.array(camera.center)-before) > .05, "Un toque de W no mueve la cámara"
    # Send keys to the focused widget, as the OS does, rather than forcing the canvas.
    before = np.array(camera.center)
    focused = QtWidgets.QApplication.focusWidget()
    assert focused is not None
    QtTest.QTest.keyPress(focused, QtCore.Qt.Key.Key_W)
    QtTest.QTest.qWait(180)
    QtTest.QTest.keyRelease(focused, QtCore.Qt.Key.Key_W)
    assert "W" not in camera._held, f"W sigue pulsada: {camera._held}"
    after = np.array(camera.center)
    ordinary = np.linalg.norm(after-before)
    assert ordinary > .05, "W no mueve la cámara"
    QtTest.QTest.qWait(80)
    np.testing.assert_allclose(camera.center, after, atol=1e-12,
                               err_msg=f"Movimiento tras soltar: {camera._held}, velocidad {camera.scale_factor}")
    QtTest.QTest.keyPress(native, QtCore.Qt.Key.Key_Shift)
    assert "SHIFT" in camera._held, "Mayús no llega a la cámara"
    boosted_start = np.array(camera.center)
    QtTest.QTest.keyPress(native, QtCore.Qt.Key.Key_W)
    # Compare equal immediate steps: real timer intervals vary with GPU scheduling.
    assert np.linalg.norm(np.array(camera.center)-boosted_start) >= camera.scale_factor*.08*3.99, \
        "Mayús no multiplica por cuatro el movimiento"
    QtTest.QTest.qWait(180)
    assert "SHIFT" in camera._held and "W" in camera._held
    QtTest.QTest.keyRelease(native, QtCore.Qt.Key.Key_W)
    QtTest.QTest.keyRelease(native, QtCore.Qt.Key.Key_Shift)
    assert np.linalg.norm(np.array(camera.center)-boosted_start) > camera.scale_factor*.08*4, \
        "No continúa el movimiento acelerado al mantener la tecla"
    height = camera.center[2]
    QtTest.QTest.keyPress(native, QtCore.Qt.Key.Key_E)
    QtTest.QTest.qWait(100)
    QtTest.QTest.keyRelease(native, QtCore.Qt.Key.Key_E)
    assert camera.center[2] > height, "E no sube"
    # Changing focus must cancel movement even if the release happens elsewhere.
    QtTest.QTest.keyPress(native, QtCore.Qt.Key.Key_W)
    window.search.setFocus()
    QtWidgets.QApplication.processEvents()
    stopped = np.array(camera.center)
    QtTest.QTest.qWait(80)
    np.testing.assert_allclose(camera.center, stopped, atol=1e-12,
                               err_msg="La cámara sigue moviéndose al entrar en la búsqueda")
    native.setFocus()
    QtTest.QTest.keyRelease(native, QtCore.Qt.Key.Key_W)
    # Buttons retaining keyboard focus must not swallow flight movement.
    window.trail_check.setFocus()
    before = np.array(camera.center)
    QtTest.QTest.keyPress(window.trail_check, QtCore.Qt.Key.Key_D)
    QtTest.QTest.qWait(150)
    QtTest.QTest.keyRelease(window.trail_check, QtCore.Qt.Key.Key_D)
    assert np.linalg.norm(np.array(camera.center)-before) > .05
    window.search.setFocus()
    before = np.array(camera.center)
    QtTest.QTest.keyClicks(window.search, "wasd")
    QtTest.QTest.qWait(80)
    np.testing.assert_allclose(camera.center, before,
                               err_msg="Escribir WASD en la búsqueda mueve la cámara")
    assert window.search.text() == "wasd"
    window.search.clear()
    native.setFocus()
    # Wheel moves; Shift+wheel adjusts speed.
    speed = camera.scale_factor
    wheel = QtGui.QWheelEvent(QtCore.QPointF(100, 100), QtCore.QPointF(100, 100),
                             QtCore.QPoint(), QtCore.QPoint(0, 120),
                             QtCore.Qt.MouseButton.NoButton, QtCore.Qt.KeyboardModifier.NoModifier,
                             QtCore.Qt.ScrollPhase.NoScrollPhase, False)
    QtWidgets.QApplication.sendEvent(native, wheel)
    assert np.linalg.norm(np.array(camera.center)-before) > .1
    assert camera.scale_factor == speed
    wheel = QtGui.QWheelEvent(QtCore.QPointF(100, 100), QtCore.QPointF(100, 100),
                             QtCore.QPoint(), QtCore.QPoint(0, 120),
                             QtCore.Qt.MouseButton.NoButton, QtCore.Qt.KeyboardModifier.ShiftModifier,
                             QtCore.Qt.ScrollPhase.NoScrollPhase, False)
    QtWidgets.QApplication.sendEvent(native, wheel)
    assert camera.scale_factor > speed
    # Drag-to-look modifies the orientation, not the observer's position.
    front = camera._get_directions()[0].copy()
    QtTest.QTest.mousePress(native, QtCore.Qt.MouseButton.LeftButton, pos=QtCore.QPoint(200, 200))
    QtTest.QTest.mouseMove(native, QtCore.QPoint(300, 230))
    QtTest.QTest.mouseRelease(native, QtCore.Qt.MouseButton.LeftButton, pos=QtCore.QPoint(300, 230))
    QtTest.QTest.qWait(50)
    assert np.linalg.norm(camera._get_directions()[0]-front) > .01, "Arrastrar no gira la vista"
    front = camera._get_directions()[0].copy()
    center = np.array(camera.center)
    QtTest.QTest.mousePress(native, QtCore.Qt.MouseButton.MiddleButton, pos=QtCore.QPoint(200, 200))
    QtTest.QTest.mouseMove(native, QtCore.QPoint(320, 260))
    QtTest.QTest.mouseRelease(native, QtCore.Qt.MouseButton.MiddleButton, pos=QtCore.QPoint(320, 260))
    QtTest.QTest.qWait(50)
    np.testing.assert_allclose(camera._get_directions()[0], front)
    assert np.linalg.norm(np.array(camera.center)-center) > .05, "El botón central no mueve la cámara"
    window.log_button.setChecked(False)
    assert atlas.flying and window.fly_button.isChecked()
    atlas.canvas.render()
    window.log_button.setChecked(True)
    atlas.canvas.render()
    # Save an actual first-person scene for visual review.
    path = window.directory.parent / "exports" / "atlas-flight.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    write_png(str(path), atlas.canvas.render())
    QtTest.QTest.keyClick(native, QtCore.Qt.Key.Key_Escape)
    QtWidgets.QApplication.processEvents()
    assert atlas.flying and window.selected_item is None and atlas.selected is None, \
        "Esc debe quitar la selección sin salir del vuelo"
    window.fly_button.setChecked(False)
    assert not camera._timer.running and not camera._held
    window.fly_button.setChecked(True)
    window.preset("inner")
    assert not atlas.flying and not window.fly_button.isChecked()
    window.preset("atlas")
