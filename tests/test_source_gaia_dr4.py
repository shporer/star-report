"""Gaia DR4 lookups and sources (gaiadr4.* tables in the ESA TAP service)."""

import pytest
from conftest import load_fixture

from star_report.sources import gaia_dr4
from star_report.sources.gaia_dr4 import (
    GaiaCore, GaiaEpochStats, GaiaNeighbors, GaiaNss, GaiaVari)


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


# ---- gaia_nss and gaia_neighbors (DR4) ----


def test_nss_resolved_pair(ctx_for):
    rows = GaiaNss().parse(load_fixture("gaia_nss", "TIC_415768242"), ctx_for("TIC_415768242"))
    pair = next(r for r in rows if r["kind"] == "resolved_pair")
    assert pair["secondary_id"] == "2723701068932330368" and pair["type"] == "ResolvedPairLinear"
    assert 440 < pair["sep_mas"] < 460 and 190 < pair["sep_au"] < 210 and 70 < pair["pa_deg"] < 85


def test_nss_malformed(ctx):
    assert GaiaNss().parse({}, ctx) is None and GaiaNss().parse("x", ctx) is None
    rows = GaiaNss().parse({"nss_resolved_pair": [{"source_id_secondary": "abc",
                                                   "separation": "n/a"}]}, ctx)
    assert rows[0]["secondary_id"] is None and rows[0]["sep_mas"] is None


def test_neighbors_dr4_companion(ctx_for):
    rows = GaiaNeighbors().parse(load_fixture("gaia_neighbors", "TIC_415768242"),
                                 ctx_for("TIC_415768242"))
    comp = next(r for r in rows if r["source_id"] == "2723701068932330368")
    assert 3.2 < comp["delta_g"] < 3.4


def test_neighbors_malformed(ctx):
    assert GaiaNeighbors().parse({"a": 1}, ctx) is None
    rows = GaiaNeighbors().parse([{"source_id": "x", "phot_g_mean_mag": "bright"}, None], ctx)
    assert rows == [{"source_id": None, "ra": None, "dec": None, "G": None, "bp_rp": None,
                     "dist_arcsec": None, "delta_g": None}]


# ---- gaia_vari and gaia_epoch_stats (DR4) ----


def test_vari_dr4_rotation(ctx_for):
    d = GaiaVari().parse(load_fixture("gaia_vari", "TIC_133788692"), ctx_for("TIC_133788692"))
    assert any(p["type"] == "rotation_modulation" and 1.17 < p["period_d"] < 1.23
               for p in d["periods"])


def test_vari_dr4_column_maps(ctx):
    raw = {"summary": {"source_id": 1, "in_vari_eclipsing_binary": True,
                       "in_vari_long_period_variable": True, "in_vari_flaring_star": True,
                       "num_selected_g_fov": 120, "std_dev_mag_g_fov": 0.02,
                       "range_mag_g_fov": 0.1, "time_duration_g_fov": 3800.0},
           "classifier": [{"classifier_name": "c", "classifier_best_class_name": "ECL",
                           "classifier_best_class_prob": 0.9996}],
           "periods": {"eclipsing_binary": [{"frequency": 2.0}],
                       "long_period_variable": [{"model_phot_frequency": 0.01}],
                       "short_timescale": [{"frequency": 0}, {"frequency": "x"}]},
           "flares": [{"num_flares": 3}]}
    d = GaiaVari().parse(raw, ctx)
    assert d["classes"] == [{"classifier": "c", "class": "ECL", "score": 0.9996}]
    assert {(p["type"], round(p["period_d"], 6)) for p in d["periods"]} == {
        ("eclipsing_binary", 0.5), ("long_period_variable", 100.0)}
    assert d["flares"] == 3
    assert d["g_stats"] == {"n": 120, "std_mag": 0.02, "range_mag": 0.1, "span_d": 3800.0}


def test_epoch_stats_pair_star(ctx_for):
    d = GaiaEpochStats().parse(load_fixture("gaia_epoch_stats", "TIC_415768242"),
                               ctx_for("TIC_415768242"))
    assert d["rv"]["n"] == 16 and 4.4 < d["rv"]["ratio"] < 4.5
    assert d["scan"]["g_sig"] > 20 and d["scan"]["astro_sig"] > 15


def test_epoch_stats_malformed(ctx):
    assert GaiaEpochStats().parse({"rv": [], "spurious": []}, ctx) is None
    assert GaiaEpochStats().parse("junk", ctx) is None
    d = GaiaEpochStats().parse({"rv": [{"num_selected_rv": "x"}], "spurious": None}, ctx)
    assert d["rv"]["n"] is None and d["scan"] is None


def test_epoch_stats_caches_nothing_partial(ctx, monkeypatch):
    def fake(url, adql, session):
        if "spurious_signal" in adql:
            raise RuntimeError("HTTP 503")
        return [{"source_id": 1, "num_selected_rv": 12}]
    monkeypatch.setattr(gaia_dr4, "tap_rows", fake)
    with pytest.raises(RuntimeError, match="HTTP 503"):
        GaiaEpochStats().fetch(ctx)


def test_epoch_stats_query_and_malformed_id(ctx, monkeypatch):
    calls = []
    monkeypatch.setattr(gaia_dr4, "tap_rows", lambda url, adql, s: calls.append(adql) or [])
    q = GaiaEpochStats().query(ctx)
    assert q["release"] == "dr4" and q["source_id"] == ctx.identity.gaia_dr4_id
    ctx.identity = ctx.identity.model_copy(update={"gaia_dr4_id": "1 OR 1=1"})
    assert GaiaEpochStats().fetch(ctx) == {"rv": [], "spurious": []} and calls == []
