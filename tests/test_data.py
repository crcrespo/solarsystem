import gzip
import hashlib
import json

import httpx
import numpy as np
import pytest

from solar_atlas.data import (
    FIELDS,
    DataError,
    JPLClient,
    load_snapshot,
    parse_planet_elements,
    parse_sbdb,
    parse_vectors,
)
from solar_atlas.palette import COLORS, group_for


def sbdb_row(**changes):
    row = dict(spkid="20000001", full_name="  1 Ceres  ", pdes="1", **{"class": "MBA"},
               kind="an", neo="N", pha="N", epoch="2461200.5", a="2.77", e=".08",
               i="10.5", om="80.", w="73.", ma="20.", n=".21", diameter=None,
               H="3.3", condition_code="0")
    row.update(changes)
    return [row[field] for field in FIELDS.split(",")]


def test_null_diameter_and_invalid_orbits():
    payload = {"fields": FIELDS.split(","), "data": [sbdb_row(), sbdb_row(e="1.2"),
                                                         sbdb_row(a=None), sbdb_row(n="NaN")]}
    records, skipped = parse_sbdb(payload)
    assert skipped == 3 and len(records) == 1
    assert records[0]["diameter"] is None
    assert records[0]["full_name"] == "1 Ceres"
    assert records[0]["group"] == "MBA"


def test_reject_incomplete_api_schema():
    with pytest.raises(DataError):
        parse_sbdb({"fields": ["a", "e"], "data": []})


def test_csv_vectors_and_elements_column_mapping():
    vectors = {"result": "header\n$$SOE\n2451545.0, A.D. 2000-Jan-01,1,2,3,.1,.2,.3,\n"
                         "2451546.0, A.D. 2000-Jan-02,4,5,6,.4,.5,.6,\n$$EOE\nfooter"}
    table = parse_vectors(vectors)
    np.testing.assert_allclose(table[0], [2451545., 1, 2, 3, .1, .2, .3])
    elements = {"result": "$$SOE\n2451545., date,.1,.9,7,8,9,2451500,1.2,20,21,1,1.1,300,\n$$EOE"}
    record = parse_planet_elements(elements)
    assert record == {"epoch": 2451545., "e": .1, "i": 7., "om": 8., "w": 9.,
                      "n": 1.2, "ma": 20., "a": 1.}


def test_horizons_error_is_not_fabricated_data():
    with pytest.raises(DataError):
        parse_vectors({"result": "No matches found"})


def test_cache_reuse_and_provenance_without_network(tmp_path):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"signature": {"source": "NASA/JPL", "version": "1.0"},
                                        "fields": ["a"], "data": [["1"]]})

    client = JPLClient(tmp_path)
    client.client.close()
    client.client = httpx.Client(transport=httpx.MockTransport(handler))
    first = client.get("https://ssd-api.jpl.nasa.gov/sbdb_query.api", {"limit": 1})
    second = client.get("https://ssd-api.jpl.nasa.gov/sbdb_query.api", {"limit": 1})
    assert first == second and len(calls) == 1
    source = client.sources[0]
    raw = tmp_path / source["raw_file"]
    assert hashlib.sha256(raw.read_bytes()).hexdigest() == source["sha256"]
    assert json.loads(gzip.decompress(raw.read_bytes()))["url"] == source["url"]
    client.close()


def test_corrupt_snapshot_has_actionable_error(tmp_path):
    (tmp_path / "snapshot-standard.json.gz").write_bytes(b"not gzip")
    with pytest.raises(DataError, match="Snapshot dañado"):
        load_snapshot(tmp_path)


def test_original_palette_and_case_sensitive_comet_classification():
    assert COLORS["MBA"] == "#00ada7"
    assert COLORS["TJN"] == "#f38b8a"
    assert group_for("APO", "an") == "NEO"
    assert group_for("JFc", "cn") == "COM"
    assert group_for("CEN", "cn") == "COM"
