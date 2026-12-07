"""Schwarzschild null geodesics, in units G=M=c=1 (r_g=GM/c²).

Original implementation. Equations and table approach:
https://arxiv.org/abs/2010.08735 (uses horizon units; here the horizon is 2).
The emitter is a circular Keplerian thin disc, not a hydrodynamic simulation.
"""
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from astropy.constants import G, M_sun, c

HORIZON = 2.
PHOTON_SPHERE = 3.
ISCO = 6.
CRITICAL_IMPACT = np.sqrt(27.)
MAX_ALPHA = 1.4
MAX_PHI = 4*np.pi


@lru_cache(maxsize=16)
def physical_scales(mass_solar):
    if not np.isfinite(mass_solar) or mass_solar <= 0:
        raise ValueError("La masa debe ser positiva y finita.")
    rg = (G*M_sun/c**2).to_value("km")*mass_solar
    seconds = (G*M_sun/c**3).to_value("s")*mass_solar
    return {"rg_km": rg, "horizon_km": HORIZON*rg, "time_seconds": seconds}


def impact_parameter(radius, alpha):
    """Launch angle from inward radial direction in a static observer's tetrad."""
    return radius*np.sin(alpha)/np.sqrt(1-2/radius)


def shadow_angle(radius):
    if not np.isfinite(radius) or radius <= PHOTON_SPHERE:
        raise ValueError("El observador debe estar fuera de la esfera de fotones.")
    return np.arcsin(CRITICAL_IMPACT*np.sqrt(1-2/radius)/radius)


def frequency_shift(radius, angular_momentum_z, observer_radius, doppler=True):
    """g=ν_observed/ν_emitted, for circular emitter and static finite-radius observer."""
    radius = np.asarray(radius)
    if np.any(radius < ISCO) or observer_radius <= HORIZON:
        raise ValueError("Emisor fuera de ISCO y observador fuera del horizonte requeridos.")
    denominator = 1-np.asarray(angular_momentum_z)*radius**-1.5 if doppler else 1.
    return np.sqrt(1-3/radius)/(np.sqrt(1-2/observer_radius)*denominator)


def disc_flux(radius):
    """Normalised Newtonian zero-torque thin-disc profile, not Novikov–Thorne."""
    radius = np.asarray(radius, dtype=float)
    safe = np.maximum(radius, ISCO)
    peak = ISCO*49/36
    normalizer = peak**-3*(1-np.sqrt(ISCO/peak))
    return np.maximum(safe**-3*(1-np.sqrt(ISCO/safe))/normalizer, 0.)


def rk4_step(u, velocity, step):
    """Integrate u''=-u+3u²; no weak-field force approximation."""
    def acceleration(x):
        return -x+3*x*x

    k1 = acceleration(u)
    u2 = u+.5*step*velocity
    v2 = velocity+.5*step*k1
    k2 = acceleration(u2)
    u3 = u+.5*step*v2
    v3 = velocity+.5*step*k2
    k3 = acceleration(u3)
    u4 = u+step*v3
    v4 = velocity+step*k3
    k4 = acceleration(u4)
    return (u+step*(velocity+2*v2+2*v3+v4)/6,
            velocity+step*(k1+2*k2+2*k3+k4)/6, (u, u2, u3, u4))


@dataclass
class RayTable:
    radius: float
    angles: np.ndarray
    paths: np.ndarray  # [phi, angle, (1/r, backward Schwarzschild time)]
    ends: np.ndarray  # [angle, (end phi, cos(end phi), sin(end phi), escaped)]
    mapping: tuple  # critical angle, concentration scale, sinh-coordinate min/max
    max_phi: float = MAX_PHI


def build_ray_table(radius=80., angle_count=2048, phi_count=2049):
    """Bounded RAM table, concentrated at the shadow edge; no downloaded assets.

    Integrate in float64; store float32 for GPU interpolation. Only distance changes
    require rebuilding. Orbit, inclination, exposure and mass reuse the same table.
    Truncate after two turns; progressively thinner higher-order images are omitted.
    """
    critical = shadow_angle(radius)
    if radius < 40 or angle_count < 32 or phi_count < 32:
        raise ValueError("Distancia mínima 40 r_g; tabla mínima 32×32.")
    scale = critical*.02
    lower = np.arcsinh((1e-5-critical)/scale)
    upper = np.arcsinh((MAX_ALPHA-critical)/scale)
    angles = critical+scale*np.sinh(np.linspace(lower, upper, angle_count))
    impact = impact_parameter(radius, angles)
    u = np.full(angle_count, 1/radius)
    velocity = np.cos(angles)/impact
    paths = np.zeros((phi_count, angle_count, 2), dtype=np.float32)
    paths[0, :, 0] = u
    ends = np.zeros((angle_count, 4), dtype=np.float32)
    ends[:, 0] = MAX_PHI
    active = np.ones(angle_count, dtype=bool)
    delay = np.zeros(angle_count)
    step = MAX_PHI/(phi_count-1)
    for j in range(1, phi_count):
        ids = np.flatnonzero(active)
        if not len(ids):
            paths[j:] = paths[j-1]
            break
        old = u[ids]
        next_u, next_v, stages = rk4_step(old, velocity[ids], step)
        # dt/dphi = 1/(b u² (1-2u)); endpoint clipping is outside the emitting disc.
        integrands = [1/(impact[ids]*np.clip(x, 1e-6, .499)**2*
                         (1-2*np.clip(x, 1e-6, .499))) for x in stages]
        delay[ids] += step*(integrands[0]+2*integrands[1]+2*integrands[2]+integrands[3])/6
        escaped = next_u <= 0
        captured = next_u >= 1/HORIZON
        finished = escaped | captured
        boundary = np.where(escaped, 0., 1/HORIZON)
        fraction = np.clip((boundary-old)/np.where(next_u != old, next_u-old, 1.), 0, 1)
        terminal = (j-1+fraction)*step
        done = ids[finished]
        ends[done, 0] = terminal[finished]
        ends[done, 1] = np.cos(terminal[finished])
        ends[done, 2] = np.sin(terminal[finished])
        ends[done, 3] = escaped[finished]
        active[done] = False
        u[ids] = np.clip(next_u, 0., 1/HORIZON)
        velocity[ids] = next_v
        paths[j, :, 0] = u
        paths[j, :, 1] = delay
    return RayTable(float(radius), angles, paths, ends, (critical, scale, lower, upper))


def camera_basis(azimuth, elevation):
    az, el = np.radians([azimuth, elevation])
    radial = np.array([np.cos(el)*np.cos(az), np.cos(el)*np.sin(az), np.sin(el)])
    right = np.array([-np.sin(az), np.cos(az), 0.])
    return radial, right, np.cross(radial, right)
