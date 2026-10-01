from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

from solar_atlas.renderer import AtlasScene, nearest_hit


def picking_scene():
    atlas = AtlasScene.__new__(AtlasScene)
    transform = SimpleNamespace(map=lambda points: np.column_stack([points, np.ones(len(points))]))
    atlas.view = SimpleNamespace(scene=SimpleNamespace(node_transform=lambda _: transform))
    atlas.canvas = SimpleNamespace(scene=object())
    atlas.planet_positions = np.array([[100., 100., 0.]])
    atlas.elements = SimpleNamespace(positions=lambda _: np.array([[101., 100., 0.]]))
    atlas.snapshot = SimpleNamespace(reference_jd=2451545., records=[{"group": "MBA"}])
    atlas.days = 0
    atlas.logarithmic = False
    atlas.enabled = {"MBA"}
    return atlas


def test_planet_click_wins_over_overlapping_asteroid_and_hidden_groups():
    atlas = picking_scene()
    assert atlas.pick([101, 100]) == ("planet", 0)
    atlas.enabled = set()
    assert atlas.pick([100, 100]) == ("planet", 0)


def test_asteroids_remain_selectable_and_empty_click_clears():
    atlas = picking_scene()
    atlas.planet_positions = np.array([[200., 200., 0.]])
    assert atlas.pick([101, 100]) == ("asteroid", 0)
    assert atlas.pick([500, 500]) is None
    atlas.enabled = set()
    assert atlas.pick([101, 100]) is None


def test_pick_ignores_points_behind_camera_and_invalid_projection():
    projected = np.array([[100, 100, 0, -1], [np.nan, 100, 0, 1], [105, 100, 0, 1]])
    assert nearest_hit(projected, [100, 100], 12) == 2
    assert nearest_hit(projected[:2], [100, 100], 12) is None
    assert nearest_hit(np.empty((0, 4)), [100, 100], 12) is None


def test_planet_highlight_tracks_current_position_and_can_be_cleared():
    atlas = picking_scene()
    atlas.selected = 0
    atlas.selected_planet = None
    atlas.selection_orbit = SimpleNamespace(visible=False, set_data=Mock())
    atlas.selection_marker = SimpleNamespace(visible=False, set_data=Mock())
    atlas.planet_elements = SimpleNamespace(orbit=lambda _: np.array([[1., 0, 0], [0, 1., 0]]))
    atlas.select_planet(0)
    assert atlas.selected is None and atlas.selected_planet == 0
    assert atlas.selection_marker.visible and atlas.selection_orbit.visible
    np.testing.assert_allclose(atlas.selection_marker.set_data.call_args.kwargs["pos"],
                               atlas.planet_positions)
    atlas.planet_positions = np.array([[120., 110., 0.]])
    atlas._update_selection()
    np.testing.assert_allclose(atlas.selection_marker.set_data.call_args.kwargs["pos"],
                               atlas.planet_positions)
    atlas.select(None)
    assert atlas.selected_planet is None
    assert not atlas.selection_marker.visible and not atlas.selection_orbit.visible
