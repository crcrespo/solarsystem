"""First-person navigation with frame-rate-independent movement and no drift."""
from typing import ClassVar

import numpy as np
from vispy import scene
from vispy.util import keys
from vispy.util.quaternion import Quaternion


def drag_move(camera, event, right, up, sensitivity):
    """Middle drag pans across the image plane, preserving viewing depth."""
    if event.type == "mouse_release" and camera._drag_origin is not None:
        camera._drag_origin = None
        event.handled = True
        return True
    if 3 not in event.buttons:
        return False
    if event.type == "mouse_press":
        camera._drag_origin = np.asarray(camera.center).copy()
        camera._drag_axes = (right.copy(), up.copy())
        event.handled = True
        return True
    if event.type == "mouse_move" and camera._drag_origin is not None:
        delta = np.asarray(event.mouse_event.pos)-event.mouse_event.press_event.pos
        right, up = camera._drag_axes
        factor = sensitivity/max(min(camera._viewbox.size), 1)
        camera.center = tuple(camera._drag_origin +
                              (-delta[0]*right+delta[1]*up)*factor)
        event.handled = True
        return True
    return False


class OrbitCamera(scene.cameras.TurntableCamera):
    def __init__(self, **kwargs):
        self._drag_origin = None
        self._drag_axes = None
        self._look_eye = None
        self._look_angles = None
        super().__init__(**kwargs)

    def frame(self):
        """World-space eye and axes, shared by translation and free look."""
        frame = self.transform.map(np.array([[0, 0, 0], [0, 0, -1],
                                              [1, 0, 0], [0, 1, 0]], dtype=float))
        frame = frame[:, :3]/frame[:, 3:4]
        axes = frame[1:]-frame[0]
        axes /= np.linalg.norm(axes, axis=1)[:, None]
        return frame[0], *axes

    def viewbox_mouse_event(self, event):
        if event.handled or not self.interactive:
            return
        eye, _, right, up = self.frame()
        if drag_move(self, event, right, up, self.scale_factor):
            return
        if event.type == "mouse_release" and self._look_eye is not None:
            self._look_eye = None
            event.handled = True
            return
        if 1 in event.buttons and not event.mouse_event.modifiers:
            if event.type == "mouse_press":
                self._look_eye = eye.copy()
                self._look_angles = self.azimuth, self.elevation
            elif event.type == "mouse_move" and self._look_eye is not None:
                delta = np.asarray(event.mouse_event.pos)-event.mouse_event.press_event.pos
                self.azimuth = self._look_angles[0]-delta[0]*.25
                self.elevation = self._look_angles[1]+delta[1]*.25
                # Turntable normally rotates the eye around its target. Move the
                # target instead, preserving the eye and the viewing distance.
                self._update_camera_pos()
                front = self.frame()[1]
                self.center = tuple(self._look_eye+front*self._actual_distance)
            event.handled = True
            return
        super().viewbox_mouse_event(event)


class NavigationCamera(scene.cameras.FlyCamera):
    MOVEMENT: ClassVar[dict[str, tuple[int, int, int]]] = {
        "W": (1, 0, 0), "UP": (1, 0, 0),
        "S": (-1, 0, 0), "DOWN": (-1, 0, 0),
        "D": (0, 1, 0), "RIGHT": (0, 1, 0),
        "A": (0, -1, 0), "LEFT": (0, -1, 0),
        "E": (0, 0, 1), "Q": (0, 0, -1),
    }

    def __init__(self):
        self._held = set()
        self._drag_origin = None
        self._drag_axes = None
        super().__init__(fov=65, up="+z")
        self.auto_roll = False
        self.interactive = False

    def stop(self):
        self._held.clear()
        self._timer.stop()
        self._speed.fill(0)

    def _update_projection_transform(self, fx, fy):
        super()._update_projection_transform(fx, fy)
        # Visibility must not change just because the user changes travel speed.
        self._projection.set_perspective(self.fov, fx/fy, .002, 2000.)

    def look_at(self, eye, target):
        eye, target = np.asarray(eye, dtype=float), np.asarray(target, dtype=float)
        forward = target-eye
        forward /= np.linalg.norm(forward)
        yaw = np.arctan2(forward[0], forward[1])
        elevation = np.arctan2(forward[2], np.linalg.norm(forward[:2]))
        # FlyCamera stores world-to-camera orientation; its forward axis is -Z.
        pitch = Quaternion.create_from_axis_angle(-np.pi/2-elevation, 1, 0, 0)
        heading = Quaternion.create_from_axis_angle(yaw, 0, 0, 1)
        self.rotation1 = pitch*heading
        self.rotation2 = Quaternion()
        self.center = tuple(eye)
        self.view_changed()

    def advance(self, dt):
        if not self.interactive:
            return
        axes = np.zeros(3)
        for key in self._held:
            axes += self.MOVEMENT.get(key, (0, 0, 0))
        length = np.linalg.norm(axes)
        if length:
            axes /= length  # diagonal travel has the same speed
            front, right, _, _ = self._get_directions()
            vertical = np.array([0., 0., 1.])
            direction = front*axes[0] + right*axes[1] + vertical*axes[2]
            distance = np.linalg.norm(direction)
            if distance < 1e-12:
                return
            direction /= distance
            multiplier = 4 if "SHIFT" in self._held else 1
            self.center = tuple(np.asarray(self.center) + direction*self.scale_factor*
                                min(max(dt, 0), .1)*multiplier)

    def on_timer(self, event):
        if not self.interactive:
            self.stop()
            return
        self.advance(event.dt)
        if self._update_from_mouse:
            self._update_from_mouse = False
            self.view_changed()
        if not self._held:
            self._timer.stop()

    def viewbox_key_event(self, event):
        if event.handled or not self.interactive or event.key is None:
            return
        key = event.key.name.upper()
        if key not in self.MOVEMENT and key not in {"SHIFT", "SPACE"}:
            return
        self.set_key(key, event.type != "key_release")
        event.handled = True

    def set_key(self, key, pressed):
        """Accept both native Qt keys and VisPy keys through one movement path."""
        if not self.interactive:
            return
        if not pressed:
            self._held.discard(key)
        elif key == "SPACE":
            self.stop()
        else:
            new_press = key not in self._held
            self._held.add(key)
            # Short physical taps may finish before the next timer tick.
            # Respond immediately, then keep moving while the key remains held.
            if new_press and key in self.MOVEMENT:
                self.advance(.08)
            if not self._timer.running:
                self._timer.start()

    def move_forward(self, distance):
        if self.interactive:
            self.stop()
            front = self._get_directions()[0]
            self.center = tuple(np.asarray(self.center)+front*distance)

    def viewbox_mouse_event(self, event):
        if event.handled or not self.interactive:
            return
        if event.type == "mouse_wheel":
            if keys.SHIFT in event.mouse_event.modifiers:
                self.scale_factor = float(np.clip(self.scale_factor*1.25**event.delta[1], .02, 200))
            else:
                self.move_forward(self.scale_factor*.4*event.delta[1])
            event.handled = True
            return
        if event.type == "mouse_press" and 3 in event.buttons:
            self.stop()
        _, right, _, up = self._get_directions()
        if drag_move(self, event, right, up, self.scale_factor*6):
            return
        # Left drag looks around; middle drag pans horizontally and vertically.
        super().viewbox_mouse_event(event)
