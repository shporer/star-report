"""Gaia DR4 lookups and sources (gaiadr4.* tables in the ESA TAP service)."""

import pytest
from conftest import load_fixture

from star_report.sources import gaia_dr4
from star_report.sources.gaia_dr4 import GaiaCore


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


# ---- gaia_core (DR4) ----


def test_core_dr4_pair_star(ctx_for):
    d = GaiaCore().parse(load_fixture("gaia_core", "TIC_415768242"), ctx_for("TIC_415768242"))
    assert d["source_id"] == "2723701068932330496" and d["ruwe"] is None
    assert d["astrometry_origin"] == "gaia_source_environment" and d["non_single_star"] == 8
    assert abs(d["parallax"] - 2.0003) < 1e-3 and d["ref_epoch"] == 2017.5
    assert "teff_gspphot" in d["ap"] and "distance_gspphot_upper" in d["ap"]


def test_core_dr4_malformed(ctx):
    assert GaiaCore().parse([], ctx) is None
    assert GaiaCore().parse([{"source_id": None, "ruwe": "x"}], ctx)["source_id"] is None


def test_core_dr4_query_and_skip(ctx):
    assert GaiaCore().query(ctx)["release"] == "dr4"
    ctx.identity = ctx.identity.model_copy(update={"gaia_dr4_id": None})
    assert GaiaCore().skip_reason(ctx) == "no Gaia DR4 ID"


def test_core_dr4_epoch_flags(ctx_for):
    """has_epoch_rvs is a short code in DR4 (2 or 3 for these stars), not a boolean."""
    d = GaiaCore().parse(load_fixture("gaia_core", "TIC_415768242"), ctx_for("TIC_415768242"))
    assert d["has_epoch_rvs"] == 2 and d["has_epoch_rv"] is True
    assert d["phot_variable_flag"] == "POSSIBLE" and d["phot_variable_best_class"] is None
