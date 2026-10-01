import gzip
import hashlib
import json
import sqlite3

import pytest

from solar_atlas import catalog
from solar_atlas.catalog import FULL_FIELDS, Catalog, create_schema, import_page, normalize_record
from solar_atlas.data import DataError
from solar_atlas.satellites import parse_elements, parse_major_satellites


def record(**changes):
    row = dict(spkid="20000001", full_name="1 Ceres", pdes="1", kind="an", **{"class": "MBA"},
               epoch=2451545., a=2.77, e=.08, i=10.5, om=80., w=73., ma=20., n=.21,
               diameter=939.4, H=3.3, neo="N", pha="N", condition_code="0", q=2.55,
               tp=2451400., per_y=4.6, name="Ceres", orbit_id="1", soln_date="2026-10-01")
    row.update(changes)
    return row


def page(rows, total=None):
    fields = FULL_FIELDS.split(",")
    return {"fields": fields, "data": [[r.get(f) for f in fields] for r in rows],
            "count": total if total is not None else len(rows)}


def legacy_catalog(tmp_path, records):
    root = tmp_path / "full"
    root.mkdir()
    path = root / "catalog.sqlite"
    with sqlite3.connect(path) as connection:
        connection.executescript("""
            CREATE TABLE bodies (spkid TEXT PRIMARY KEY,full_name TEXT,pdes TEXT,kind TEXT,
                                 group_name TEXT,renderable INTEGER,payload TEXT);
            CREATE TABLE pages (offset INTEGER PRIMARY KEY,count INTEGER);
            CREATE VIRTUAL TABLE names USING fts5(full_name,pdes,spkid UNINDEXED);
        """)
        import_page(connection, page(records), 0)
        # Regression: earlier downloads put numeric IDs in the old FTS table.
        connection.execute("UPDATE names SET spkid=CAST(spkid AS INTEGER)")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    (root / "manifest.json").write_text(json.dumps({"complete": True, "count": len(records),
                                                    "database_sha256": digest}))
    return root


def test_legacy_catalog_reads_and_migrates_every_field_with_numeric_search_ids(tmp_path):
    original = [record(condition_code=0, orbit_id=17, e=.9999999999999999, n=1e-12,
                       a=1e9, w=1e-15, ma=1e-16, diameter=None),
                record(spkid="10000001", full_name="C/2026 X1", pdes="2026 X1", kind="cu",
                       a=-2., e=1.2, **{"class": "HYP"}),
                record(spkid="20000002", full_name="2 Pallas", pdes="2", ma=None)]
    root = legacy_catalog(tmp_path, original)
    assert Catalog(tmp_path).search("Ceres")[0]["spkid"] == "20000001"
    cache = root / "render-cache"
    cache.mkdir()
    old_digest = Catalog(tmp_path).digest
    (cache / "manifest.json").write_text(json.dumps({"database": old_digest, "schema": 1}))
    result = catalog.compact_catalog(tmp_path, progress=lambda _: None)
    assert result["count"] == 3 and result["all_fields_verified"]
    converted = Catalog(tmp_path)
    assert converted.compact
    for row in original:
        assert converted.get(row["spkid"]) == normalize_record(row)
    assert converted.search("2026 X")[0]["spkid"] == "10000001"
    assert json.loads((cache / "manifest.json").read_text())["database"] == converted.digest
    assert not (root / "catalog.before-compaction.sqlite").exists()
    assert catalog.compact_catalog(tmp_path, progress=lambda _: None) == result


def test_compaction_aborts_without_replacing_data_if_an_unknown_field_would_be_lost(tmp_path):
    root = legacy_catalog(tmp_path, [record()])
    path = root / "catalog.sqlite"
    with sqlite3.connect(path) as connection:
        row = json.loads(connection.execute("SELECT payload FROM bodies").fetchone()[0])
        row["extra_official_field"] = "preserve me"
        connection.execute("UPDATE bodies SET payload=?", (json.dumps(row),))
    before = path.read_bytes()
    with pytest.raises(DataError, match="campos adicionales"):
        catalog.compact_catalog(tmp_path, progress=lambda _: None)
    assert path.read_bytes() == before
    assert not (root / "catalog.compact-building.sqlite").exists()


