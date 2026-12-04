"""Derived tables, names and flags, pinned with synthetic source results."""

from __future__ import annotations

import pytest

from star_report.config import load_config
from star_report.derive import (
    description_line,
    disagree,
    display_name,
    flags,
    gaia_dr4_label,
    gaia_periods,
    header_line,
    parameter_rows,
    simbad_references,
    slugify,
)
from star_report.models import ParamCell, Position, SourceResult, StarIdentity


@pytest.fixture(scope="module")
def cfg(tmp_path_factory):
    return load_config(cwd=tmp_path_factory.mktemp("cfg"))


def ok(source, data):
    return SourceResult(source=source, status="ok", data=data)


def failed(source):
    return SourceResult(source=source, status="error", error="boom")


def identity():
    return StarIdentity(
        input="x", main_name="x", resolved_via="simbad",
        position=Position(ra=1.0, dec=2.0, epoch=2000.0, source="simbad"),
    )


def row(rows, key):
    return next((r for r in rows if r.key == key), None)


@pytest.mark.parametrize("main_id,display,slug", [
    ("HD 209458", "HD 209458", "HD_209458"),
    ("NAME Barnard's star", "Barnard's star", "Barnards_star"),
    ("* alf Lyr", "alf Lyr", "alf_Lyr"),
    ("V* V1298 Tau", "V1298 Tau", "V1298_Tau"),
    ("TIC 420814525", "TIC 420814525", "TIC_420814525"),
    ("2MASS J22031077+1853036", "2MASS J22031077+1853036", "2MASS_J22031077+1853036"),
    ("***", "***", "star"),
])
def test_names(main_id, display, slug):
    assert display_name(main_id) == display
    assert slugify(display) == slug


def test_gaia_dr3_prefers_gspspec(cfg):
    gaia = {"ap": {"teff_gspspec": 5950.0, "teff_gspspec_lower": 5910.0,
                   "teff_gspspec_upper": 5990.0, "teff_gspphot": 6100.0,
                   "teff_gspphot_lower": 6090.0, "teff_gspphot_upper": 6110.0}}
    rows = parameter_rows({"gaia_core_dr3": ok("gaia_core_dr3", gaia)}, cfg.parameters)
    assert row(rows, "teff").cells["gaia_dr3"] == ParamCell(value=5950, err=40, note="GSP-Spec")


@pytest.mark.parametrize("key", ["teff", "logg", "mh"])
def test_gaia_dr4_prefers_gspphot(cfg, key):
    """DR4's GSP-Spec (ap_rvs) reaches G ~ 14, where it is poor: TIC 415768242 has GSP-Spec
    Teff 3966 ± 323 K against GSP-Phot 5038 K and TIC 4735 K."""
    ap = {f"{key}_gspspec": 3966.0, f"{key}_gspspec_lower": 3643.0,
          f"{key}_gspspec_upper": 4289.0, f"{key}_gspphot": 5038.0,
          f"{key}_gspphot_lower": 5018.0, f"{key}_gspphot_upper": 5058.0}
    rows = parameter_rows({"gaia_core": ok("gaia_core", {"ap": ap})}, cfg.parameters)
    cell = row(rows, key).cells["gaia"]
    assert (cell.value, cell.err, cell.note) == (5038, 20, "GSP-Phot")


def test_gaia_dr4_falls_back_to_gspspec(cfg):
    gaia = {"ap": {"teff_gspphot": None, "teff_gspspec": 5950.0,
                   "teff_gspspec_lower": 5910.0, "teff_gspspec_upper": 5990.0}}
    rows = parameter_rows({"gaia_core": ok("gaia_core", gaia)}, cfg.parameters)
    assert row(rows, "teff").cells["gaia"] == ParamCell(value=5950, err=40, note="GSP-Spec")


def test_distance_prefers_photogeo(cfg):
    dist = {"r_med_photogeo": 48.0, "r_lo_photogeo": 47.0, "r_hi_photogeo": 49.0,
            "r_med_geo": 50.0, "r_lo_geo": 49.0, "r_hi_geo": 51.0}
    rows = parameter_rows({"gaia_core_dr3": ok("gaia_core_dr3", {"distance": dist})},
                          cfg.parameters)
    assert row(rows, "distance").cells["gaia_dr3"] == ParamCell(
        value=48.0, err=1.0, note="Bailer-Jones photogeo")


