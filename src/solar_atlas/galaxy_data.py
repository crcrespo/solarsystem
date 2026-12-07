"""Compact, provenance-preserving Gaia sample and an explicitly illustrative galaxy."""
import csv
import gzip
import hashlib
import io
import json
import os
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import httpx
import numpy as np
from astropy import units as u
from astropy.coordinates import Galactocentric, SkyCoord

SAGITTARIUS_MASS = 4.30e6
SUN_DISTANCE_KPC = (27000*u.lyr).to_value(u.kpc)
SUN_HEIGHT_KPC = .0208
SUN_POSITION = np.array([-np.sqrt(SUN_DISTANCE_KPC**2-SUN_HEIGHT_KPC**2), 0., SUN_HEIGHT_KPC])
ESO_SOURCE = "https://www.eso.org/public/news/eso2119/"
GAIA_SOURCE = "https://gea.esac.esa.int/archive/"
GALAXY_STRUCTURE_SOURCE = "https://science.nasa.gov/resource/the-milky-way-galaxy/"
GAIA_TAP = "https://gea.esac.esa.int/tap-server/tap/sync"
GAIA_QUERY = (
    "SELECT TOP 12000 source_id,ra,dec,parallax,parallax_error,phot_g_mean_mag,bp_rp,ref_epoch "
    "FROM gaiadr3.gaia_source WHERE parallax > 2 AND parallax_over_error > 20 "
    "AND phot_g_mean_mag < 10 ORDER BY phot_g_mean_mag ASC,source_id ASC")


@dataclass
class GaiaSample:
    ids: np.ndarray
    positions: np.ndarray
    magnitudes: np.ndarray
    colors: np.ndarray
    metadata: dict


def galactic_positions(ra, dec, parallax):
    """High-S/N inverse parallaxes; no zero-point correction or orbital propagation."""
    parallax = np.asarray(parallax, dtype=np.float64)
    if np.any(~np.isfinite(parallax)) or np.any(parallax <= 0):
        raise ValueError("Las paralajes deben ser positivas y finitas")
    coordinates = SkyCoord(ra=np.asarray(ra)*u.deg, dec=np.asarray(dec)*u.deg,
                           distance=(1000/parallax)*u.pc, frame="icrs")
    frame = Galactocentric(galcen_distance=SUN_DISTANCE_KPC*u.kpc,
                          z_sun=SUN_HEIGHT_KPC*u.kpc)
    return coordinates.transform_to(frame).cartesian.xyz.to_value(u.kpc).T


def store_gaia(directory, payload, downloaded_utc=None):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    reader = csv.DictReader(io.StringIO(payload.decode("utf-8-sig")))
    required = {"source_id", "ra", "dec", "parallax", "parallax_error",
                "phot_g_mean_mag", "bp_rp", "ref_epoch"}
    if not required <= set(reader.fieldnames or []):
        raise ValueError("La respuesta de Gaia no contiene las columnas solicitadas")
    rows = list(reader)
    if not rows or len(rows) > 12000:
        raise ValueError("La muestra de Gaia está vacía o excede el límite")
    values = np.array([[float(row[key]) for key in ("ra", "dec", "parallax",
                       "parallax_error", "phot_g_mean_mag", "ref_epoch")] for row in rows])
    if not np.isfinite(values).all() or np.any(values[:, 2] <= 2) or np.any(
            values[:, 3] <= 0) or np.any(values[:, 2]/values[:, 3] <= 20):
        raise ValueError("La muestra no cumple el filtro de calidad de paralaje")
    xyz = galactic_positions(values[:, 0], values[:, 1], values[:, 2])
    metadata = {"release": "Gaia DR3", "source": GAIA_SOURCE, "tap": GAIA_TAP,
                "query": GAIA_QUERY, "count": len(rows),
                "downloaded_utc": downloaded_utc or datetime.now(timezone.utc).isoformat(),
                "response_sha256": hashlib.sha256(payload).hexdigest(),
                "frame": "Astropy Galactocentric; kpc; Sun on negative X",
                "galcen_distance_kpc": SUN_DISTANCE_KPC, "z_sun_kpc": SUN_HEIGHT_KPC,
                "distance_method": "1000/parallax_mas pc; S/N > 20; no zero-point correction",
                "epoch": "Gaia ref_epoch, static positions; no proper-motion propagation",
                "selection": "up to 12000 brightest G<10 stars within 500 pc; not complete",
                "credit": "ESA/Gaia/DPAC", "terms": "https://www.cosmos.esa.int/web/gaia/acknowledge"}
    target = directory/"gaia.sqlite"
    temporary = directory/"gaia.sqlite.tmp"
    temporary.unlink(missing_ok=True)
    try:
        with sqlite3.connect(temporary) as db:
            db.execute("CREATE TABLE stars(source_id INTEGER PRIMARY KEY, ra REAL, dec REAL, "
                       "parallax REAL, parallax_error REAL, g REAL, bp_rp REAL, ref_epoch REAL, "
                       "x REAL, y REAL, z REAL)")
            db.executemany("INSERT INTO stars VALUES(?,?,?,?,?,?,?,?,?,?,?)", [
                (int(row["source_id"]), *values[index, :5],
                 float(row["bp_rp"]) if row["bp_rp"] else None, values[index, 5], *xyz[index])
                for index, row in enumerate(rows)])
            db.execute("CREATE TABLE metadata(key TEXT PRIMARY KEY, value TEXT)")
            db.executemany("INSERT INTO metadata VALUES(?,?)",
                           [(key, json.dumps(value)) for key, value in metadata.items()])
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("No se pudo verificar la base de Gaia")
        # Keep the original official response compressed, alongside typed SQLite columns.
        raw_temp = directory/"gaia-dr3-nearby.csv.gz.tmp"
        raw_temp.write_bytes(gzip.compress(payload, mtime=0))
        os.replace(raw_temp, directory/"gaia-dr3-nearby.csv.gz")
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return load_gaia(directory)


