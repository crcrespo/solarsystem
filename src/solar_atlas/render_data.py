"""Persistent immutable graphics data; build from SQLite in bounded batches."""
import hashlib
import json
from dataclasses import dataclass

import numpy as np

from .data import DataError, atomic_bytes
from .mechanics import Elements, eccentric_anomaly
from .palette import COLORS, GROUPS, rgba

BUFFER_TYPE = [("a_elements", np.float32, 4), ("a_p", np.float32, 3),
               ("a_q", np.float32, 3), ("a_color", np.float32, 4),
               ("a_age", np.float32), ("a_size", np.float32), ("a_id", np.float32)]
GROUP_NAMES = tuple(sorted(GROUPS))
SCHEMA = 1


def orbital_buffer(elements, reference_jd, colors, sizes):
    data = np.zeros(len(elements.a), dtype=BUFFER_TYPE)
    mean = elements.mean_at(reference_jd)
    mean -= 2*np.pi*np.floor((mean+np.pi)/(2*np.pi))
    data["a_elements"] = np.column_stack([elements.a, 1-elements.e, mean,
                                          np.deg2rad(elements.n)])
    data["a_p"], data["a_q"] = elements.basis()
    data["a_color"], data["a_size"] = colors, sizes
    data["a_id"] = np.arange(1, len(data)+1, dtype=np.float32)
    return data


def prepared_positions(data, days):
    """Small click-candidate sets use cached axes; never propagate the full cloud on CPU."""
    elements = data["a_elements"].astype(np.float64)
    a, delta, phase, motion = elements.T
    anomaly = eccentric_anomaly(phase+motion*days, 1-delta)
    x = a*(delta-2*np.sin(anomaly/2)**2)
    y = a*np.sqrt(delta*(2-delta))*np.sin(anomaly)
    return x[:, None]*data["a_p"]+y[:, None]*data["a_q"]


@dataclass
class PreparedCloud:
    vertices: np.ndarray
    spkids: np.ndarray
    groups: np.ndarray

    @property
    def count(self):
        return len(self.vertices)


def progressive_order(groups, named, seed=2019):
    """Nested deterministic samples; smaller families receive extra representation."""
    priorities = np.random.default_rng(seed).random(len(groups))
    counts = np.bincount(groups, minlength=len(GROUP_NAMES))
    priorities *= np.sqrt(counts[groups])
    priorities[named > 0] = -1.0-named[named > 0]
    return np.argsort(priorities, kind="stable")


def prepare_cloud(catalog, reference_jd, progress=lambda message: None):
    root = catalog.root / "render-cache"
    root.mkdir(parents=True, exist_ok=True)
    signature = {"schema": SCHEMA, "database": catalog.digest,
                 "reference_jd": reference_jd, "count": catalog.manifest["elliptic_renderable"],
                 "palette": hashlib.sha256(json.dumps(COLORS, sort_keys=True).encode()).hexdigest()}
    count = signature["count"]
    if count > 16777215:
        raise DataError("El catálogo supera el espacio de identificadores de selección de 24 bits.")
    report = root / "manifest.json"
    paths = [root / (name+".npy") for name in ("vertices", "spkids", "groups")]
    types = [np.dtype(BUFFER_TYPE), np.dtype(np.int64), np.dtype(np.uint8)]
    if signature["database"] and report.exists():
        try:
            if json.loads(report.read_text()) == signature:
                arrays = [np.load(path, mmap_mode="r", allow_pickle=False) for path in paths]
                if all(array.shape == (count,) and array.dtype == dtype
                       for array, dtype in zip(arrays, types)):
                    progress(f"Datos gráficos preparados · {count:,} cuerpos")
                    return PreparedCloud(*arrays)
        except (OSError, ValueError):
            pass

    progress(f"Preparando órbitas y colores una sola vez · {count:,} cuerpos…")
    raw_paths = [root / (name+".building.npy") for name in ("vertices", "spkids", "groups")]
    raw = [np.lib.format.open_memmap(path, mode="w+", dtype=dtype, shape=(count,))
           for path, dtype in zip(raw_paths, types)]
    named = np.zeros(count, dtype=np.uint8)
    group_codes = {name: i for i, name in enumerate(GROUP_NAMES)}
    offset = 0
    for records in catalog.iter_records("WHERE renderable=1"):
        end = offset+len(records)
        elements = Elements.from_records(records)
        colors = np.array([rgba(COLORS.get(row["class"], "#e6dfcf"), .65)
                           for row in records])
        diameters = np.array([row["diameter"] or 0 for row in records], dtype=float)
        sizes = np.where(diameters > 0, np.clip(1.2+np.log1p(diameters)*.4, 1.2, 5), 1.4)
        raw[0][offset:end] = orbital_buffer(elements, reference_jd, colors, sizes)
        raw[1][offset:end] = [int(row["spkid"]) for row in records]
        raw[2][offset:end] = [group_codes[row["group"]] for row in records]
        for i, row in enumerate(records, offset):
            designation = str(row["pdes"])
            if designation.isdigit() and 1 <= int(designation) <= 1000:
                named[i] = 2 if designation == "1" else 1
        offset = end
        if offset % 100000 == 0:
            progress(f"Preparando datos gráficos · {offset:,} / {count:,}")
    if offset != count:
        raise DataError("El número de órbitas preparadas no coincide con el catálogo.")
    order = progressive_order(raw[2], named)
    for path, dtype, source in zip(paths, types, raw):
        temporary = path.with_suffix(".tmp.npy")
        destination = np.lib.format.open_memmap(temporary, mode="w+", dtype=dtype, shape=(count,))
        for start in range(0, count, 100000):
            end = min(start+100000, count)
            destination[start:end] = source[order[start:end]]
            if "a_id" in (dtype.names or ()):
                destination["a_id"][start:end] = np.arange(start+1, end+1, dtype=np.float32)
        destination.flush()
        del destination
        temporary.replace(path)
    del raw
    for path in raw_paths:
        path.unlink(missing_ok=True)
    atomic_bytes(report, json.dumps(signature, sort_keys=True).encode())
    progress(f"Caché gráfica lista · {count:,} cuerpos · se reutilizará al abrir")
    return PreparedCloud(*[np.load(path, mmap_mode="r", allow_pickle=False) for path in paths])