def test_sigma_rule():
    assert disagree(ParamCell(value=6000, err=50), ParamCell(value=6300, err=50), 3, 0.1, None)
    assert not disagree(ParamCell(value=6000, err=100), ParamCell(value=6200, err=100), 3, 0.1, None)


def test_fraction_rule():
    assert disagree(ParamCell(value=1.0), ParamCell(value=1.2), 3, 0.1, None)
    assert not disagree(ParamCell(value=1.0), ParamCell(value=1.05), 3, 0.1, None)


def test_absolute_rule_for_logg(cfg):
    tic = lambda v: ok("tic", {"logg": v})  # noqa: E731
    gaia = {"ap": {"logg_gspspec": 4.40}}
    for other, expected in [(4.55, False), (4.70, True)]:
        rows = parameter_rows({"gaia_core": ok("gaia_core", gaia), "tic": tic(other)},
                              cfg.parameters)
        assert row(rows, "logg").disagree is expected


def test_row_disagree_and_fraction_via_rows(cfg):
    gaia = {"ap": {"radius_flame": 1.0}}
    rows = parameter_rows({"gaia_core": ok("gaia_core", gaia),
                           "tic": ok("tic", {"rad": 1.2})}, cfg.parameters)
    assert row(rows, "radius").disagree is True


def test_rows_skip_missing_sources(cfg):
    results = {"gaia_core": failed("gaia_core"),
               "tic": ok("tic", {"Teff": 5900, "e_Teff": 100, "Tmag": 7.0})}
    rows = parameter_rows(results, cfg.parameters)
    assert [r.key for r in rows] == ["teff", "Tmag"]
    assert all(set(r.cells) == {"tic"} for r in rows)
    assert row(rows, "teff").cells["tic"] == ParamCell(value=5900, err=100)
    assert not any(r.disagree for r in rows)


def test_description_line(cfg):
    results = {
        "simbad": ok("simbad", {"sp_type": "G0V", "V": 7.65}),
        "gaia_core": ok("gaia_core", {"ap": {"distance_gspphot": 48.3}}),
        "gaia_core_dr3": ok("gaia_core_dr3", {"distance": {"r_med_photogeo": 47.0}}),
        "tic": ok("tic", {"d": 50.04}),
    }
    rows = parameter_rows(results, cfg.parameters)
    assert description_line(results, rows) == "G0V, V = 7.65, 48.3 pc"
    del results["gaia_core"]
    rows = parameter_rows(results, cfg.parameters)
    assert description_line(results, rows) == "G0V, V = 7.65, 47.0 pc"
    results2 = {"simbad": ok("simbad", {"sp_type": None, "V": 7.65}),
                "tic": ok("tic", {"d": 50.04})}
    rows2 = parameter_rows(results2, cfg.parameters)
    assert description_line(results2, rows2) == "V = 7.65, 50.0 pc"
    assert description_line({}, []) == ""


@pytest.mark.parametrize("result,text", [
    (ok("simbad", {"nbref": 1203}), "SIMBAD: 1203 references"),
    (ok("simbad", {"nbref": 1}), "SIMBAD: 1 reference"),
    (ok("simbad", {"nbref": 0}), "SIMBAD: 0 references"),
    (ok("simbad", {"nbref": 12.0}), "SIMBAD: 12 references"),
    (ok("simbad", {"nbref": None}), ""),
    (ok("simbad", {"nbref": "1203"}), ""),
    (ok("simbad", {"nbref": True}), ""),
    (ok("simbad", {"nbref": float("nan")}), ""),
    (ok("simbad", {"nbref": float("inf")}), ""),
    (ok("simbad", {}), ""),
    (ok("simbad", ["not", "a", "dict"]), ""),
    (SourceResult(source="simbad", status="empty"), ""),
    (failed("simbad"), ""),
])
def test_simbad_references(result, text):
    assert simbad_references({"simbad": result}) == text


def test_header_line(cfg):
    results = {"simbad": ok("simbad", {"sp_type": "G0V", "V": 7.65, "nbref": 1203})}
    rows = parameter_rows(results, cfg.parameters)
    assert header_line(results, rows) == "G0V, V = 7.65 · SIMBAD: 1203 references"
    assert header_line({"simbad": ok("simbad", {"nbref": 3})}, []) == "SIMBAD: 3 references"
    assert header_line({}, []) == simbad_references({}) == ""


