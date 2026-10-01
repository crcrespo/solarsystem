"""Official JPL APIs, sequential requests, auditable persistent snapshots."""
import csv
import gzip
import hashlib
import io
import json
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import httpx
import numpy as np
from astropy.time import Time

from .mechanics import Elements
from .palette import group_for

SBDB_URL = "https://ssd-api.jpl.nasa.gov/sbdb_query.api"
HORIZONS_URL = "https://ssd.jpl.nasa.gov/api/horizons.api"
FIELDS = "spkid,full_name,pdes,class,kind,neo,pha,epoch,a,e,i,om,w,ma,n,diameter,H,condition_code"
PLANETS = [
    ("Mercury", "Mercurio", "199"), ("Venus", "Venus", "299"),
    ("Earth", "Tierra", "399"), ("Mars", "Marte", "499"),
    ("Jupiter", "Júpiter", "599"), ("Saturn", "Saturno", "699"),
    ("Uranus", "Urano", "799"), ("Neptune", "Neptuno", "899"),
]
QUOTAS = [
    ("MBA", 24000), ("TJN", 5000), ("OMB", 3000), ("IMB", 1000),
    ("MCA", 1000), ("IEO,ATE,APO,AMO", 3000), ("CEN", 1000),
    ("TNO", 3000), ("comets", 1000),
]
PROFILES = {"small": .2, "standard": 1, "large": 5, "full": None}


class DataError(RuntimeError):
    pass


def default_data_dir():
    if os.environ.get("SOLAR_ATLAS_DATA"):
        return Path(os.environ["SOLAR_ATLAS_DATA"]).expanduser()
    project = Path(__file__).resolve().parents[2]
    if (project / "pyproject.toml").exists():
        return project / "data"
    return Path.home() / ".cache" / "solar-atlas"