def test_compaction_survives_damaged_derived_cache_without_losing_catalogue(tmp_path):
    root = legacy_catalog(tmp_path, [record()])
    cache = root / "render-cache"
    cache.mkdir()
    (cache / "manifest.json").write_text("broken")
    (root / "overview.json.gz").write_bytes(b"broken")
    result = catalog.compact_catalog(tmp_path, progress=lambda _: None)
    assert result["all_fields_verified"]
    assert Catalog(tmp_path).get("20000001") == normalize_record(record())


def test_audit_repairs_external_search_index_and_invalidates_changed_scientific_data(tmp_path):
    root = tmp_path / "full"
    root.mkdir()
    path = root / "catalog.sqlite"
    with sqlite3.connect(path) as connection:
        create_schema(connection)
        import_page(connection, page([record()]), 0)
    old_digest = hashlib.sha256(path.read_bytes()).hexdigest()
    (root / "manifest.json").write_text(json.dumps({"complete": True, "count": 1,
        "database_sha256": old_digest, "data_sha256": "old-content"}))
    raw = root / "verification" / "raw"
    raw.mkdir(parents=True)
    (raw / "ids.json.gz").write_bytes(gzip.compress(json.dumps({
        "url": "https://ssd-api.jpl.nasa.gov/sbdb_query.api", "retrieved_utc": "2026-10-01",
        "payload": {"fields": ["spkid"], "count": 1, "data": [["20000001"]]}
    }).encode()))
    with sqlite3.connect(path) as connection:
        connection.execute("UPDATE bodies SET a=3.0 WHERE spkid=20000001")
        connection.execute("INSERT INTO names(names,rowid,full_name,pdes) VALUES "
                           "('delete',20000001,'1 Ceres','1')")
    assert Catalog(tmp_path).search("Ceres") == []
    report = catalog.audit_catalog(tmp_path, progress=lambda _: None)
    assert report["data_sha256"] != "old-content"
    assert Catalog(tmp_path).search("Ceres")[0]["a"] == 3.0


def test_compact_search_index_follows_updates_and_deletes_without_text_copies():
    with sqlite3.connect(":memory:") as connection:
        create_schema(connection)
        import_page(connection, page([record()]), 0)
        connection.execute("UPDATE bodies SET full_name='Changed Ceres' WHERE spkid=20000001")
        assert connection.execute("SELECT rowid FROM names WHERE names MATCH 'Changed'").fetchone()[0] == 20000001
        connection.execute("DELETE FROM bodies WHERE spkid=20000001")
        assert connection.execute("SELECT rowid FROM names WHERE names MATCH 'Ceres'").fetchall() == []
        connection.execute("INSERT INTO names(names,rank) VALUES ('integrity-check',1)")


def test_full_import_keeps_hyperbolic_parabolic_and_missing_orbits():
    records = [normalize_record(record()), normalize_record(record(a=-2, e=1.2)),
               normalize_record(record(a=None, e=1.)), normalize_record(record(ma=None))]
    assert [r["renderable"] for r in records] == [True, False, False, False]
    assert records[1]["e"] == 1.2 and records[2]["q"] == 2.55


def test_indexed_search_reaches_objects_outside_overview(tmp_path):
    root = tmp_path / "full"
    root.mkdir()
    with sqlite3.connect(root / "catalog.sqlite") as connection:
        create_schema(connection)
        import_page(connection, page([record(), record(spkid="10000001", full_name="C/2026 X1", pdes="2026 X1",
                                                      kind="cu", **{"class": "HYP"}, a=-2., e=1.2)]), 0)
    (root / "manifest.json").write_text(json.dumps({"complete": True, "count": 2}))
    index = Catalog(tmp_path)
    assert index.search("cer")[0]["name"] == "Ceres"
    assert index.search("2026 X")[0]["spkid"] == "10000001"
    assert index.get("10000001")["renderable"] is False
    assert len(index.display_records()) == 1
    assert index.search("' ; DROP TABLE bodies; --") == []
    with sqlite3.connect(root / "catalog.sqlite") as connection:
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert "names_content" not in tables and "names_docsize" not in tables
    assert index.search("Ceres")[0]["spkid"] == "20000001"