def test_core_flags(cfg):
    results = {
        "gaia_core": ok("gaia_core", {"ruwe": 2.4, "phot_variable_flag": "VARIABLE",
                                      "non_single_star": 1}),
        "tic": ok("tic", {"contratio": 0.35}),
    }
    assert flags(identity(), results, cfg.flags) == [
        "Gaia DR4 RUWE 2.4: possible unresolved companion",
        "TIC contamination ratio 0.35",
        "Gaia DR4 flags the star as photometrically variable",
        "Gaia DR4 non-single-star flag set",
    ]
    quiet = {
        "gaia_core": ok("gaia_core", {"ruwe": 1.0, "phot_variable_flag": "NOT_AVAILABLE",
                                      "non_single_star": 0}),
        "tic": ok("tic", {"contratio": 0.01}),
    }
    assert flags(identity(), quiet, cfg.flags) == []
    assert flags(identity(), {"gaia_core": failed("gaia_core")}, cfg.flags) == []


def _flags_for(results):
    return flags(identity(), results, load_config(cwd=__import__("pathlib").Path("/tmp")).flags)


def test_companion_flags_in_order():
    results = {
        "exoplanet_archive": ok("exoplanet_archive", {
            "planets": [{"name": "a b"}, {"name": "a c"}],
            "tois": [{"toi": "700.01", "disposition": "CP"}, {"toi": "700.02", "disposition": None}],
            "kois": [{"koi": "K00001.01", "disposition": "CONFIRMED"}], "k2": []}),
        "exofop": ok("exofop", {"tois": [{"toi": "9.01", "disp_tfop": "PC"}]}),
        "gaia_nss": ok("gaia_nss", [{"type": "SB1", "period_d": 12.345},
                                    {"type": "Astrometric", "period_d": None}]),
        "gaia_vari": ok("gaia_vari", {"classes": [{"class": "EP"}],
                                      "periods": [{"type": "planetary_transit", "period_d": 0.899005}]}),
        "vsx": ok("vsx", [{"name": "V0376 Peg", "type": "EP", "period_d": 3.52474859},
                          {"name": "X", "type": "RR", "period_d": None}]),
        "wds": ok("wds", [{"wds": "00001+0001", "disc": "AB", "comp": "C", "sep_arcsec": 4.26,
                           "last_obs": 2015}]),
        "sb9": ok("sb9", [{"period_d": 2.8673, "k1_kms": 80.1}]),
        "wide_binaries": ok("wide_binaries", [{"companion": "123", "sep_arcsec": 10.04,
                                               "sep_au": 1500.4, "R_chance": 0.00123}]),
    }
    assert _flags_for(results) == [
        "2 confirmed planets",
        "TOIs: 700.01 (CP), 700.02",
        "KOIs: K00001.01 (CONFIRMED)",
        "Gaia DR4 SB1 orbit, P = 12.35 d",
        "Gaia DR4 Astrometric solution",
        "Gaia DR4 variability class: EP",
        "Gaia DR4 planetary_transit period 0.899 d",
        "VSX: V0376 Peg, type EP, P = 3.52474859 d",
        "VSX: X, type RR",
        "WDS 00001+0001 AB C: 4.3″ (observed 2015)",
        "SB9 orbit: P = 2.8673 d, K1 = 80.1 km/s",
        "Gaia wide binary: Gaia DR3 123 at 10.0″ (1500 au), R = 0.0012",
    ]


def test_toi_flag_fallback_and_singular():
    results = {
        "exoplanet_archive": failed("exoplanet_archive"),
        "exofop": ok("exofop", {"tois": [{"toi": "9.01", "disp_tfop": "PC"}]}),
    }
    assert _flags_for(results) == ["TOIs: 9.01 (PC)"]
    one = {"exoplanet_archive": ok("exoplanet_archive", {"planets": [{"name": "p"}], "tois": [],
                                                         "kois": [], "k2": []}),
           "exofop": ok("exofop", {"tois": [{"toi": "9.01", "disp_tfop": "PC"}]})}
    assert _flags_for(one) == ["1 confirmed planet"]


