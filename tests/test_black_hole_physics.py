import numpy as np
import pytest

from solar_atlas.black_hole_physics import (
    CRITICAL_IMPACT,
    ISCO,
    MAX_PHI,
    build_ray_table,
    camera_basis,
    disc_flux,
    frequency_shift,
    impact_parameter,
    physical_scales,
    rk4_step,
    shadow_angle,
)


def trace_to_boundary(impact, radius=80., step=.002):
    alpha = np.arcsin(impact*np.sqrt(1-2/radius)/radius)
    u, velocity = 1/radius, np.cos(alpha)/impact
    for j in range(15000):
        following, velocity, _ = rk4_step(u, velocity, step)
        if following <= 0 or following >= .5:
            target = 0. if following <= 0 else .5
            phi = (j+(target-u)/(following-u))*step
            return following <= 0, phi+alpha-np.pi
        u = following
    raise AssertionError('No se alcanzó una frontera')


def test_horizon_photon_sphere_shadow_and_solar_mass_units():
    scales = physical_scales(1.)
    assert scales['horizon_km'] == pytest.approx(2.95325, rel=1e-5)
    assert scales['time_seconds'] == pytest.approx(4.92549e-6, rel=1e-5)
    assert impact_parameter(80, shadow_angle(80)) == pytest.approx(np.sqrt(27))
    assert shadow_angle(1e6)*1e6 == pytest.approx(CRITICAL_IMPACT, rel=2e-6)
    assert physical_scales(1e8)['rg_km']/scales['rg_km'] == 1e8


@pytest.mark.parametrize('mass', [0, -1, np.nan, np.inf])
def test_invalid_mass_is_rejected(mass):
    with pytest.raises(ValueError):
        physical_scales(mass)


def test_photon_sphere_is_an_unstable_circular_null_geodesic():
    u, velocity = 1/3, 0.
    for _ in range(1000):
        u, velocity, _ = rk4_step(u, velocity, .005)
    assert u == pytest.approx(1/3, abs=1e-12)
    assert velocity == pytest.approx(0., abs=1e-12)


def test_null_geodesic_conserves_energy_and_angular_momentum_invariant():
    impact = CRITICAL_IMPACT*1.005
    alpha = np.arcsin(impact*np.sqrt(1-2/80)/80)
    u, velocity = 1/80, np.cos(alpha)/impact
    errors = []
    for _ in range(5500):
        u, velocity, _ = rk4_step(u, velocity, .001)
        errors.append(abs(velocity**2+u**2-2*u**3-1/impact**2))
        if u <= 0:
            break
    assert max(errors) < 1e-12


def test_critical_impact_separates_capture_and_escape():
    assert not trace_to_boundary(CRITICAL_IMPACT*.9999)[0]
    assert trace_to_boundary(CRITICAL_IMPACT*1.0001)[0]


@pytest.mark.parametrize('impact', [500., 1000., 5000.])
def test_weak_field_deflection_matches_einstein_four_over_b(impact):
    escaped, deflection = trace_to_boundary(impact, radius=1e7, step=.001)
    assert escaped
    # Leading 4M/b plus the known second-order Schwarzschild term.
    expected = 4/impact+15*np.pi/(4*impact**2)
    assert deflection == pytest.approx(expected, rel=1e-4)


def test_disc_redshift_beaming_and_zero_torque_inner_edge():
    static = frequency_shift(9., 0., 80.)
    blue, red = frequency_shift(9., 6., 80.), frequency_shift(9., -6., 80.)
    assert blue > static > red > 0
    assert static == pytest.approx(np.sqrt(1-3/9)/np.sqrt(1-2/80))
    assert frequency_shift(9., 6., 80., doppler=False) == static
    assert blue**4 > red**4
    assert disc_flux(ISCO) == 0 and disc_flux(ISCO*49/36) == pytest.approx(1.)
    assert disc_flux(32.) < disc_flux(10.)


def test_lookup_table_matches_capture_criterion_and_is_finite_and_bounded():
    table = build_ray_table(80., angle_count=512, phi_count=1025)
    impact = impact_parameter(table.radius, table.angles)
    resolved = table.ends[:, 0] < MAX_PHI
    np.testing.assert_array_equal(table.ends[resolved, 3] == 1, impact[resolved] > CRITICAL_IMPACT)
    assert np.isfinite(table.paths).all()
    assert (table.paths[..., 0] >= 0).all() and (table.paths[..., 0] <= .5).all()
    assert (np.diff(table.paths[..., 1], axis=0) >= 0).all()
    assert table.paths.nbytes <= 512*1025*8


def test_camera_frame_is_orthonormal_at_both_poles_and_inclinations():
    for azimuth, elevation in [(0, 0), (137, 12), (-90, 85), (20, -90), (0, 90)]:
        radial, right, up = camera_basis(azimuth, elevation)
        basis = np.array([radial, right, up])
        np.testing.assert_allclose(basis@basis.T, np.eye(3), atol=1e-14)
        np.testing.assert_allclose(np.cross(right, up), radial, atol=1e-14)
