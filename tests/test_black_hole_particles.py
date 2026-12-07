import numpy as np

from solar_atlas.black_hole_particles import RINGS, TILTS, build_particle_cloud


def test_orbiting_tracers_keep_radius_and_orbital_plane_without_flattening_the_cloud():
    cloud = build_particle_cloud()
    initial, later = cloud.positions(0), cloud.positions(400)
    assert np.isfinite(later).all()
    np.testing.assert_allclose(np.linalg.norm(initial, axis=1),
                               np.linalg.norm(later, axis=1), rtol=2e-7)
    assert np.linalg.norm(later-initial) > 10
    start = 0
    for layer, tilt in enumerate(TILTS):
        count = np.count_nonzero(cloud.texture[layer*RINGS:(layer+1)*RINGS, :, 2])
        normal = [0, -np.sin(tilt), np.cos(tilt)]
        np.testing.assert_allclose(np.sum(later[start:start+count]*normal, axis=1), 0, atol=1e-6)
        start += count
    assert (initial[:, 2] > .1).any() and (initial[:, 2] < -.1).any()


def test_each_tracer_follows_the_circular_geodesic_period_at_its_radius():
    cloud = build_particle_cloud()
    initial = cloud.positions(0)[0]
    radius = np.linalg.norm(initial)
    period = 2*np.pi*radius**1.5
    np.testing.assert_allclose(cloud.positions(period)[0], initial, atol=1e-5)
    np.testing.assert_allclose(cloud.positions(period/2)[0], -initial, atol=1e-5)
