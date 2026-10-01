"""Complete, paginated JPL catalogue on disk; no orbital or class exclusions."""
import gzip
import hashlib
import json
import math
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .data import FIELDS, SBDB_URL, DataError, JPLClient, atomic_bytes, parse_sbdb
from .palette import group_for

FULL_FIELDS = FIELDS+",q,tp,per_y,name,orbit_id,soln_date"
PAGE_SIZE = 20000
SCHEMA_VERSION = 2
COLUMNS = tuple(FULL_FIELDS.split(","))
NUMERIC_FIELDS = {"epoch", "a", "e", "i", "om", "w", "ma", "n", "q", "tp", "diameter", "H", "per_y"}


def compact_schema(connection):
    return connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION


def record_values(record):
    return (int(record["spkid"]), *[record.get(field) for field in COLUMNS[1:]],
            record["group"], int(record["renderable"]))


def decode_row(row):
    record = dict(zip((*COLUMNS, "group", "renderable"), row))
    return normalize_record(record)


def name_triggers(connection):
    connection.executescript("""
        CREATE TRIGGER IF NOT EXISTS bodies_ai AFTER INSERT ON bodies BEGIN
            INSERT INTO names(rowid,full_name,pdes) VALUES (new.spkid,new.full_name,new.pdes);
        END;
        CREATE TRIGGER IF NOT EXISTS bodies_ad AFTER DELETE ON bodies BEGIN
            INSERT INTO names(names,rowid,full_name,pdes) VALUES ('delete',old.spkid,old.full_name,old.pdes);
        END;
        CREATE TRIGGER IF NOT EXISTS bodies_au AFTER UPDATE ON bodies BEGIN
            INSERT INTO names(names,rowid,full_name,pdes) VALUES ('delete',old.spkid,old.full_name,old.pdes);
            INSERT INTO names(rowid,full_name,pdes) VALUES (new.spkid,new.full_name,new.pdes);
        END;
    """)


def cached_sources(root):
    """Include provenance from earlier runs when a download is resumed."""
    sources = []
    for path in sorted(Path(root).rglob("*.json.gz")):
        if path.parent.name != "raw":
            continue
        content = path.read_bytes()
        envelope = json.loads(gzip.decompress(content))
        sources.append({"url": envelope["url"], "retrieved_utc": envelope["retrieved_utc"],
                        "signature": envelope["payload"].get("signature", {}),
                        "raw_file": str(path.relative_to(root)),
                        "sha256": hashlib.sha256(content).hexdigest()})
    return sources


def normalize_record(record):
    record = dict(record)
    record["spkid"] = str(record["spkid"])
    record["pdes"] = str(record["pdes"])
    record["full_name"] = (record.get("full_name") or record["pdes"]).strip()
    record["group"] = group_for(record.get("class") or "AST", record.get("kind") or "a")
    for field in ("epoch", "a", "e", "i", "om", "w", "ma", "n", "q", "tp",
                  "diameter", "H", "per_y"):
        try:
            value = float(record.get(field))
            record[field] = value if math.isfinite(value) else None
        except (TypeError, ValueError):
            record[field] = None
    record["renderable"] = all(record.get(f) is not None
                               for f in ("epoch", "a", "e", "i", "om", "w", "ma", "n"))
    if record["renderable"]:
        record["renderable"] = record["a"] > 0 and 0 <= record["e"] < 1 and record["n"] > 0
    return record


def create_schema(connection, index_names=True):
    if connection.execute("SELECT 1 FROM sqlite_master WHERE name='bodies'").fetchone():
        return  # Resumable older downloads retain their original schema until compacted.
    declarations = ['spkid INTEGER PRIMARY KEY']
    for field in COLUMNS[1:]:
        # These two official metadata fields may be strings or integers; retain their types.
        dtype = "REAL" if field in NUMERIC_FIELDS else "" if field in {"condition_code", "orbit_id"} else "TEXT"
        declarations.append(f'"{field}" {dtype}')
    connection.execute("CREATE TABLE bodies ("+",".join(declarations)+
                       ",group_name TEXT NOT NULL,renderable INTEGER NOT NULL)")
    connection.executescript("""
        CREATE TABLE IF NOT EXISTS pages (offset INTEGER PRIMARY KEY, count INTEGER NOT NULL);
        CREATE VIRTUAL TABLE names USING fts5(full_name,pdes,content='bodies',
                                              content_rowid='spkid',columnsize=0);
    """)
    connection.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
    if index_names:
        name_triggers(connection)