def test_ctoi_flag_from_exofop_after_tois():
    results = {
        "exoplanet_archive": ok("exoplanet_archive", {
            "planets": [], "tois": [{"toi": "700.01", "disposition": None}],
            "kois": [{"koi": "K00001.01", "disposition": None}], "k2": []}),
        "exofop": ok("exofop", {"tois": [], "ctois": [
            {"ctoi": "TIC 410355638.01", "disposition": None, "notes": None},
            {"ctoi": "TIC 410355638.02", "disposition": "PC"},
            {"notes": "no identifier"}, "junk"]}),
    }
    assert _flags_for(results) == ["TOIs: 700.01", "CTOIs: TIC 410355638.01, TIC 410355638.02 (PC)",
                                   "KOIs: K00001.01"]


@pytest.mark.parametrize("exofop", [
    failed("exofop"),
    ok("exofop", {"tois": [], "ctois": None}),
    ok("exofop", {"tois": [], "ctois": "TIC 1.01"}),
    ok("exofop", ["not", "a", "dict"]),
])
def test_no_ctoi_flag_without_usable_exofop_ctois(exofop):
    assert _flags_for({"exofop": exofop}) == []


def test_companion_flags_tolerate_missing_fields():
    results = {"wide_binaries": ok("wide_binaries", [{"companion": "1", "sep_arcsec": 3.0,
                                                      "sep_au": None, "R_chance": None}])}
    out = _flags_for(results)
    assert out == ["Gaia wide binary: Gaia DR3 1 at 3.0″"]
    assert not any("None" in f for f in out)


# ---- Gaia DR4 ----


def test_pair_star_flags(cfg):
    results = {"gaia_core": ok("gaia_core", {"ruwe": None, "non_single_star": 8,
                   "phot_variable_flag": "VARIABLE", "phot_variable_best_class": "ECL",
                   "phot_variable_score": 0.9996}),
               "gaia_core_dr3": ok("gaia_core_dr3", {"ruwe": 2.26}),
               "gaia_epoch_stats": ok("gaia_epoch_stats", {
                   "rv": {"n": 16, "ratio": 4.433, "std_kms": 56.8, "range_kms": 198.0},
                   "scan": {"g_freq": 2.0, "g_log_fap": -9.3, "g_sig": 23.1, "astro_sig": 16.2}})}
    out = flags(identity(), results, cfg.flags)
    assert "Gaia DR3 RUWE 2.3: possible unresolved companion" in out
    assert "Gaia DR4 flags the star as photometrically variable (best class ECL, score 1.00)" in out
    assert "Gaia DR4 non-single-star flag set" in out
    assert "Gaia DR4 RV scatter 4.4× the errors over 16 epochs (σ = 56.8 km/s, range 198 km/s)" in out
    assert ("Gaia DR4 G-band variation follows the scan direction (significance 23): "
            "likely light from a close neighbor") in out
    assert ("Gaia DR4 astrometric signal follows the scan direction (significance 16): "
            "likely a close neighbor") in out
    assert not any(f.startswith(("Gaia DR4 G-band period", "Gaia DR4 RUWE")) for f in out)


def test_flag_order(cfg):
    results = {"gaia_core": ok("gaia_core", {"ruwe": 1.6, "phot_variable_flag": "VARIABLE",
                                             "non_single_star": 1}),
               "gaia_core_dr3": ok("gaia_core_dr3", {"ruwe": 1.5}),
               "tic": ok("tic", {"contratio": 0.35}),
               "gaia_epoch_stats": ok("gaia_epoch_stats", {
                   "rv": {"n": 12, "ratio": 3.5},
                   "scan": {"g_freq": 4.0, "g_log_fap": -5.0, "g_sig": 2.0, "astro_sig": 12.0}})}
    assert flags(identity(), results, cfg.flags) == [
        "Gaia DR4 RUWE 1.6: possible unresolved companion",
        "Gaia DR3 RUWE 1.5: possible unresolved companion",
        "TIC contamination ratio 0.35",
        "Gaia DR4 flags the star as photometrically variable",
        "Gaia DR4 non-single-star flag set",
        "Gaia DR4 RV scatter 3.5× the errors over 12 epochs",
        "Gaia DR4 astrometric signal follows the scan direction (significance 12): "
        "likely a close neighbor",
        "Gaia DR4 G-band period 0.2500 d (FAP 1e-05)",
    ]


