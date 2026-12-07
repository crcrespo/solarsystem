import gzip
import hashlib
import sqlite3

import numpy as np
import pytest

from solar_atlas.galaxy_data import (
    SUN_DISTANCE_KPC,
    SUN_POSITION,
    build_galaxy,
    fetch_gaia,
    galactic_positions,
    load_gaia,
    store_gaia,
)

PAYLOAD = (b"source_id,ra,dec,parallax,parallax_error,phot_g_mean_mag,bp_rp,ref_epoch\n"
           b"1234567890123456789,22.345678901234,45.123456789012,20.123456789,.0234,7.5,1.2,2016.0\n"
           b"2345678901234567890,120.0123456789,-32.5,10.23456789,.02,8.7,,2016.0\n")


def test_gaia_sqlite_preserves_ids_scientific_values_and_original_response(tmp_path):
    sample = store_gaia(tmp_path, PAYLOAD)
    assert sample.ids.tolist() == [1234567890123456789, 2345678901234567890]
    assert sample.positions.dtype == np.float64
    assert sample.metadata["response_sha256"] == hashlib.sha256(PAYLOAD).hexdigest()
    assert gzip.decompress((tmp_path/"gaia-dr3-nearby.csv.gz").read_bytes()) == PAYLOAD
    with sqlite3.connect(tmp_path/"gaia.sqlite") as db:
        row = db.execute("SELECT ra,dec,parallax,parallax_error,bp_rp FROM stars ORDER BY g").fetchall()
    assert row[0] == (22.345678901234, 45.123456789012, 20.123456789, .0234, 1.2)
    assert row[1][-1] is None
    np.testing.assert_array_equal(load_gaia(tmp_path).positions, sample.positions)
    assert np.isnan(sample.colors[1])


def test_galactic_frame_preserves_heliocentric_inverse_parallax_distances():
    parallax = np.array([2.1, 12.3, 600.])
    positions = galactic_positions([0., 90., 266.4], [0., -40., 70.], parallax)
    np.testing.assert_allclose(np.linalg.norm(positions-SUN_POSITION, axis=1), 1/parallax,
                               atol=1e-12, rtol=1e-12)
    assert np.linalg.norm(SUN_POSITION) == pytest.approx(SUN_DISTANCE_KPC)


@pytest.mark.parametrize("parallax", [[0.], [-1.], [np.nan]])
def test_reject_invalid_distances(parallax):
    with pytest.raises(ValueError):
        galactic_positions([0.], [0.], parallax)


def test_invalid_download_cannot_replace_working_cache(tmp_path):
    original = store_gaia(tmp_path, PAYLOAD)
    with pytest.raises(ValueError):
        store_gaia(tmp_path, PAYLOAD.replace(b"20.123456789", b"-20.123456789"))
    np.testing.assert_array_equal(load_gaia(tmp_path).positions, original.positions)


def test_local_gaia_cache_does_not_require_network(tmp_path, monkeypatch):
    store_gaia(tmp_path, PAYLOAD)
    monkeypatch.setattr("solar_atlas.galaxy_data.httpx.get",
                        lambda *a, **k: pytest.fail("Una caché válida no debe consultar la red"))
    assert len(fetch_gaia(tmp_path).ids) == 2


def test_galaxy_is_deterministic_finite_and_uses_immutable_geometry():
    first, second = build_galaxy(20000), build_galaxy(20000)
    np.testing.assert_array_equal(first.positions, second.positions)
    assert np.isfinite(first.positions).all()
    assert first.positions.dtype == np.float32
    assert first.positions.shape == (20000, 3)
    assert np.std(first.positions[:, 2]) < np.std(first.positions[:, 0])*.2
    assert np.all((first.colors >= 0) & (first.colors <= 1))