def import_page(connection, payload, offset):
    fields = payload.get("fields", [])
    if not set(FULL_FIELDS.split(",")) <= set(fields):
        raise DataError("El catálogo completo no contiene los campos solicitados.")
    records = []
    for values in payload.get("data", []):
        if len(values) != len(fields):
            raise DataError("Fila incompleta en el catálogo completo.")
        records.append(normalize_record(dict(zip(fields, values))))
    with connection:
        if compact_schema(connection):
            connection.executemany("INSERT INTO bodies VALUES ("+",".join("?" for _ in range(len(COLUMNS)+2))+
                                   ")", [record_values(record) for record in records])
        else:
            connection.executemany("INSERT INTO bodies VALUES (?,?,?,?,?,?,?)", [
                (r["spkid"], r["full_name"], r["pdes"], r["kind"], r["group"],
                 int(r["renderable"]), json.dumps(r, separators=(",", ":"))) for r in records])
            connection.executemany("INSERT INTO names VALUES (?,?,?)", [
                (r["full_name"], r["pdes"], r["spkid"]) for r in records])
        connection.execute("INSERT INTO pages VALUES (?,?)", (offset, len(records)))
    return len(records)


def download_catalog(directory, progress=print, refresh=False):
    directory = Path(directory)
    root = directory / "full"
    root.mkdir(parents=True, exist_ok=True)
    finished = root / "catalog.sqlite"
    report_path = root / "manifest.json"
    if finished.exists() and report_path.exists() and not refresh:
        report = json.loads(report_path.read_text())
        if report.get("complete"):
            progress(f"Catálogo completo local · {report['count']:,} cuerpos menores")
            return report
    client = JPLClient(root, refresh)
    building = root / "catalog.building.sqlite"
    if refresh and building.exists():
        building.unlink()
    connection = sqlite3.connect(building)
    connection.execute("PRAGMA journal_mode=WAL")
    create_schema(connection)
    try:
        count_before = client.get(SBDB_URL, {"info": "count"})["info"]["count"]
        expected = sum(int(n) for n in count_before.values())
        progress(f"JPL · catálogo sin filtros · {expected:,} cuerpos menores")
        offset = connection.execute("SELECT coalesce(sum(count),0) FROM pages").fetchone()[0]
        last_id = connection.execute("SELECT max(CAST(spkid AS INTEGER)) FROM bodies").fetchone()[0]
        while True:
            params = {"fields": FULL_FIELDS, "sort": "spkid", "full-prec": "true",
                      "limit": PAGE_SIZE, "sb-xfrag": "false"}
            if last_id is not None:
                params["sb-cdata"] = json.dumps({"AND": [f"spkid|GT|{last_id}"]}, separators=(",", ":"))
            payload = client.get(SBDB_URL, params)
            if not payload.get("data"):
                break
            size = import_page(connection, payload, offset)
            offset += size
            last_id = max(int(row[payload["fields"].index("spkid")]) for row in payload["data"])
            progress(f"Descargados {offset:,} / ≈{expected:,} · {min(offset/expected,1):.0%}")
            if size < PAGE_SIZE:
                break
        # A single official ID inventory fixes coverage at a defined moment,
        # even when JPL inserts, renumbers or merges objects during pagination.
        progress("Verificando cobertura contra el inventario completo de identificadores de JPL…")
        inventory_client = JPLClient(root / "verification", True)
        try:
            inventory = inventory_client.get(SBDB_URL, {"fields": "spkid", "sort": "spkid", "sb-xfrag": "false"})
            client.sources.extend({**source, "raw_file": "verification/"+source["raw_file"]}
                                  for source in inventory_client.sources)
        finally:
            inventory_client.close()
        total = int(inventory["count"])
        if len(inventory.get("data", [])) != total:
            raise DataError("El inventario oficial de identificadores está incompleto.")
        connection.execute("CREATE TEMP TABLE official_ids (spkid TEXT PRIMARY KEY)")
        connection.executemany("INSERT INTO official_ids VALUES (?)", [(str(row[0]),) for row in inventory["data"]])
        del inventory
        connection.commit()
        missing = [row[0] for row in connection.execute("SELECT o.spkid FROM official_ids o "
                                                       "LEFT JOIN bodies b ON b.spkid=o.spkid WHERE b.spkid IS NULL")]
        for start in range(0, len(missing), 60):
            batch = missing[start:start+60]
            payload = client.get(SBDB_URL, {"fields": FULL_FIELDS, "full-prec": "true", "sb-xfrag": "false",
                "sb-cdata": json.dumps({"OR": [f"spkid|EQ|{spkid}" for spkid in batch]}, separators=(",", ":"))})
            received = {str(row[payload["fields"].index("spkid")]) for row in payload.get("data", [])}
            if received != set(batch):
                raise DataError("JPL volvió a cambiar identificadores durante la reconciliación. Repite la descarga para reanudar.")
            offset += import_page(connection, payload, offset)
            progress(f"Recuperados {min(start+60,len(missing)):,} / {len(missing):,} registros añadidos durante la descarga")
        removed = connection.execute("SELECT count(*) FROM bodies WHERE spkid NOT IN (SELECT spkid FROM official_ids)").fetchone()[0]
        if not compact_schema(connection):
            connection.execute("DELETE FROM names WHERE CAST(spkid AS TEXT) NOT IN (SELECT spkid FROM official_ids)")
        connection.execute("DELETE FROM bodies WHERE spkid NOT IN (SELECT spkid FROM official_ids)")
        count = connection.execute("SELECT count(*) FROM bodies").fetchone()[0]
        count_after = dict(connection.execute("SELECT kind,count(*) FROM bodies GROUP BY kind"))
        if count != total:
            raise DataError("La cobertura no coincide con el inventario oficial de JPL.")
        connection.execute("CREATE INDEX IF NOT EXISTS groups_idx ON bodies(group_name,renderable)")
        connection.execute("INSERT INTO names(names) VALUES ('optimize')")
        connection.commit()
        groups = dict(connection.execute("SELECT group_name,count(*) FROM bodies GROUP BY group_name"))
        renderable = connection.execute("SELECT count(*) FROM bodies WHERE renderable=1").fetchone()[0]
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        connection.close()
        building.replace(finished)
        report = {"complete": True, "count": count, "count_by_kind": count_after,
                  "groups": groups, "elliptic_renderable": renderable,
                  "other_or_missing_orbits": count-renderable, "pages": math.ceil(total/PAGE_SIZE),
                  "reconciled_new_ids": len(missing), "removed_or_merged_ids": removed,
                  "initial_count": expected, "coverage": "exact match against single-response official SPK-ID inventory",
                  "created_utc": datetime.now(timezone.utc).isoformat(),
                  "selection": "all SBDB records; no class/eccentricity/fragment filters",
                  "sources": cached_sources(root), "database": str(finished.relative_to(directory))}
        atomic_bytes(report_path, json.dumps(report, indent=2).encode())
        progress(f"Catálogo verificado · {count:,} identificadores únicos · {renderable:,} elipses visualizables")
        return report
    finally:
        connection.close()
        client.close()