def test_variable_flag_with_a_class_and_no_score(cfg):
    results = {"gaia_core": ok("gaia_core", {"phot_variable_flag": "VARIABLE",
                                             "phot_variable_best_class": "RS",
                                             "phot_variable_score": "x"})}
    assert flags(identity(), results, cfg.flags) == [
        "Gaia DR4 flags the star as photometrically variable (best class RS)"]


def _epoch(rv=None, scan=None):
    return {"gaia_epoch_stats": ok("gaia_epoch_stats", {"rv": rv, "scan": scan})}


@pytest.mark.parametrize("ratio,n,flagged", [(3.0, 10, True), (2.99, 10, False), (3.0, 9, False)])
def test_rv_threshold(cfg, ratio, n, flagged):
    out = flags(identity(), _epoch(rv={"n": n, "ratio": ratio, "std_kms": 1.0}), cfg.flags)
    assert any(f.startswith("Gaia DR4 RV scatter") for f in out) is flagged


@pytest.mark.parametrize("sig,flagged", [(10.0, False), (10.01, True), (6.06, False)])
def test_scan_threshold(cfg, sig, flagged):
    """Barnard's star, a single star, has astro_scanangle_sig35 = 6.06 in DR4."""
    out = flags(identity(), _epoch(scan={"g_sig": sig, "astro_sig": sig}), cfg.flags)
    assert len([f for f in out if "follows the scan direction" in f]) == (2 if flagged else 0)


def test_g_band_period(cfg):
    scan = {"g_freq": 1.808, "g_log_fap": -3.37, "g_sig": 2.27}
    assert "Gaia DR4 G-band period 0.5531 d (FAP 4e-04)" in flags(identity(), _epoch(scan=scan),
                                                                 cfg.flags)
    for bad in ({"g_log_fap": -2.9}, {"g_freq": "x"}, {"g_log_fap": None}, {"g_freq": 0.0},
                {"g_sig": 12.0}):
        out = flags(identity(), _epoch(scan={**scan, **bad}), cfg.flags)
        assert not any(f.startswith("Gaia DR4 G-band period") for f in out), bad
    out = flags(identity(), _epoch(scan={**scan, "g_sig": None}), cfg.flags)
    assert "Gaia DR4 G-band period 0.5531 d (FAP 4e-04)" in out


def test_gaia_periods(cfg):
    results = {**_epoch(scan={"g_freq": 1.808, "g_log_fap": -3.37, "g_sig": 2.27}),
               "gaia_vari": ok("gaia_vari", {"periods": [
                   {"type": "rotation_modulation", "period_d": 1.202}]})}
    assert gaia_periods(results, cfg.flags) == [
        ("Gaia DR4 G", pytest.approx(1 / 1.808)), ("Gaia DR4 rotation_modulation", 1.202)]
    assert gaia_periods({}, cfg.flags) == []
    assert gaia_periods({"gaia_vari": ok("gaia_vari", {"periods": [{"type": "x"}, 5]})},
                        cfg.flags) == []


def test_resolved_pair_flag():
    results = {"gaia_nss": ok("gaia_nss", [{
                   "kind": "resolved_pair", "type": "ResolvedPairLinear",
                   "secondary_id": "2723701068932330368", "sep_mas": 451.6, "sep_au": 198.0,
                   "pa_deg": 77.2}]),
               "gaia_neighbors": ok("gaia_neighbors", [
                   {"source_id": "2723701068932330368", "delta_g": 3.32}])}
    assert ("Gaia DR4 resolved pair: Gaia DR4 2723701068932330368 at 0.45″ (198 au), PA 77°, "
            "ΔG 3.3 (ResolvedPairLinear)") in _flags_for(results)
    bare = {"gaia_nss": ok("gaia_nss", [{"kind": "resolved_pair", "sep_mas": 451.6}])}
    assert _flags_for(bare) == ["Gaia DR4 resolved pair at 0.45″"]


