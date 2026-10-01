from types import SimpleNamespace

import numpy as np
from vispy.util import keys

from solar_atlas.navigation import NavigationCamera, OrbitCamera


def test_brief_keypress_moves_immediately_and_release_stops():
    camera = NavigationCamera()
    camera.look_at([0, -5, 1], [0, 0, 0])
    camera.interactive = True
    camera.scale_factor = 1
    before = np.array(camera.center)
    camera.set_key("W", True)
    camera.set_key("W", False)
    assert np.linalg.norm(np.array(camera.center)-before) > .05
    after = np.array(camera.center)
    camera.advance(.1)
    np.testing.assert_allclose(camera.center, after)
    camera.stop()


def drag(camera, dx, dy, modifiers=(), button=3):
    camera.view_changed = camera._update_camera_pos if isinstance(camera, OrbitCamera) else lambda: None
    camera._viewbox = SimpleNamespace(size=(800, 600))
    camera.viewbox_mouse_event(SimpleNamespace(type="mouse_press", handled=False, buttons=[button],
        mouse_event=SimpleNamespace(modifiers=list(modifiers))))
    move = SimpleNamespace(type="mouse_move", handled=False, buttons=[button], press_event=True,
        mouse_event=SimpleNamespace(modifiers=list(modifiers),
            press_event=SimpleNamespace(pos=np.array([100, 100])),
            pos=np.array([100+dx, 100+dy])))
    camera.viewbox_mouse_event(move)
    assert move.handled
    camera.viewbox_mouse_event(SimpleNamespace(type="mouse_release", handled=False, buttons=[]))
    camera._viewbox = None


def test_middle_drag_translates_orbit_camera_without_rotating():
    camera = OrbitCamera()
    camera.scale_factor = 1
    before = np.array(camera.center)
    orientation = camera.azimuth, camera.elevation
    drag(camera, 120, -60)
    assert np.linalg.norm(np.array(camera.center)-before) > .05
    assert (camera.azimuth, camera.elevation) == orientation


def test_map_left_drag_moves_target_but_keeps_eye_and_zoom_fixed():
    camera = OrbitCamera(fov=38, azimuth=-28, elevation=38, up="+z")
    camera.scale_factor = 20
    camera._actual_distance = 10
    camera._update_camera_pos()
    eye, front, _, _ = camera.frame()
    target = np.array(camera.center)
    zoom = camera.scale_factor, camera.fov, camera._actual_distance
    drag(camera, 120, -60, button=1)
    np.testing.assert_allclose(camera.frame()[0], eye, atol=1e-12)
    assert np.linalg.norm(camera.frame()[1]-front) > .1
    assert np.linalg.norm(np.asarray(camera.center)-target) > 1
    assert (camera.scale_factor, camera.fov, camera._actual_distance) == zoom


def test_map_middle_vertical_preserves_depth_and_apparent_size():
    camera = OrbitCamera(fov=38, azimuth=-28, elevation=38, up="+z")
    camera.scale_factor = 20
    camera._actual_distance = 10
    camera._update_camera_pos()
    eye, front, right, up = camera.frame()
    target = np.array(camera.center)
    zoom = camera.scale_factor, camera.fov, camera._actual_distance
    points = np.array([eye+front*25-right, eye+front*25+right])
    camera._projection.set_perspective(camera.fov, 4/3, .002, 2000)
    before_view = camera.transform.imap(points)
    before_clip = camera._projection.map(before_view)
    before_screen = before_clip[:, :2]/before_clip[:, 3:4]
    drag(camera, 0, -100)
    eye_delta = camera.frame()[0]-eye
    target_delta = np.asarray(camera.center)-target
    np.testing.assert_allclose(eye_delta, target_delta, atol=1e-12)
    np.testing.assert_allclose(eye_delta/np.linalg.norm(eye_delta), -up, atol=1e-12)
    assert abs(np.dot(eye_delta, front)) < 1e-12
    np.testing.assert_allclose(camera.frame()[1], front, atol=1e-12)
    assert (camera.scale_factor, camera.fov, camera._actual_distance) == zoom
    after_view = camera.transform.imap(points)
    after_clip = camera._projection.map(after_view)
    after_screen = after_clip[:, :2]/after_clip[:, 3:4]
    np.testing.assert_allclose(after_view[:, 2], before_view[:, 2], atol=1e-12)
    np.testing.assert_allclose(after_screen[1]-after_screen[0],
                               before_screen[1]-before_screen[0], atol=1e-12)
    assert np.linalg.norm(after_screen-before_screen) > .01


def test_horizontal_middle_drag_strafes_without_rotating():
    camera = NavigationCamera()
    camera.look_at([0, -5, 1], [0, 0, 0])
    camera.interactive = True
    camera.scale_factor = 1
    before = np.array(camera.center)
    front, right, _, _ = camera._get_directions()
    drag(camera, 120, 0)
    delta = np.array(camera.center)-before
    assert np.dot(delta, right) < -.5
    assert abs(np.dot(delta, front)) < 1e-12
    np.testing.assert_allclose(camera._get_directions()[0], front)


def test_flight_left_drag_changes_gaze_without_moving_or_zooming():
    camera = NavigationCamera()
    camera.look_at([0, -5, 1], [0, 0, 0])
    camera.interactive = True
    camera.scale_factor = 1
    eye = np.asarray(camera.center)
    front = camera._get_directions()[0].copy()
    zoom = camera.scale_factor, camera.fov
    drag(camera, 120, -60, button=1)
    np.testing.assert_allclose(camera.center, eye)
    assert np.linalg.norm(camera._get_directions()[0]-front) > .1
    assert (camera.scale_factor, camera.fov) == zoom
    camera.stop()


def test_vertical_middle_drag_pans_up_down_without_moving_forward():
    camera = NavigationCamera()
    camera.look_at([0, -5, 1], [0, 0, 0])
    camera.interactive = True
    camera.scale_factor = 1
    before = np.array(camera.center)
    front, _, _, up = camera._get_directions()
    zoom = camera.scale_factor, camera.fov
    drag(camera, 0, -100)
    delta = np.array(camera.center)-before
    assert np.dot(delta, up) < -.5
    assert abs(np.dot(delta, front)) < 1e-12
    np.testing.assert_allclose(camera._get_directions()[0], front)
    assert (camera.scale_factor, camera.fov) == zoom
    drag(camera, 0, 100)
    np.testing.assert_allclose(camera.center, before, atol=1e-12)


def test_shift_middle_drag_changes_height_without_rotating():
    camera = NavigationCamera()
    camera.look_at([0, -5, 1], [0, 0, 0])
    camera.interactive = True
    camera.scale_factor = 1
    before = np.array(camera.center)
    front, _, _, up = camera._get_directions()
    drag(camera, 0, -100, [keys.SHIFT])
    delta = np.array(camera.center)-before
    assert np.dot(delta, up) < -.5
    assert abs(np.dot(delta, front)) < 1e-12
    np.testing.assert_allclose(camera._get_directions()[0], front)
