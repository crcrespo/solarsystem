"""Discrete emissive tracers in slightly inclined circular Schwarzschild orbits.

The initial positions are synthetic. This is a visual particle cloud, not gas dynamics.
Packed polar cells let each curved ray find nearby particles in constant GPU time.
"""
from dataclasses import dataclass

import numpy as np

RINGS = 384
SECTORS = 1024
LAYERS = 3
OUTER_RADIUS = 26.
TILTS = np.array([-.035, 0., .035])


@dataclass
class ParticleCloud:
    texture: np.ndarray
    count: int

    def positions(self, coordinate_time=0.):
        """Optional CPU reference; the interactive view moves the tracers on the GPU."""
        points = []
        for layer, tilt in enumerate(TILTS):
            sites = self.texture[layer*RINGS:(layer+1)*RINGS].reshape(-1, 4)
            sites = sites[sites[:, 2] > 0]
            radius, initial_phase = sites[:, 0], sites[:, 1]
            phase = initial_phase+coordinate_time*radius**-1.5
            y = radius*np.sin(phase)
            points.append(np.column_stack((radius*np.cos(phase), y*np.cos(tilt), y*np.sin(tilt))))
        return np.concatenate(points)


def build_particle_cloud(density=.85, seed=4202):
    if not 0 <= density <= 1:
        raise ValueError('La densidad debe estar entre cero y uno.')
    rng = np.random.default_rng(seed)
    spacing = (OUTER_RADIUS-6)/RINGS
    texture = np.empty((LAYERS*RINGS, SECTORS, 4), dtype=np.float32)
    for layer in range(LAYERS):
        # One exact orbital radius per row, randomly offset to avoid regular radial bands.
        radii = 6+(np.arange(RINGS)+rng.uniform(.2, .8, RINGS))*spacing
        phases = (np.arange(SECTORS)[None, :]+rng.uniform(.15, .85, (RINGS, SECTORS)))*2*np.pi/SECTORS
        sites = texture[layer*RINGS:(layer+1)*RINGS]
        sites[..., 0] = radii[:, None]
        sites[..., 1] = phases
        # Coherent, fine streams carried by the same circular orbits as the tracers.
        streams = .45+.55*(.5+.5*np.sin(radii[:, None]*73+
                                       2*np.sin(phases*4)+.7*np.sin(phases*11)))
        brightness = np.exp(rng.uniform(-1., .8, (RINGS, SECTORS)))*streams
        visible = rng.random((RINGS, SECTORS)) < density
        sites[..., 2] = brightness*visible
        sites[..., 3] = rng.uniform(.008, .013, (RINGS, SECTORS))
    return ParticleCloud(texture, int(np.count_nonzero(texture[..., 2])))