def test_full_download_uses_keyset_pages_and_checks_complete_id_inventory(tmp_path, monkeypatch):
    records = [record(), record(spkid="20000002", pdes="2", full_name="2 Pallas"),
               record(spkid="10000001", pdes="X1", full_name="C/2026 X1", e=1.2, a=-2., kind="cu")]
    calls = []

    class Client:
        def __init__(self, _, refresh=False):
            self.refresh = refresh
            self.sources = []

        def get(self, _, params):
            calls.append((dict(params), self.refresh))
            if params.get("info") == "count":
                return {"info": {"count": {"an": 2, "cu": 1}}}
            ordered = sorted(records, key=lambda r: int(r["spkid"]))
            if params.get("fields") == "spkid":
                return {"fields": ["spkid"], "count": 3, "data": [[r["spkid"]] for r in ordered]}
            last = int(json.loads(params["sb-cdata"])["AND"][0].split("|")[-1]) if "sb-cdata" in params else 0
            remaining = [r for r in ordered if int(r["spkid"]) > last]
            return page(remaining[:2], len(remaining))

        def close(self):
            pass

    monkeypatch.setattr(catalog, "JPLClient", Client)
    monkeypatch.setattr(catalog, "PAGE_SIZE", 2)
    report = catalog.download_catalog(tmp_path, progress=lambda _: None)
    assert report["complete"] and report["count"] == 3
    assert report["elliptic_renderable"] == 2
    assert calls[-1][1] is True
    pages = [params for params, _ in calls if "limit" in params]
    assert len(pages) == 2 and "sb-cdata" not in pages[0]
    assert json.loads(pages[1]["sb-cdata"]) == {"AND": ["spkid|GT|20000001"]}
    assert all(params["sb-xfrag"] == "false" and "sb-class" not in params for params in pages)


def test_duplicate_or_incomplete_page_is_not_silently_accepted():
    with sqlite3.connect(":memory:") as connection:
        create_schema(connection)
        with pytest.raises(sqlite3.IntegrityError):
            import_page(connection, page([record(), record()]), 0)
        assert connection.execute("SELECT count(*) FROM bodies").fetchone()[0] == 0
        with pytest.raises(DataError):
            import_page(connection, {"fields": ["spkid"], "data": [["1"]]}, 0)


def test_download_reconciles_new_and_merged_ids_after_paging(tmp_path, monkeypatch):
    original = record()
    merged = record(spkid="20000002", pdes="2", full_name="Old merged object")
    added = record(spkid="10000001", pdes="X1", full_name="New comet", e=1.2, a=-2., kind="cu")

    class Client:
        def __init__(self, *_):
            self.sources = []

        def get(self, _, params):
            if params.get("info"):
                return {"info": {"count": {"an": 2}}}
            if params.get("fields") == "spkid":
                return {"fields": ["spkid"], "count": 2,
                        "data": [[original["spkid"]], [added["spkid"]]]}
            if "sb-cdata" in params:
                assert json.loads(params["sb-cdata"]) == {"OR": ["spkid|EQ|10000001"]}
                return page([added])
            return page([original, merged])

        def close(self):
            pass

    monkeypatch.setattr(catalog, "JPLClient", Client)
    report = catalog.download_catalog(tmp_path, progress=lambda _: None)
    assert report["count"] == 2 and report["reconciled_new_ids"] == 1
    assert report["removed_or_merged_ids"] == 1
    index = Catalog(tmp_path)
    assert index.get(merged["spkid"]) is None and index.get(added["spkid"]) is not None


def test_satellite_parser_preserves_frame_and_excludes_spacecraft_barycentres():
    html = "<table><tr>"+"".join(f"<th>{f}</th>" for f in ["ID", "Planet", "Satellite", "Code", "Frame"])+"</tr>"
    html += "<tr><td>1</td><td>Mars</td><td>Phobos</td><td>401</td><td>Laplace</td></tr></table>"
    assert parse_elements(html)[0]["Frame"] == "Laplace"
    lines = []
    for code, name in [(301, "Moon"), (399, "Earth"), (65067, "S2004_S31"), (-31, "Spacecraft"), (120065803, "Dimorphos")]:
        lines.append(f"{code:9d}  {name:<34} {'':11}  ")
    satellites = parse_major_satellites("\n".join(lines))
    assert [s["command"] for s in satellites] == ["301", "65067", "120065803"]
    assert [s["parent_command"] for s in satellites] == ["399", "699", "20065803"]