def test_other_nss_and_vari_texts():
    results = {"gaia_nss": ok("gaia_nss", [
                   {"kind": "orbit", "type": "SB1", "period_d": 10.0},
                   {"kind": "rvs_orbit", "type": None, "period_d": 12.345},
                   {"kind": "masses", "type": None, "m1": 1.0, "m2": 0.4},
                   {"kind": "exoplanet", "type": "OrbitalTargetedSearch",
                    "candidate_id": "Gaia-4b", "known_system": None},
                   {"kind": "exoplanet", "type": "DR3 planetary transit",
                    "candidate_id": "Gaia-TROI-00104", "known_system": "HD209458"},
                   {"kind": "acceleration", "type": "Acceleration7"}]),
               "gaia_vari": ok("gaia_vari", {"classes": [{"class": "ECL"}], "periods": [],
                                             "flares": 3})}
    assert _flags_for(results) == [
        "Gaia DR4 SB1 orbit, P = 10.00 d",
        "Gaia DR4 RVS orbit, P = 12.35 d",
        "Gaia DR4 exoplanet candidate Gaia-4b (OrbitalTargetedSearch)",
        "Gaia DR4 exoplanet candidate Gaia-TROI-00104 (DR3 planetary transit), "
        "known system HD209458",
        "Gaia DR4 Acceleration7 solution",
        "Gaia DR4 variability class: ECL",
        "Gaia DR4 flaring star: 3 flares",
    ]


def test_parameter_columns(cfg):
    results = {"gaia_core": ok("gaia_core", {"ap": {
                   "teff_gspphot": 5000.0, "teff_gspphot_lower": 4950.0,
                   "teff_gspphot_upper": 5050.0, "distance_gspphot": 300.0,
                   "distance_gspphot_lower": 290.0, "distance_gspphot_upper": 310.0}}),
               "gaia_core_dr3": ok("gaia_core_dr3", {
                   "ap": {"teff_gspphot": 4900.0},
                   "distance": {"r_med_photogeo": 240.0, "r_lo_photogeo": 235.0,
                                "r_hi_photogeo": 245.0}})}
    rows = {r.key: r for r in parameter_rows(results, cfg.parameters)}
    teff, dist = rows["teff"], rows["distance"]
    assert set(teff.cells) == {"gaia", "gaia_dr3"} and list(dist.cells) == ["gaia", "gaia_dr3"]
    assert (dist.cells["gaia"].value, dist.cells["gaia"].note) == (300, "GSP-Phot")
    assert (dist.cells["gaia_dr3"].value, dist.cells["gaia_dr3"].note) == (
        240, "Bailer-Jones photogeo")
    assert dist.disagree  # 300 ± 10 against 240 ± 5: DR3 and DR4 are compared too


def test_gaia_dr4_label():
    assert gaia_dr4_label(identity().model_copy(update={"gaia_dr4_id": "44"})) == "Gaia DR4 44"
    assert gaia_dr4_label(identity()) is None


def test_variable_flag_with_a_small_score(cfg):
    """Kepler-10 in DR4: VARIABLE, best class SOLARLIKE, variability score 0.00207."""
    results = {"gaia_core": ok("gaia_core", {"phot_variable_flag": "VARIABLE",
                                             "phot_variable_best_class": "SOLARLIKE",
                                             "phot_variable_score": 0.00207})}
    assert flags(identity(), results, cfg.flags) == [
        "Gaia DR4 flags the star as photometrically variable (best class SOLARLIKE, score 0.002)"]


@pytest.mark.parametrize("dr4_status", ["error", "skipped"])
def test_dr3_variable_and_nss_flags_without_a_dr4_row(cfg, dr4_status):
    """A DR3-only report (DR4 outage, or no probable DR4 match) keeps main's DR3 flags."""
    results = {"gaia_core": SourceResult(source="gaia_core", status=dr4_status, data=None),
               "gaia_core_dr3": ok("gaia_core_dr3", {"phot_variable_flag": "VARIABLE",
                                                     "non_single_star": 1})}
    out = flags(identity(), results, cfg.flags)
    assert "Gaia DR3 flags the star as photometrically variable" in out
    assert "Gaia DR3 non-single-star flag set" in out


def test_no_dr3_variable_flag_beside_a_dr4_row(cfg):
    results = {"gaia_core": ok("gaia_core", {"phot_variable_flag": "NOT_AVAILABLE"}),
               "gaia_core_dr3": ok("gaia_core_dr3", {"phot_variable_flag": "VARIABLE",
                                                     "non_single_star": 1})}
    out = flags(identity(), results, cfg.flags)
    assert not any(f.startswith("Gaia DR3 flags") or f.startswith("Gaia DR3 non-single")
                   for f in out)