def atomic_bytes(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_bytes(value)
    temp.replace(path)


class JPLClient:
    def __init__(self, directory, refresh=False):
        self.directory = Path(directory)
        self.refresh = refresh
        self.sources = []
        self.client = httpx.Client(timeout=httpx.Timeout(120, connect=20),
                                   headers={"User-Agent": "SolarAtlas/0.1 (Python; research atlas)"},
                                   follow_redirects=True)

    def close(self):
        self.client.close()

    def get(self, endpoint, parameters):
        request = self.client.build_request("GET", endpoint, params=parameters)
        url = str(request.url)
        key = hashlib.sha256(url.encode()).hexdigest()
        path = self.directory / "raw" / (key + ".json.gz")
        if path.exists() and not self.refresh:
            try:
                envelope = json.loads(gzip.decompress(path.read_bytes()))
            except (ValueError, OSError) as exc:
                raise DataError(f"Caché dañada: {path}. Ejecuta fetch --refresh.") from exc
        else:
            for attempt in range(3):
                try:
                    response = self.client.send(request)
                    response.raise_for_status()
                    payload = response.json()
                    if payload.get("error") or payload.get("message"):
                        raise DataError(str(payload.get("error") or payload.get("message")))
                    envelope = {"url": url, "retrieved_utc": datetime.now(timezone.utc).isoformat(),
                                "payload": payload}
                    atomic_bytes(path, gzip.compress(json.dumps(envelope).encode()))
                    break
                except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                    if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code < 500 \
                            and exc.response.status_code != 429:
                        raise DataError(f"JPL rechazó la consulta: {exc.response.text[:400]}") from exc
                    if attempt == 2:
                        raise DataError(f"No se pudo conectar con JPL: {exc}") from exc
                    time.sleep(1 + attempt * 2)
            # JPL asks clients to issue only one request at a time. This client is sequential.
            time.sleep(.15)
        if envelope.get("url") != url or "payload" not in envelope:
            raise DataError(f"Caché incompatible: {path}")
        self.sources.append({"url": url, "retrieved_utc": envelope["retrieved_utc"],
                             "signature": envelope["payload"].get("signature", {}),
                             "raw_file": str(path.relative_to(self.directory)),
                             "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
        return envelope["payload"]


def parse_sbdb(payload):
    fields = payload.get("fields", [])
    required = set(FIELDS.split(","))
    if not required <= set(fields):
        raise DataError("La respuesta SBDB no contiene los campos orbitales esperados.")
    records, skipped = [], 0
    for row in payload.get("data", []):
        if len(row) != len(fields):
            raise DataError("Fila SBDB incompleta.")
        record = dict(zip(fields, row))
        try:
            for field in Elements.__dataclass_fields__:
                record[field] = float(record[field])
            values = np.array([record[field] for field in Elements.__dataclass_fields__])
            if not np.isfinite(values).all() or not (record["a"] > 0 and
                    0 <= record["e"] < 1 and record["n"] > 0):
                raise ValueError("unsupported orbit")
        except (TypeError, ValueError):
            skipped += 1
            continue
        for field in ("diameter", "H"):
            try:
                value = float(record[field])
                record[field] = value if np.isfinite(value) else None
            except (TypeError, ValueError):
                record[field] = None
        if record["diameter"] is not None and record["diameter"] <= 0:
            record["diameter"] = None
        record["full_name"] = record["full_name"].strip()
        record["group"] = group_for(record["class"], record["kind"])
        records.append(record)
    return records, skipped


def horizons_rows(payload):
    result = payload.get("result", "")
    if "$$SOE" not in result or "$$EOE" not in result:
        raise DataError(f"Horizons no devolvió efemérides: {result[:500]}")
    block = result.split("$$SOE", 1)[1].split("$$EOE", 1)[0].strip()
    return list(csv.reader(io.StringIO(block)))


def parse_vectors(payload):
    try:
        result = np.array([[float(row[0]), *[float(x) for x in row[2:8]]]
                           for row in horizons_rows(payload)], dtype=np.float64)
    except (ValueError, IndexError) as exc:
        raise DataError("Formato de vectores Horizons inesperado.") from exc
    if result.ndim != 2 or result.shape[1] != 7 or len(result) < 2 \
            or not np.isfinite(result).all() or np.any(np.diff(result[:, 0]) <= 0):
        raise DataError("Horizons devolvió vectores inválidos o fechas desordenadas.")
    return result


def parse_planet_elements(payload):
    try:
        row = horizons_rows(payload)[0]
        values = {"epoch": row[0], "e": row[2], "i": row[4], "om": row[5],
                  "w": row[6], "n": row[8], "ma": row[9], "a": row[11]}
        values = {key: float(value) for key, value in values.items()}
    except (IndexError, ValueError) as exc:
        raise DataError("Formato de elementos Horizons inesperado.") from exc
    if not np.isfinite(list(values.values())).all() or not (values["a"] > 0
            and 0 <= values["e"] < 1 and values["n"] > 0):
        raise DataError("Horizons devolvió elementos planetarios inválidos.")
    return values


@dataclass
class Snapshot:
    records: list
    planets: list
    manifest: dict
    catalog: object = None
    satellites: dict = None
    prepared: object = None

    @property
    def reference_jd(self):
        return self.manifest["reference_jd_tdb"]

    @property
    def time_bounds(self):
        return (max(planet["vectors"][0, 0] for planet in self.planets),
                min(planet["vectors"][-1, 0] for planet in self.planets))


def fetch_snapshot(directory, profile="standard", refresh=False, progress=print,
                   reference_date=None):
    if profile not in PROFILES:
        raise ValueError(f"Perfil desconocido: {profile}")
    directory = Path(directory)
    if profile == "full":
        from .catalog import audit_catalog, download_catalog
        from .satellites import download_satellites
        download_catalog(directory, progress, refresh)
        audit_catalog(directory, progress)
        download_satellites(directory, progress, refresh)
        if not (directory / "snapshot-standard.json.gz").exists():
            fetch_snapshot(directory, "standard", refresh, progress, reference_date)
        return load_snapshot(directory, "full")
    reference_date = reference_date or datetime.now(timezone.utc).date().isoformat()
    reference_jd = float(Time(reference_date, scale="utc").tdb.jd)
    client = JPLClient(directory, refresh)
    records, populations, skipped = [], {}, 0
    try:
        for classes, quota in QUOTAS:
            limit = max(1, int(quota * PROFILES[profile]))
            progress(f"JPL SBDB · {classes} · hasta {limit:,} objetos")
            params = {"fields": FIELDS, "full-prec": "true", "sort": "spkid", "limit": limit,
                      "sb-cdata": json.dumps({"AND": ["a|GT|0", "e|GE|0", "e|LT|1", "n|GT|0"]})}
            if classes == "comets":
                params.update({"sb-kind": "c", "sb-xfrag": "true"})
            else:
                params.update({"sb-kind": "a", "sb-class": classes})
            payload = client.get(SBDB_URL, params)
            subset, removed = parse_sbdb(payload)
            records.extend(subset)
            skipped += removed
            populations[classes] = {"matching": int(payload.get("count", 0)),
                                    "loaded": len(subset), "limit": limit}
        records = list({row["spkid"]: row for row in records}.values())
        if not records:
            raise DataError("JPL no devolvió ningún objeto válido.")
        planets = []
        for name, label, command in PLANETS:
            progress(f"JPL Horizons · {label} · vectores y elementos")
            common = {"format": "json", "COMMAND": f"'{command}'", "CENTER": "'500@10'",
                      "REF_PLANE": "'ECLIPTIC'", "REF_SYSTEM": "'ICRF'", "OUT_UNITS": "'AU-D'",
                      "CSV_FORMAT": "'YES'", "OBJ_DATA": "'NO'", "TIME_TYPE": "'TDB'"}
            vectors = parse_vectors(client.get(HORIZONS_URL, {
                **common, "EPHEM_TYPE": "'VECTORS'", "VEC_TABLE": "'2'", "VEC_CORR": "'NONE'",
                "START_TIME": f"'JD{reference_jd - 730:.9f}'",
                "STOP_TIME": f"'JD{reference_jd + 730:.9f}'", "STEP_SIZE": "'1 d'"}))
            elements = parse_planet_elements(client.get(HORIZONS_URL, {
                **common, "EPHEM_TYPE": "'ELEMENTS'", "TLIST": f"'{reference_jd:.9f}'"}))
            planets.append({"name": name, "label": label, "command": command,
                            "elements": elements, "vectors": vectors.tolist()})
        manifest = {"schema": 1, "created_utc": datetime.now(timezone.utc).isoformat(),
                    "reference_date_utc": reference_date, "reference_jd_tdb": reference_jd,
                    "profile": profile, "count": len(records), "skipped": skipped,
                    "coordinates": "heliocentric, J2000 ecliptic, AU, JD TDB",
                    "selection": "per-class quotas, sorted by SPK-ID; not statistically representative",
                    "populations": populations, "sources": client.sources}
        bundle = {"manifest": manifest, "records": records, "planets": planets}
        atomic_bytes(directory / f"snapshot-{profile}.json.gz",
                     gzip.compress(json.dumps(bundle).encode()))
        atomic_bytes(directory / f"manifest-{profile}.json", json.dumps(manifest, indent=2).encode())
        progress(f"Listo · {len(records):,} cuerpos menores · 8 planetas · caché local")
    finally:
        client.close()
    return load_snapshot(directory, profile)


def load_snapshot(directory, profile="standard"):
    if profile == "full":
        from .catalog import Catalog
        try:
            catalog = Catalog(directory)
            if not catalog.manifest.get("complete"):
                raise DataError("El catálogo completo todavía se está descargando.")
            base = load_snapshot(directory, "standard")
            records = catalog.display_records()
            satellites_path = Path(directory) / "full" / "satellites.json"
            satellites = json.loads(satellites_path.read_text()) if satellites_path.exists() else {}
            manifest = {**base.manifest, "profile": "full", "count": catalog.manifest["count"],
                        "overview_count": len(records), "full_catalog": catalog.manifest,
                        "available_for_rendering": catalog.manifest["elliptic_renderable"],
                        "selection": "complete catalogue on disk; adaptive rendering of all valid ellipses",
                        "sources": base.manifest["sources"]+catalog.manifest["sources"]+
                        satellites.get("sources", [])}
            return Snapshot(records, base.planets, manifest, catalog, satellites)
        except (OSError, ValueError, KeyError) as exc:
            raise DataError(f"No se pudo cargar el catálogo completo: {exc}") from exc
    path = Path(directory) / f"snapshot-{profile}.json.gz"
    if not path.exists():
        raise DataError("No hay datos locales. Descarga los datos de JPL para empezar.")
    try:
        bundle = json.loads(gzip.decompress(path.read_bytes()))
        if bundle["manifest"]["schema"] != 1 or bundle["manifest"]["profile"] != profile:
            raise ValueError("incompatible snapshot")
        for planet in bundle["planets"]:
            planet["vectors"] = np.array(planet["vectors"], dtype=np.float64)
        return Snapshot(bundle["records"], bundle["planets"], bundle["manifest"])
    except (KeyError, ValueError, OSError, TypeError) as exc:
        raise DataError(f"Snapshot dañado: {path}. Ejecuta fetch --refresh.") from exc