class Catalog:
    def __init__(self, directory):
        self.root = Path(directory) / "full"
        self.path = self.root / "catalog.sqlite"
        self.manifest = json.loads((self.root / "manifest.json").read_text())
        with self.connect() as connection:
            self.compact = compact_schema(connection)

    @property
    def digest(self):
        return self.manifest.get("data_sha256", self.manifest.get("database_sha256"))

    def connect(self):
        return sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)

    def get(self, spkid):
        with self.connect() as connection:
            row = connection.execute("SELECT "+("*" if self.compact else "payload")+
                                     " FROM bodies WHERE spkid=?", (str(spkid),)).fetchone()
        return self.decode(row) if row else None

    def decode(self, row):
        return decode_row(row) if self.compact else normalize_record(json.loads(row[0]))

    def iter_records(self, where="", parameters=(), batch_size=10000):
        with self.connect() as connection:
            order = "spkid" if self.compact else "CAST(spkid AS INTEGER)"
            cursor = connection.execute("SELECT "+("*" if self.compact else "payload")+
                                        " FROM bodies "+where+f" ORDER BY {order}", parameters)
            while rows := cursor.fetchmany(batch_size):
                yield [self.decode(row) for row in rows]

    def search(self, query, limit=15):
        tokens = re.findall(r"\w+", query, re.UNICODE)
        if not tokens:
            return []
        expression = " AND ".join('"'+token+'"*' for token in tokens)
        with self.connect() as connection:
            select = "b.*" if self.compact else "b.payload"
            identifier = "n.rowid" if self.compact else "CAST(n.spkid AS TEXT)"
            rows = connection.execute(f"SELECT {select} FROM names n JOIN bodies b ON b.spkid={identifier} "
                                      "WHERE names MATCH ? LIMIT ?", (expression, limit)).fetchall()
        return [self.decode(row) for row in rows]

    def display_records(self, maximum=150000):
        """Keep all objects searchable; evenly distribute a bounded overview cloud."""
        cache_path = self.root / "overview.json.gz"
        digest = self.digest
        if digest and cache_path.exists():
            try:
                cache = json.loads(gzip.decompress(cache_path.read_bytes()))
                if cache.get("catalog_digest") == digest and cache.get("maximum") == maximum:
                    return cache["records"]
            except (ValueError, OSError):
                pass  # Rebuild only this derived overview if its cache is damaged.
        records = []
        with self.connect() as connection:
            groups = dict(connection.execute("SELECT group_name,count(*) FROM bodies WHERE renderable=1 "
                                             "GROUP BY group_name"))
            small = sum(n for n in groups.values() if n < maximum/len(groups))
            large = sum(n >= maximum/len(groups) for n in groups.values())
            allowance = max(1, (maximum-small)//max(large, 1))
            for group, count in groups.items():
                stride = max(1, math.ceil(count/allowance))
                cursor = connection.execute("SELECT "+("*" if self.compact else "payload")+
                                            " FROM bodies WHERE group_name=? AND renderable=1 "
                                            "ORDER BY spkid", (group,))
                for i, row in enumerate(cursor):
                    if i % stride == 0:
                        records.append(self.decode(row))
        # Preserve low numbered/named bodies independently of the density sample.
        with self.connect() as connection:
            named = connection.execute("SELECT "+("*" if self.compact else "payload")+
                                       " FROM bodies WHERE renderable=1 "
                                       "AND CAST(pdes AS INTEGER) BETWEEN 1 AND 1000").fetchall()
        known = {r["spkid"] for r in records}
        records.extend(record for record in map(self.decode, named) if record["spkid"] not in known)
        records.sort(key=lambda r: (r["pdes"] != "1", r["spkid"]))
        fields = FULL_FIELDS.split(",")
        rows = [[r.get(f) for f in fields] for r in records]
        records = parse_sbdb({"fields": fields, "data": rows})[0]
        if digest:
            atomic_bytes(cache_path, gzip.compress(json.dumps({"catalog_digest": digest,
                "maximum": maximum, "records": records}, separators=(",", ":")).encode()))
        return records


def audit_catalog(directory, progress=print):
    """Verify the final database and preserve provenance across resumed imports."""
    root = Path(directory) / "full"
    report_path = root / "manifest.json"
    report = json.loads(report_path.read_text())
    path = root / "catalog.sqlite"
    progress("Comprobando integridad, cobertura e índice local…")
    with sqlite3.connect(path) as connection:
        if connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise DataError("La base local no supera la comprobación de integridad.")
        count = connection.execute("SELECT count(*) FROM bodies").fetchone()[0]
        if count != report["count"]:
            raise DataError("El manifiesto y la base local no coinciden.")
        # SQLite FTS may retain numeric IDs from legacy raw pages. Rebuild if
        # their affinity caused rows to be lost during a resumed reconciliation.
        if compact_schema(connection):
            try:
                connection.execute("INSERT INTO names(names,rank) VALUES ('integrity-check',1)")
            except sqlite3.DatabaseError:
                connection.execute("INSERT INTO names(names) VALUES ('rebuild')")
                connection.execute("INSERT INTO names(names) VALUES ('optimize')")
                connection.execute("INSERT INTO names(names,rank) VALUES ('integrity-check',1)")
        else:
            names = connection.execute("SELECT count(*) FROM names").fetchone()[0]
            if names != count:
                connection.execute("DELETE FROM names")
                connection.execute("INSERT INTO names(full_name,pdes,spkid) SELECT full_name,pdes,spkid FROM bodies")
                connection.execute("INSERT INTO names(names) VALUES ('optimize')")
        inventory_path = next((root / "verification" / "raw").glob("*.json.gz"))
        inventory = json.loads(gzip.decompress(inventory_path.read_bytes()))["payload"]
        if inventory["fields"] != ["spkid"] or int(inventory["count"]) != count:
            raise DataError("El inventario oficial no coincide con la base local.")
        connection.execute("CREATE TEMP TABLE inventory_ids (spkid TEXT PRIMARY KEY)")
        connection.executemany("INSERT INTO inventory_ids VALUES (?)", [(str(row[0]),) for row in inventory["data"]])
        missing = connection.execute("SELECT count(*) FROM inventory_ids WHERE spkid NOT IN (SELECT spkid FROM bodies)").fetchone()[0]
        extra = connection.execute("SELECT count(*) FROM bodies WHERE spkid NOT IN (SELECT spkid FROM inventory_ids)").fetchone()[0]
        if missing or extra:
            raise DataError(f"La cobertura tiene {missing} registros ausentes y {extra} ajenos al inventario.")
        connection.commit()
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    # Close the connection before hashing so the database contains the checkpoint.
    connection.close()
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024*1024), b""):
            digest.update(block)
    database_digest = digest.hexdigest()
    if report.get("data_sha256") and report.get("database_sha256") != database_digest:
        # Index maintenance can change file bytes without changing scientific values.
        # Recheck logical content before reusing a cache after any unexpected file change.
        content = hashlib.sha256()
        for records in Catalog(directory).iter_records():
            for record in records:
                content.update(json.dumps(record, sort_keys=True, separators=(",", ":"),
                                          allow_nan=False).encode()+b"\n")
        report["data_sha256"] = content.hexdigest()
    report["database_sha256"] = database_digest
    report["sources"] = [{**source, "raw_file": "full/"+source["raw_file"]}
                         for source in cached_sources(root)]
    report["verified_utc"] = datetime.now(timezone.utc).isoformat()
    report["source_paths_relative_to"] = "data directory"
    atomic_bytes(report_path, json.dumps(report, indent=2).encode())
    progress(f"Verificado: {count:,} cuerpos · ningún identificador ausente · búsqueda completa")
    return report