def load_gaia(directory):
    target = (Path(directory)/"gaia.sqlite").resolve()
    with sqlite3.connect(target.as_uri()+"?mode=ro", uri=True) as db:
        metadata = {key: json.loads(value) for key, value in db.execute("SELECT * FROM metadata")}
        rows = db.execute("SELECT source_id,x,y,z,g,bp_rp FROM stars ORDER BY g,source_id").fetchall()
    return GaiaSample(np.array([row[0] for row in rows], np.int64),
                      np.array([row[1:4] for row in rows], np.float64),
                      np.array([row[4] for row in rows], np.float32),
                      np.array([row[5] if row[5] is not None else np.nan for row in rows], np.float32),
                      metadata)


def fetch_gaia(directory):
    target = Path(directory)/"gaia.sqlite"
    if target.exists():
        return load_gaia(directory)
    response = httpx.get(GAIA_TAP, params={"REQUEST": "doQuery", "LANG": "ADQL",
                                         "FORMAT": "csv", "QUERY": GAIA_QUERY},
                         timeout=45, follow_redirects=True)
    response.raise_for_status()
    return store_gaia(directory, response.content)


@dataclass
class GalaxyCloud:
    positions: np.ndarray
    colors: np.ndarray
    sizes: np.ndarray


def build_galaxy(count=420000, seed=7302):
    """Static illustrative barred spiral; samples are not observed stellar positions."""
    rng = np.random.default_rng(seed)
    kind = rng.choice(5, count, p=[.48, .29, .12, .09, .02])
    radius = np.minimum(rng.gamma(2.1, 2.7, count), 17.)
    theta = rng.uniform(-np.pi, np.pi, count)
    z = rng.normal(0, .17, count)
    arms = kind == 0
    radius[arms] = 3.+rng.beta(1.5, 2.1, arms.sum())*13.
    # Two prominent stellar arms, two diffuse minor arms. Shape is illustrative.
    branch = rng.choice(4, arms.sum(), p=[.4, .1, .4, .1])
    winding = np.log(radius[arms]/3.)/np.tan(np.radians(18.))
    theta[arms] = (branch*np.pi/2 + winding + .10*np.sin(winding*3.) +
                   rng.normal(0, .12+.10*radius[arms]/16., arms.sum()))
    x, y = radius*np.cos(theta), radius*np.sin(theta)
    bar = kind == 2
    x[bar], y[bar], z[bar] = (rng.normal(0, 2.0, bar.sum()), rng.normal(0, .55, bar.sum()),
                             rng.normal(0, .22, bar.sum()))
    bulge = kind == 3
    x[bulge], y[bulge], z[bulge] = (rng.normal(0, .8, bulge.sum()),
                                   rng.normal(0, .65, bulge.sum()),
                                   rng.normal(0, .40, bulge.sum()))
    halo = kind == 4
    x[halo], y[halo], z[halo] = (rng.normal(0, 6, halo.sum()), rng.normal(0, 6, halo.sum()),
                               rng.normal(0, 3, halo.sum()))
    angle = np.radians(27.)
    positions = np.column_stack([x*np.cos(angle)-y*np.sin(angle),
                                 x*np.sin(angle)+y*np.cos(angle), z]).astype(np.float32)
    cold, warm = np.array([.48, .70, 1.]), np.array([1., .69, .37])
    heat = rng.uniform(.2, .95, count)
    heat[bar | bulge] = rng.uniform(0., .3, (bar | bulge).sum())
    colors = np.ones((count, 4), np.float32)
    colors[:, :3] = warm[None, :]*(1-heat[:, None])+cold[None, :]*heat[:, None]
    colors[:, 3] = rng.uniform(.025, .09, count)
    # Mild azimuthal clumping and dark lanes, rather than perfectly smooth ribbons.
    colors[arms, 3] *= .55+.45*(.5+.5*np.sin(theta[arms]*7.+radius[arms]*1.4))
    colors[bar | bulge, 3] *= .55
    colors[halo, 3] *= .45
    sizes = rng.uniform(1.4, 3.4, count).astype(np.float32)
    bright = rng.random(count) < .018
    sizes[bright] *= 1.8
    colors[bright, 3] *= 2.0
    # Randomized order makes all prefixes representative for adjustable GPU detail.
    return GalaxyCloud(positions, colors, sizes)
