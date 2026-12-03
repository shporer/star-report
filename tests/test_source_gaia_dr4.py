"""Gaia DR4 lookups and sources (gaiadr4.* tables in the ESA TAP service)."""

import pytest

from star_report.sources import gaia_dr4


def test_dr4_from_dr3_query_and_rows(monkeypatch):
    seen = []
    monkeypatch.setattr(gaia_dr4, "tap_rows", lambda url, adql, s: seen.append(adql) or [
        {"source_id": 2723701068932330496, "dr3_source_id": 2723701068931866752,
         "angular_distance": 1.127, "magnitude_difference": 0.007, "probable_match": True}])
    rows = gaia_dr4.dr4_from_dr3("2723701068931866752", None)
    assert "gaiadr4.dr3_neighbourhood" in seen[0]
    assert "dr3_source_id = 2723701068931866752" in seen[0]
    assert rows[0]["source_id"] == "2723701068932330496"
    assert rows[0]["dr3_source_id"] == "2723701068931866752"
    assert rows[0]["probable_match"] is True


def test_dr3_from_dr4_queries_by_dr4_id(monkeypatch):
    seen = []
    monkeypatch.setattr(gaia_dr4, "tap_rows", lambda url, adql, s: seen.append(adql) or [])
    assert gaia_dr4.dr3_from_dr4("44", None) == []
    assert "WHERE source_id = 44" in seen[0] and "gaiadr4.dr3_neighbourhood" in seen[0]


def test_dr4_ids_are_coerced(monkeypatch):
    monkeypatch.setattr(gaia_dr4, "tap_rows", lambda *a: pytest.fail("queried"))
    for bad in ("12; DROP", "1e5", ""):
        for fn in (gaia_dr4.dr3_from_dr4, gaia_dr4.dr4_from_dr3, gaia_dr4.by_id):
            with pytest.raises(ValueError):
                fn(bad, None)


def test_dr4_by_id(monkeypatch):
    seen = []
    monkeypatch.setattr(gaia_dr4, "tap_rows", lambda url, adql, s: seen.append(adql) or [
        {"source_id": 44, "ra": 1.0, "dec": 2.0, "ref_epoch": 2017.5}])
    row = gaia_dr4.by_id("44", None)
    assert "FROM gaiadr4.gaia_source" in seen[0] and "source_id = 44" in seen[0]
    assert row["source_id"] == "44" and row["ref_epoch"] == 2017.5


def test_dr4_cone_uses_dr4_table():
    adql = gaia_dr4.cone_adql(1.0, 2.0, 3.0)
    assert "FROM gaiadr4.gaia_source" in adql and "ORDER BY dist_arcsec" in adql