def compact_catalog(directory, progress=print, keep_backup=False):
    """Lossless local migration, checked row by row before atomically replacing the database."""
    source = Catalog(directory)
    if source.compact:
        progress("El catálogo ya utiliza columnas compactas de SQLite.")
        return source.manifest.get("compaction", {})
    root = source.root
    building = root / "catalog.compact-building.sqlite"
    backup = root / "catalog.before-compaction.sqlite"
    if backup.exists():
        raise DataError("Hay una copia de una conversión anterior; consérvala o restaura antes de convertir otra vez.")
    building.unlink(missing_ok=True)
    original_bytes = source.path.stat().st_size
    original_digest = source.manifest.get("database_sha256")
    before_state = source.path.stat()
    connection = sqlite3.connect(building)
    create_schema(connection, index_names=False)
    digest = hashlib.sha256()
    copied = 0
    allowed = set(COLUMNS) | {"group", "renderable"}
    try:
        for records in source.iter_records():
            if any(set(record)-allowed for record in records):
                raise DataError("Hay campos adicionales sin una columna definida; se conserva el catálogo original.")
            with connection:
                connection.executemany("INSERT INTO bodies VALUES ("+
                                       ",".join("?" for _ in range(len(COLUMNS)+2))+")",
                                       [record_values(record) for record in records])
            # Verify every field for every object, using bounded IN batches on the integer PK.
            for start in range(0, len(records), 500):
                batch = records[start:start+500]
                identifiers = [int(record["spkid"]) for record in batch]
                rows = connection.execute("SELECT * FROM bodies WHERE spkid IN ("+
                                          ",".join("?" for _ in identifiers)+")", identifiers)
                actual = {str(row[0]): decode_row(row) for row in rows}
                for record in batch:
                    if actual.get(record["spkid"]) != record:
                        raise DataError(f"La conversión alteró campos del objeto {record['spkid']}; se conserva el original.")
                    digest.update(json.dumps(record, sort_keys=True, separators=(",", ":"),
                                             allow_nan=False).encode()+b"\n")
            copied += len(records)
            if copied % 100000 == 0:
                progress(f"Convertidos y comparados {copied:,} / {source.manifest['count']:,}")
        with source.connect() as previous:
            connection.executemany("INSERT INTO pages VALUES (?,?)", previous.execute("SELECT * FROM pages"))
        if copied != source.manifest["count"]:
            raise DataError("La conversión no conserva el número total de registros.")
        progress("Preparando y verificando el índice de búsqueda sin duplicar las fichas…")
        connection.execute("CREATE INDEX groups_idx ON bodies(group_name,renderable)")
        connection.execute("INSERT INTO names(names) VALUES ('rebuild')")
        connection.execute("INSERT INTO names(names) VALUES ('optimize')")
        connection.execute("INSERT INTO names(names,rank) VALUES ('integrity-check',1)")
        connection.commit()
        name_triggers(connection)
        if connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise DataError("La base compacta no supera la comprobación de integridad.")
        # Deleted index segments from optimize should not remain as unused pages on disk.
        connection.execute("VACUUM")
    except Exception:
        connection.close()
        building.unlink(missing_ok=True)
        raise
    connection.close()
    content_digest = digest.hexdigest()
    database_digest = hashlib.sha256()
    with building.open("rb") as stream:
        for block in iter(lambda: stream.read(1024*1024), b""):
            database_digest.update(block)
    result = {"schema": SCHEMA_VERSION, "count": copied, "all_fields_verified": True,
              "before_bytes": original_bytes, "after_bytes": building.stat().st_size,
              "saved_bytes": original_bytes-building.stat().st_size,
              "data_sha256": content_digest, "search_index_verified": True,
              "previous_database_sha256": original_digest,
              "created_utc": datetime.now(timezone.utc).isoformat()}
    state = source.path.stat()
    if state.st_ino != before_state.st_ino or state.st_mtime_ns != before_state.st_mtime_ns:
        raise DataError("El catálogo cambió durante la conversión; se conserva el original.")
    report = {**source.manifest, "database_sha256": database_digest.hexdigest(),
              "data_sha256": content_digest, "storage_schema": SCHEMA_VERSION, "compaction": result}
    # Keep the old file until the new one and its manifest are installed successfully.
    source.path.replace(backup)
    try:
        building.replace(source.path)
        atomic_bytes(root / "manifest.json", json.dumps(report, indent=2).encode())
    except Exception:
        source.path.unlink(missing_ok=True)
        backup.replace(source.path)
        raise
    # Only metadata changes: all source values were verified identical, so cached orbits stay valid.
    cache = root / "render-cache" / "manifest.json"
    if cache.exists():
        try:
            header = json.loads(cache.read_text())
            if original_digest and header.get("database") == original_digest:
                header["database"] = content_digest
                atomic_bytes(cache, json.dumps(header, sort_keys=True).encode())
        except (OSError, ValueError):
            progress("La caché gráfica se regenerará al abrir la aplicación.")
    overview = root / "overview.json.gz"
    if overview.exists():
        try:
            cached = json.loads(gzip.decompress(overview.read_bytes()))
            if original_digest and cached.get("catalog_digest") == original_digest:
                cached["catalog_digest"] = content_digest
                atomic_bytes(overview, gzip.compress(json.dumps(cached, separators=(",", ":")).encode()))
        except (OSError, ValueError):
            progress("La muestra de referencia se regenerará al abrir la aplicación.")
    if not keep_backup:
        backup.unlink()
    progress(f"Catálogo compacto · {copied:,} cuerpos · {result['after_bytes']/1e6:.1f} MB "
             f"· ahorro {result['saved_bytes']/1e6:.1f} MB")
    return result


if __name__ == "__main__":
    import argparse

    from .data import default_data_dir
    parser = argparse.ArgumentParser()
    parser.add_argument("--refresh", action="store_true")
    arguments = parser.parse_args()
    download_catalog(default_data_dir(), refresh=arguments.refresh,
                     progress=lambda message: print(message, flush=True))
