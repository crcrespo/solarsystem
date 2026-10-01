import numpy as np
import pytest

from solar_atlas.mechanics import Elements, eccentric_anomaly, interpolate_vectors, map_distance


def orbit(**changes):
    record = {"a": 2., "e": .2, "i": 0., "om": 0., "w": 0., "ma": 0.,
              "n": 1., "epoch": 2451545.}
    record.update(changes)
    return Elements.from_records([record])


def test_perihelion_aphelion_and_closed_period():
    elements = orbit()
    np.testing.assert_allclose(elements.positions(2451545.), [[1.6, 0, 0]], atol=1e-12)
    np.testing.assert_allclose(elements.positions(2451725.), [[-2.4, 0, 0]], atol=1e-12)
    np.testing.assert_allclose(elements.positions(2451905.), [[1.6, 0, 0]], atol=1e-12)


def test_inclination_retains_third_dimension_and_orientation():
    elements = orbit(e=0., i=90., om=90., ma=90.)
    np.testing.assert_allclose(elements.positions(2451545.), [[0, 0, 2]], atol=1e-12)
    p, q = elements.basis()
    np.testing.assert_allclose(np.sum(p*q, axis=1), 0, atol=1e-15)
    np.testing.assert_allclose(np.linalg.norm(p, axis=1), 1)
    np.testing.assert_allclose(np.linalg.norm(q, axis=1), 1)


@pytest.mark.parametrize("e", [0., .5, .95, .999, .9999999])
def test_kepler_residual_for_high_eccentricity(e):
    mean = np.array([-np.pi, -1., -1e-8, 0., 1e-12, 1e-8, .1, np.pi-1e-9])
    solved = eccentric_anomaly(mean, e)
    np.testing.assert_allclose(solved-e*np.sin(solved), mean, atol=3e-15, rtol=1e-8)


def test_near_parabolic_perihelion_does_not_lose_precision():
    elements = orbit(a=1e6, e=.9999999)
    expected = 1e6*(1-.9999999)
    np.testing.assert_allclose(elements.positions(2451545.), [[expected, 0, 0]], atol=1e-12)


def test_unsupported_orbits_are_explicit():
    with pytest.raises(ValueError):
        eccentric_anomaly(1., 1.)


def test_log_scale_preserves_direction_and_origin_and_is_monotonic():
    points = np.array([[0., 0., 0.], [1., 2., 3.], [2., 4., 6.]])
    mapped = map_distance(points, True)
    np.testing.assert_allclose(mapped[0], 0)
    np.testing.assert_allclose(mapped[1]/np.linalg.norm(mapped[1]),
                               points[1]/np.linalg.norm(points[1]))
    assert np.linalg.norm(mapped[2]) > np.linalg.norm(mapped[1])
    np.testing.assert_allclose(map_distance(points), points)


def test_hermite_exact_for_cubic_motion_and_refuses_extrapolation():
    # x=t³, v=3t²; JDs shifted to mimic astronomical epochs.
    table = np.array([[2451545., 0, 0, 0, 0, 0, 0],
                      [2451547., 8, 0, 0, 12, 0, 0]])
    np.testing.assert_allclose(interpolate_vectors(table, 2451546.), [1, 0, 0])
    np.testing.assert_allclose(interpolate_vectors(table, 2451547.), [8, 0, 0])
    with pytest.raises(ValueError):
        interpolate_vectors(table, 2451544.)
