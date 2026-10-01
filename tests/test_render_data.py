import json
import sqlite3

import numpy as np

from solar_atlas.catalog import FULL_FIELDS, Catalog, create_schema, import_page
from solar_atlas.mechanics import Elements
from solar_atlas.render_data import (
    GROUP_NAMES,
    prepare_cloud,
    prepared_positions,
    progressive_order,
)


def catalogue(tmp_path):
    records = [dict(spkid=str(20000000+i), full_name=f"Object {i}", pdes=str(i), kind="an",
                    **{"class": "MBA" if i < 3 else "TJN"}, epoch=2451545., a=2.7, e=.1,
                    i=10., om=80., w=70., ma=20., n=.2, diameter=None) for i in range(1, 5)]
    records.append({**records[0], "spkid": "10000001", "a": -2., "e": 1.2})
    root = tmp_path / "full"
    root.mkdir()
    fields = FULL_FIELDS.split(",")
    with sqlite3.connect(root / "catalog.sqlite") as connection:
        create_schema(connection)
        import_page(connection, {"fields": fields,
                                 "data": [[row.get(f) for f in fields] for row in records]}, 0)
    (root / "manifest.json").write_text(json.dumps({"database_sha256": "test-digest",
                                                    "elliptic_renderable": 4}))
    return Catalog(tmp_path), records[:4]


def test_cache_contains_all_ellipses_correct_axes_and_identifiers(tmp_path):
    catalog, records = catalogue(tmp_path)
    cloud = prepare_cloud(catalog, 2451545.)
    assert cloud.count == 4 and not cloud.vertices.flags.writeable
    assert set(cloud.spkids) == {int(row["spkid"]) for row in records}
    np.testing.assert_array_equal(cloud.vertices["a_id"], np.arange(1, 5))
    for index, spkid in enumerate(cloud.spkids):
        record = next(row for row in records if int(row["spkid"]) == spkid)
        p, q = Elements.from_records([record]).basis()
        np.testing.assert_allclose(cloud.vertices["a_p"][index], p[0], atol=1e-7)
        np.testing.assert_allclose(cloud.vertices["a_q"][index], q[0], atol=1e-7)
        for days in (-730, 0, 730):
            expected = Elements.from_records([record]).positions(2451545.+days)
            np.testing.assert_allclose(prepared_positions(cloud.vertices[index:index+1], days),
                                       expected, atol=2e-6)
        assert GROUP_NAMES[cloud.groups[index]] == ("MBA" if int(record["pdes"]) < 3 else "TJN")


def test_cache_reuses_computation_and_rebuilds_when_date_or_catalog_changes(tmp_path, monkeypatch):
    catalog, _ = catalogue(tmp_path)
    cloud = prepare_cloud(catalog, 2451545.)
    original = catalog.connect
    monkeypatch.setattr(catalog, "connect", lambda: (_ for _ in ()).throw(AssertionError("DB read")))
    cached = prepare_cloud(catalog, 2451545.)
    np.testing.assert_array_equal(cached.vertices, cloud.vertices)
    monkeypatch.setattr(catalog, "connect", original)
    rebuilt = prepare_cloud(catalog, 2451546.)
    assert not np.array_equal(rebuilt.vertices["a_elements"], cloud.vertices["a_elements"])
    # A truncated array is regenerated from official local data.
    (catalog.root / "render-cache" / "vertices.npy").write_bytes(b"broken")
    assert prepare_cloud(catalog, 2451546.).count == 4


def test_progressive_samples_are_stable_nested_and_reach_every_family():
    groups = np.array([0]*5000+[1]*100+[2]*10, dtype=np.uint8)
    named = np.zeros(len(groups), dtype=np.uint8)
    named[1], named[2] = 2, 1
    order = progressive_order(groups, named)
    np.testing.assert_array_equal(order, progressive_order(groups, named))
    assert order[0] == 1 and order[1] == 2
    assert set(order[:100]) < set(order[:200])
    assert set(groups[order[:100]]) == {0, 1, 2}
    assert len(set(order)) == len(groups)
