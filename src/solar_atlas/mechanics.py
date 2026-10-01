"""Heliocentric J2000 ecliptic coordinates in AU, time in JD TDB.

SBDB osculating elements are propagated with a two-body approximation.
The CPU implementation is the reference for the GPU renderer, not an N-body ephemeris.
"""
from dataclasses import dataclass
from functools import cached_property

import numpy as np

TAU = 2 * np.pi


def eccentric_anomaly(mean, eccentricity):
    """Safeguarded Newton solve; supports eccentricities arbitrarily close to one."""
    mean, eccentricity = np.broadcast_arrays(np.asarray(mean, dtype=np.float64),
                                             np.asarray(eccentricity, dtype=np.float64))
    if np.any((eccentricity < 0) | (eccentricity >= 1)):
        raise ValueError("Sólo se admiten órbitas elípticas: 0 ≤ e < 1.")
    mean = mean - TAU * np.floor((mean + np.pi) / TAU)
    lower = np.full(mean.shape, -np.pi)
    upper = np.full(mean.shape, np.pi)
    value = np.where(eccentricity < .8, mean, np.where(mean >= 0, np.pi, -np.pi))
    tolerance = np.maximum(5e-16 * np.abs(mean), 1e-24)
    delta = 1 - eccentricity
    for _ in range(48):
        square = value**2
        difference = np.where(np.abs(value) < .1,
                              value * square * (1/6 - square/120 + square**2/5040
                                                - square**3/362880), value-np.sin(value))
        residual = difference + delta*np.sin(value) - mean
        lower = np.where(residual < 0, value, lower)
        upper = np.where(residual > 0, value, upper)
        candidate = value - residual / (delta + 2*eccentricity*np.sin(value/2)**2)
        candidate = np.where((candidate >= lower) & (candidate <= upper),
                             candidate, (lower + upper) / 2)
        if np.all(np.abs(residual) < tolerance):
            break
        value = np.where(np.abs(residual) < tolerance, value, candidate)
    return value


@dataclass
class Elements:
    a: np.ndarray
    e: np.ndarray
    i: np.ndarray
    om: np.ndarray
    w: np.ndarray
    ma: np.ndarray
    n: np.ndarray
    epoch: np.ndarray

    @classmethod
    def from_records(cls, records):
        return cls(**{field: np.array([float(row[field]) for row in records], dtype=np.float64)
                      for field in cls.__dataclass_fields__})

    def take(self, indices):
        return Elements(**{field: getattr(self, field)[indices]
                           for field in self.__dataclass_fields__})

    def mean_at(self, jd):
        return np.deg2rad(self.ma + self.n * (jd - self.epoch))

    def basis(self):
        return self.basis_vectors

    @cached_property
    def basis_vectors(self):
        """Perifocal unit axes after Rz(Ω) Rx(i) Rz(ω)."""
        om, inc, w = np.deg2rad(self.om), np.deg2rad(self.i), np.deg2rad(self.w)
        co, so, ci, si, cw, sw = np.cos(om), np.sin(om), np.cos(inc), np.sin(inc), \
            np.cos(w), np.sin(w)
        p = np.stack([co*cw-so*sw*ci, so*cw+co*sw*ci, sw*si], axis=-1)
        q = np.stack([-co*sw-so*cw*ci, -so*sw+co*cw*ci, cw*si], axis=-1)
        return p, q

    def positions(self, jd):
        anomaly = eccentric_anomaly(self.mean_at(jd), self.e)
        delta = 1 - self.e
        x = self.a * (delta - 2*np.sin(anomaly/2)**2)
        y = self.a * np.sqrt(delta*(2-delta)) * np.sin(anomaly)
        p, q = self.basis()
        return x[..., None] * p + y[..., None] * q

    def orbit(self, index, samples=384):
        anomaly = np.linspace(0, TAU, samples)
        # One selected orbit must not construct axes for the entire cloud.
        p, q = self.take([index]).basis()
        x = self.a[index] * (np.cos(anomaly) - self.e[index])
        y = self.a[index] * np.sqrt(1 - self.e[index]**2) * np.sin(anomaly)
        return x[:, None] * p[0] + y[:, None] * q[0]


def map_distance(points, logarithmic=False):
    """Display-only radial log1p transform. Physical coordinates remain unchanged."""
    points = np.asarray(points)
    if not logarithmic:
        return points
    radius = np.linalg.norm(points, axis=-1, keepdims=True)
    factor = np.divide(4 * np.log1p(radius), radius,
                       out=np.full_like(radius, 4, dtype=float), where=radius > 0)
    return points * factor


def interpolate_vectors(table, jd):
    """Cubic Hermite interpolation of Horizons positions AND velocities; no extrapolation.

    Table columns: JD TDB, X Y Z (AU), VX VY VZ (AU/day).
    """
    table = np.asarray(table, dtype=np.float64)
    if not table[0, 0] <= jd <= table[-1, 0]:
        raise ValueError("Fecha fuera del intervalo descargado de Horizons.")
    index = min(np.searchsorted(table[:, 0], jd, side="right") - 1, len(table) - 2)
    left, right = table[index], table[index + 1]
    step = right[0] - left[0]
    t = (jd - left[0]) / step
    return ((2*t**3 - 3*t**2 + 1) * left[1:4]
            + (t**3 - 2*t**2 + t) * step * left[4:7]
            + (-2*t**3 + 3*t**2) * right[1:4]
            + (t**3 - t**2) * step * right[4:7])
