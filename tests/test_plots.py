"""Plot stage: CMD helpers, make_plots error isolation, HTML embedding."""

from __future__ import annotations

import pytest
from conftest import make_report

from star_report import plots
from star_report.cache import Cache
from star_report.config import load_config
from star_report.models import Provenance, SourceResult
from star_report.plots import cmd, lightcurve
from star_report.render.html import render_html

PNG = b"\x89PNG"
BACKGROUND = [[0.5 + 0.01 * i, 4.0 + 0.05 * i] for i in range(50)]


def _gaia(**data):
    return {"gaia_core": SourceResult(source="gaia_core", status="ok", data=data)}


def test_target_point_hd209458():
    bp_rp, abs_g = cmd.target_point(_gaia(bp_rp=0.713, phot_g_mean_mag=7.521, parallax=20.7694))
    assert bp_rp == pytest.approx(0.713)
    assert abs_g == pytest.approx(4.108, abs=0.01)


@pytest.mark.parametrize("data", [
    {"bp_rp": 0.7, "phot_g_mean_mag": 7.5, "parallax": 0},
    {"bp_rp": 0.7, "phot_g_mean_mag": 7.5, "parallax": -1.0},
    {"bp_rp": 0.7, "phot_g_mean_mag": 7.5, "parallax": None},
    {"bp_rp": None, "phot_g_mean_mag": 7.5, "parallax": 10.0},
    {"bp_rp": 0.7, "phot_g_mean_mag": "bright", "parallax": 10.0},
])
def test_target_point_none_when_unusable(data):
    assert cmd.target_point(_gaia(**data)) is None


def test_target_point_none_without_gaia():
    assert cmd.target_point({}) is None
    assert cmd.target_point({"gaia_core": SourceResult(source="gaia_core", status="error")}) is None


@pytest.mark.parametrize("target", [(0.71, 4.1), None])
def test_plot_cmd_writes_png(tmp_path, target):
    path = cmd.plot_cmd(BACKGROUND, target, "HD 209458", tmp_path / "cmd.png")
    assert path.read_bytes().startswith(PNG)


def test_background_adql_is_verbatim():
    assert cmd.BACKGROUND_ADQL.format(n=7).startswith("SELECT TOP 7 bp_rp,")
    assert "ORDER BY random_index" in cmd.BACKGROUND_ADQL


def test_query_background_drops_incomplete_rows(monkeypatch):
    calls = []

    def fake_async(session, adql):
        calls.append(adql)
        return [{"bp_rp": 0.5, "abs_g": 4.0}, {"bp_rp": None, "abs_g": 3.0},
                {"bp_rp": 1.0, "abs_g": None}, {"bp_rp": 1.5, "abs_g": 7.0}]

    monkeypatch.setattr(cmd, "_run_async", fake_async)
    assert cmd.query_background(object(), 3) == [[0.5, 4.0], [1.5, 7.0]]
    assert len(calls) == 1 and "TOP 3" in calls[0]


def test_background_file_round_trip(tmp_path):
    path = tmp_path / "bg.csv.gz"
    cmd.save_background([[0.51234, 4.0], [1.5, -1.23456]], path)
    assert cmd.load_background(path) == [[0.512, 4.0], [1.5, -1.235]]  # 1 mmag is plenty


def test_bundled_background_ships_with_the_package():
    bg = cmd.load_background()
    assert len(bg) == 50_000
    assert all(len(p) == 2 and -1 < p[0] < 6 and -5 < p[1] < 20 for p in bg)
    main_sequence = [p for p in bg if 0.5 < p[0] < 1.5]
    assert 4 < sorted(q[1] for q in main_sequence)[len(main_sequence) // 2] < 9


def test_cmd_plotter_needs_no_network_or_cache(tmp_path):
    """The background is bundled: a first run draws the CMD while sockets are blocked."""
    path, note = plots._plot_cmd(make_report(), tmp_path / "cmd.png", load_config(cwd=tmp_path),
                                 None, None)
    assert path.read_bytes().startswith(PNG) and note is None


def _tic(**data):
    return {"tic": SourceResult(source="tic", status="ok", data=data)}


_TOI700_TIC = {"GAIAmag": 12.0665, "gaiabp": 13.3503, "gaiarp": 10.9599, "plx": 32.098,
               "PARflag": "gaia2"}


def test_tic_point_from_gaia_dr2_values():
    bp_rp, abs_g = cmd.tic_point(_tic(**_TOI700_TIC))
    assert bp_rp == pytest.approx(2.3904, abs=1e-4) and abs_g == pytest.approx(9.5989, abs=1e-3)


@pytest.mark.parametrize("change", [{"PARflag": "hip"}, {"PARflag": None}, {"plx": 0.0},
                                    {"plx": -1.5}, {"gaiabp": None}, {"GAIAmag": "x"}])
def test_tic_point_none_when_unusable(change):
    assert cmd.tic_point(_tic(**{**_TOI700_TIC, **change})) is None


def test_tic_point_none_without_tic():
    assert cmd.tic_point({}) is None
    assert cmd.tic_point({"tic": SourceResult(source="tic", status="error")}) is None


def _cmd_calls(monkeypatch, report, tmp_path):
    """Run the CMD plotter; return (the plot_cmd call, the note)."""
    calls = []
    monkeypatch.setattr(cmd, "load_background", lambda: BACKGROUND)
    monkeypatch.setattr(cmd, "plot_cmd", lambda *a, **kw: calls.append((a, kw)) or a[3])
    _, note = plots._plot_cmd(report, tmp_path / "cmd.png", load_config(cwd=tmp_path), None, None)
    (call,) = calls
    return call, note


def _gaia_core(report, **update):
    results = dict(report.results)
    results["gaia_core"] = results["gaia_core"].model_copy(update=update)
    return report.model_copy(update={"results": results})


def _no_gaia(report):
    report = _gaia_core(report, status="error", data=None)
    results = dict(report.results)
    results["gaia_core_dr3"] = results["gaia_core_dr3"].model_copy(
        update={"status": "error", "data": None})
    return report.model_copy(update={"results": results})


def test_cmd_plotter_places_the_star_from_the_tic_without_gaia(tmp_path, monkeypatch):
    (args, kw), note = _cmd_calls(monkeypatch, _no_gaia(make_report("TOI-700")), tmp_path)
    assert args[1] == pytest.approx((2.3904, 9.5989), abs=1e-3) and kw.get("from_tic") is True
    assert "TIC v8.2" in note and "Gaia DR2" in note and "no Gaia DR4 or DR3 data" in note


def test_cmd_plotter_prefers_the_gaia_dr4_row(tmp_path, monkeypatch):
    report = make_report("TOI-700")
    (args, kw), note = _cmd_calls(monkeypatch, report, tmp_path)
    assert args[1] == cmd.target_point(report.results) and not kw.get("from_tic") and note is None


def test_cmd_falls_back_to_dr3(tmp_path, monkeypatch):
    base = make_report("TOI-700")
    report = _gaia_core(base, data={**base.results["gaia_core"].data, "parallax": None})
    results = dict(report.results)
    results["gaia_core_dr3"] = results["gaia_core_dr3"].model_copy(
        update={"data": {"parallax": 5.0, "phot_g_mean_mag": 10.0, "bp_rp": 0.8}})
    (args, kw), note = _cmd_calls(monkeypatch, report.model_copy(update={"results": results}),
                                  tmp_path)
    assert args[1] == pytest.approx((0.8, 3.4949), abs=1e-4) and note == cmd.DR3_NOTE
    assert note == ("The target is placed from its Gaia DR3 values, because this report has no "
                    "Gaia DR4 parallax for it. The background is Gaia DR3.")


def test_cmd_plotter_does_not_override_gaia_rows_without_parallax(tmp_path, monkeypatch):
    base = make_report("TOI-700")
    report = _gaia_core(base, data={**base.results["gaia_core"].data, "parallax": None})
    results = dict(report.results)
    results["gaia_core_dr3"] = results["gaia_core_dr3"].model_copy(update={"status": "error",
                                                                           "data": None})
    (args, kw), note = _cmd_calls(monkeypatch, report.model_copy(update={"results": results}),
                                  tmp_path)
    assert args[1] is None and not kw.get("from_tic")
    assert note == "No Gaia parallax for the target; only the background is shown."


def test_cmd_plotter_says_why_when_nothing_places_the_star(tmp_path, monkeypatch):
    report = _no_gaia(make_report("TOI-700"))
    results = dict(report.results)
    results["tic"] = results["tic"].model_copy(update={"status": "error", "data": None})
    (args, kw), note = _cmd_calls(monkeypatch, report.model_copy(update={"results": results}),
                                  tmp_path)
    assert args[1] is None and "Gaia parallax" not in note
    assert note == ("No Gaia DR4 or DR3 data for the target in this report, and no Gaia DR2 "
                    "values in the TIC to place it; only the background is shown.")
    assert kw.get("empty_title") == "Target not placed: no Gaia or TIC values"


def test_background_is_dr3_until_rebuilt():
    # the DR4 rebuild was aborted by the archive twice on 2026-12-03: the bundled file is DR3,
    # so the query, label and notes say DR3
    assert "FROM gaiadr3.gaia_source" in cmd.BACKGROUND_ADQL
    assert cmd.BACKGROUND_LABEL == "Gaia DR3 stars within 100 pc"
    assert cmd.TIC_NOTE.endswith("The background is Gaia DR3; DR2 and DR3 magnitudes can differ "
                                 "by a few hundredths of a magnitude.")
    assert len(cmd.load_background()) == 50000


def _with_rotation(report):
    results = dict(report.results)
    results["gaia_vari"] = SourceResult(source="gaia_vari", status="ok", data={
        "periods": [{"type": "rotation_modulation", "period_d": 1.202}]})
    return report.model_copy(update={"results": results})


def test_period_marks_include_gaia(tmp_path):
    from star_report.sources.exoplanet_archive import known_periods

    report = _with_rotation(make_report())
    marks = lightcurve.period_marks(report, load_config(cwd=tmp_path))
    known = known_periods(report.results)
    assert known and marks[:len(known)] == known
    assert ("Gaia DR4 rotation_modulation", 1.202) in marks


def test_plot_stage_marks_gaia_periods(tmp_path, monkeypatch):
    got = []
    monkeypatch.setattr(lightcurve, "fetch_lightcurves", lambda ident, cfg: ([_sector(1, 2.3)], None))
    monkeypatch.setattr(lightcurve, "plot_lightcurves",
                        lambda curves, marks, cfg, path: got.append(marks) or path)
    lightcurve.plot_stage(_with_rotation(make_report()), tmp_path / "lc.png",
                          load_config(cwd=tmp_path))
    assert ("Gaia DR4 rotation_modulation", 1.202) in got[0]


def test_sky_plotter_drops_the_dr4_target(tmp_path, monkeypatch):
    """Barnard's star has different DR3 and DR4 IDs; the DR4 cone's target row is not a neighbor."""
    from star_report.plots import sky

    got = {}
    monkeypatch.setattr(sky, "fetch_cutout", lambda *a: (_ for _ in ()).throw(OSError("offline")))
    monkeypatch.setattr(sky, "plot_sky",
                        lambda image, wcs, target, nb, *a: got.update(nb=nb) or a[-1])
    report = make_report("Barnards_star")
    plots._plot_sky(report, tmp_path / "sky.png", load_config(cwd=tmp_path), None, None)
    assert report.identity.gaia_dr4_id != report.identity.gaia_dr3_id
    assert all(n["source_id"] != report.identity.gaia_dr4_id for n in got["nb"])
    assert sky.CAPTION.endswith("Neighbors at Gaia DR4 epoch 2017.5.")


@pytest.mark.parametrize("kw", [{"from_tic": True}, {"empty_title": "Target not placed"}])
def test_plot_cmd_variants_write_png(tmp_path, kw):
    target = (2.39, 9.60) if kw.get("from_tic") else None
    path = cmd.plot_cmd(BACKGROUND, target, "TOI-700", tmp_path / "cmd.png", **kw)
    assert path.read_bytes().startswith(PNG)


def test_make_plots_isolates_failures(tmp_path, monkeypatch):
    def ok_cmd(report, path, cfg, cache, session):
        path.write_bytes(PNG + b"x")
        return path, None

    def bad_lightcurve(report, path, cfg, cache, session):
        raise RuntimeError("x")

    monkeypatch.setitem(plots.PLOTTERS, "cmd", ok_cmd)
    monkeypatch.setitem(plots.PLOTTERS, "lightcurve", bad_lightcurve)
    monkeypatch.setitem(plots.PLOTTERS, "sky", lambda *a: (None, None))
    cfg = load_config(cwd=tmp_path)
    paths, notes = plots.make_plots(make_report(), tmp_path / "plots", cfg, None)
    assert paths == {"cmd": "plots/cmd.png"}
    assert notes == {"lightcurve": "RuntimeError: x"}
    assert (tmp_path / "plots" / "cmd.png").exists()


def test_html_embeds_plot_and_note(tmp_path):
    (tmp_path / "plots").mkdir()
    (tmp_path / "plots" / "cmd.png").write_bytes(PNG + b"data")
    report = make_report(plots={"cmd": "plots/cmd.png"},
                         plot_notes={"lightcurve": "RuntimeError: x"})
    html = render_html(report, tmp_path)
    assert "data:image/png;base64," in html
    assert "RuntimeError: x" in html


def test_html_without_plots_has_no_images(tmp_path):
    assert "data:image/png" not in render_html(make_report(), tmp_path)


# ---- light curves ----------------------------------------------------------

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from star_report.plots.lightcurve import (  # noqa: E402
    SectorCurve,
    choose_products,
    periodogram,
    plot_lightcurves,
)


def _row(author, exptime, seq, mission=""):
    return {"author": author, "exptime": exptime, "sequence_number": seq, "mission": mission}


def test_choose_most_recent_spoc():
    rows = [_row("SPOC", 120, s, f"TESS Sector {s:02d}") for s in range(1, 38)]
    rows += [_row("TESS-SPOC", 200, s) for s in (36, 37)]
    idx, note = choose_products(rows, 10)
    assert [rows[i]["sequence_number"] for i in idx] == list(range(37, 27, -1))
    assert all(rows[i]["author"] == "SPOC" for i in idx)
    assert note == "Showing the 10 most recent of 37 sectors."


def test_no_note_when_under_limit():
    idx, note = choose_products([_row("SPOC", 120, 1), _row("SPOC", 120, 2)], 10)
    assert len(idx) == 2 and note is None


def test_qlp_fills_missing_sector():
    rows = [_row("SPOC", 120, 4), _row("QLP", 1800, 5), _row("SPOC", 120, 6)]
    idx, _ = choose_products(rows, 10)
    assert sorted(rows[i]["sequence_number"] for i in idx) == [4, 5, 6]
    assert rows[[i for i in idx if rows[i]["sequence_number"] == 5][0]]["author"] == "QLP"


def test_spoc_20s_ignored():
    rows = [_row("SPOC", 20, 5), _row("SPOC", 120, 5)]
    idx, _ = choose_products(rows, 10)
    assert idx == [1]
    assert choose_products([_row("SPOC", 20, 5)], 10) == ([], None)


def test_kepler_long_cadence_only():
    rows = []
    for q in (1, 2, 3):
        rows += [_row("Kepler", 60, q), _row("Kepler", 1800, q), _row("KBONUS-BKG", 1800, q)]
    idx, _ = choose_products(rows, 10)
    assert len(idx) == 3 and all(rows[i]["exptime"] == 1800 and rows[i]["author"] == "Kepler"
                                 for i in idx)


def test_periodogram_finds_period():
    t = np.arange(0, 27, 2 / 1440)
    curve = SectorCurve("s", t, 1 + 0.01 * np.sin(2 * np.pi * t / 3.0))
    period, power = periodogram([curve], 0.1, 30)
    assert period[np.argmax(power)] == pytest.approx(3.0, rel=0.01)


def test_plot_lightcurves_png(tmp_path):
    rng = np.random.default_rng(1)
    curves = []
    for k in range(3):
        t = np.arange(27 * k, 27 * (k + 1), 10 / 1440)
        curves.append(SectorCurve(f"Sector {k + 1} (SPOC)", t,
                                  1 + 0.001 * rng.standard_normal(t.size)))
    cfg = load_config(cwd=tmp_path)
    out = plot_lightcurves(curves, [("b", 3.0), ("far", 500.0)], cfg, tmp_path / "lc.png")
    assert out.read_bytes().startswith(PNG)


def test_lightcurve_timeout_note(tmp_path, monkeypatch):
    import time

    from star_report.plots import lightcurve

    monkeypatch.setattr(lightcurve, "fetch_lightcurves", lambda i, c: time.sleep(2))
    cfg = load_config(cwd=tmp_path)
    cfg.plots.lightcurve_timeout_s = 1.0
    start = time.monotonic()
    path, note = lightcurve.plot_stage(make_report(), tmp_path / "lc.png", cfg)
    assert time.monotonic() - start < 1.8
    assert path is None and note == "Light-curve download timed out after 1 s."


def test_lightcurve_fetch_error_propagates(tmp_path, monkeypatch):
    from star_report.plots import lightcurve

    def boom(i, c):
        raise RuntimeError("mast down")

    monkeypatch.setattr(lightcurve, "fetch_lightcurves", boom)
    with pytest.raises(RuntimeError, match="mast down"):
        lightcurve.plot_stage(make_report(), tmp_path / "lc.png", load_config(cwd=tmp_path))


def test_choose_skips_rows_without_sequence_or_exptime():
    rows = [_row("SPOC", 120, None), _row("SPOC", None, 3), _row("SPOC", 120, 4)]
    idx, _ = choose_products(rows, 10)
    assert idx == [2]


def test_search_rows_tolerates_masked_values():
    from astropy.table import Table

    from star_report.plots.lightcurve import _search_rows

    class FakeSearch:
        table = Table({"author": ["SPOC", "SPOC"], "exptime": [120.0, 120.0],
                       "sequence_number": [5, 6], "mission": ["a", "b"]}, masked=True)

    FakeSearch.table["sequence_number"].mask = [True, False]
    FakeSearch.table["exptime"][1] = np.nan
    rows = _search_rows(FakeSearch)
    assert rows[0]["sequence_number"] is None and rows[1]["exptime"] is None
    assert choose_products(rows, 10) == ([], None)


def _fake_lightkurve(monkeypatch, rows):
    """lightkurve.search_lightcurve returning `rows`; returns the (mission, mask) of each download."""
    import lightkurve as lk
    from astropy.table import Table

    downloads = []

    class Product:
        def __init__(self, mission):
            self.mission = mission

        def download(self, quality_bitmask="default"):
            downloads.append((self.mission, quality_bitmask))
            return lk.LightCurve(time=np.arange(5.0), flux=np.ones(5), meta={"SECTOR": 81})

    class FakeSearch:
        table = Table({k: [r[k] for r in rows] for k in ("author", "exptime", "sequence_number",
                                                          "mission")})

        def __len__(self):
            return len(rows)

        def __getitem__(self, i):
            return Product(rows[i]["mission"])

    monkeypatch.setattr(lk, "search_lightcurve", lambda *a, **k: FakeSearch())
    return downloads


def test_tess_downloads_drop_qlp_flagged_cadences(tmp_path, monkeypatch):
    """QLP sets bit 30 on cadences it excludes; lightkurve's default mask keeps them (spikes in
    TIC 133788692 Sector 81 reached 2470 times the median flux)."""
    from lightkurve.utils import TessQualityFlags

    downloads = _fake_lightkurve(monkeypatch, [
        {"author": "QLP", "exptime": 200.0, "sequence_number": 81, "mission": "TESS Sector 81"}])
    curves, _ = lightcurve.fetch_lightcurves(make_report().identity, load_config(cwd=tmp_path))
    assert len(curves) == 1
    assert downloads == [("TESS Sector 81", TessQualityFlags.DEFAULT_BITMASK | 1 << 30)]


def test_kepler_downloads_keep_lightkurves_default_mask(tmp_path, monkeypatch):
    downloads = _fake_lightkurve(monkeypatch, [
        {"author": "Kepler", "exptime": 1800.0, "sequence_number": 3, "mission": "Kepler Quarter 03"}])
    ident = make_report("Kepler-10").identity.model_copy(update={"tic_id": None})
    lightcurve.fetch_lightcurves(ident, load_config(cwd=tmp_path))
    assert downloads == [("Kepler Quarter 03", "default")]


def test_merge_marks_and_plot_draws_one_line(tmp_path, monkeypatch):
    from star_report.plots.lightcurve import merge_marks

    marks = [("b", 9.98), ("TOI 1.01", 10.03), ("c", 16.1)]
    assert merge_marks(marks, 0.1, 30, 0.01) == [("b / TOI 1.01", 9.98), ("c", 16.1)]
    assert merge_marks([("far", 500.0)], 0.1, 30, 0.01) == []
    cfg = load_config(cwd=tmp_path)
    t = np.arange(0, 27, 10 / 1440)
    curve = SectorCurve("Sector 1 (SPOC)", t, np.ones_like(t))
    drawn = []
    real = plt.Axes.axvline
    monkeypatch.setattr(plt.Axes, "axvline",
                        lambda self, x=0, *a, **k: (drawn.append(k.get("label")),
                                                    real(self, x, *a, **k))[1])
    plot_lightcurves([curve], marks, cfg, tmp_path / "lc.png")
    assert drawn == ["b / TOI 1.01 (9.98 d)", "c (16.1 d)"]


# ---- sky ----

def _tan_wcs(ra=10.0, dec=20.0, n=300):
    from astropy.wcs import WCS

    w = WCS(naxis=2)
    w.wcs.ctype = ["RA---TAN", "DEC--TAN"]
    w.wcs.crval = [ra, dec]
    w.wcs.crpix = [n / 2, n / 2]
    w.wcs.cdelt = [-1 / 3600, 1 / 3600]
    return w


def test_select_neighbors_filters_delta_g_and_drops_target():
    from star_report.plots.sky import select_neighbors

    rows = [{"source_id": "1", "delta_g": 0.0}, {"source_id": "2", "delta_g": 2.5},
            {"source_id": "3", "delta_g": 6.0}, {"source_id": "4", "delta_g": 6.1},
            {"source_id": "5", "delta_g": -1.0}, "junk", {"source_id": "6"}]
    assert [r["source_id"] for r in select_neighbors(rows, 6)] == ["2", "3", "5"]


def test_plot_sky_with_image(tmp_path):
    import numpy as np

    from star_report.plots.sky import plot_sky

    cfg = load_config(cwd=tmp_path)
    img = np.random.default_rng(1).normal(100, 5, (300, 300))
    nb = [{"ra": 10.0 + 20 / 3600, "dec": 20.0 + 10 / 3600, "delta_g": 3.2}]
    out = plot_sky(img, _tan_wcs(), (10.0, 20.0), nb, cfg, "DSS2 red (STScI)", tmp_path / "s.png")
    assert out.read_bytes().startswith(PNG)


def test_plot_sky_without_image(tmp_path):
    from star_report.plots.sky import plot_sky

    cfg = load_config(cwd=tmp_path)
    nb = [{"ra": 10.0 + 20 / 3600, "dec": 20.0 + 10 / 3600, "delta_g": 3.2}]
    out = plot_sky(None, None, (10.0, 20.0), nb, cfg, "", tmp_path / "s.png")
    assert out.read_bytes().startswith(PNG)


def _fits_bytes():
    import io

    import numpy as np
    from astropy.io import fits

    buf = io.BytesIO()
    fits.PrimaryHDU(np.ones((20, 20)), header=_tan_wcs(n=20).to_header()).writeto(buf)
    return buf.getvalue()


class _Resp:
    def __init__(self, content):
        self.content = content

    def raise_for_status(self):
        pass


class _Session:
    def __init__(self, content):
        self.content, self.calls = content, []

    def get(self, url, **kw):
        self.calls.append((url, kw))
        return _Resp(self.content)


def test_fetch_cutout_falls_back_to_stsci(tmp_path, monkeypatch):
    from star_report.plots import sky

    monkeypatch.setattr(sky, "is_reachable", lambda host: False)
    cfg = load_config(cwd=tmp_path)
    session = _Session(_fits_bytes())
    image, wcs, label = sky.fetch_cutout("10.0", 20.0, cfg, session)
    assert "STScI" in label and image.shape == (20, 20) and wcs.has_celestial
    url, kw = session.calls[0]
    assert url == "https://archive.stsci.edu/cgi-bin/dss_search"
    assert kw["params"]["v"] == cfg.plots.sky_fallback_survey and kw["params"]["r"] == 10.0
    assert kw["timeout"] == cfg.sources.timeout_s


def test_fetch_cutout_rejects_non_fits(tmp_path, monkeypatch):
    from star_report.plots import sky

    monkeypatch.setattr(sky, "is_reachable", lambda host: False)
    cfg = load_config(cwd=tmp_path)
    with pytest.raises(ValueError, match="not return a FITS"):
        sky.fetch_cutout(10.0, 20.0, cfg, _Session(b"<html>error</html>"))


def test_sky_plotter_draws_no_image_chart_when_cutout_fails(tmp_path, monkeypatch):
    from star_report.plots import sky

    def boom(*a, **k):
        raise ValueError("STScI down")

    monkeypatch.setattr(sky, "fetch_cutout", boom)
    cfg = load_config(cwd=tmp_path)
    path, note = plots._plot_sky(make_report(), tmp_path / "sky.png", cfg, None, None)
    assert path.read_bytes().startswith(PNG)
    assert "STScI down" in note


def test_sky_plotter_marks_a_j2000_target_at_gaia_epoch(tmp_path, monkeypatch):
    """Neighbors are drawn at 2017.5, so the target is too, whatever epoch the identity has."""
    from star_report.plots import sky
    from star_report.coords import at_gaia_epoch, propagate, separation_arcsec
    from test_source_gaia import barnard_at_j2000

    ident, gaia_pos = barnard_at_j2000()
    targets = []
    monkeypatch.setattr(sky, "fetch_cutout", lambda *a: (_ for _ in ()).throw(ValueError("x")))
    monkeypatch.setattr(sky, "plot_sky", lambda image, wcs, target, *rest: targets.append(target))
    report = make_report("Barnards_star")
    cfg = load_config(cwd=tmp_path)
    plots._plot_sky(report.model_copy(update={"identity": ident}), tmp_path / "a.png", cfg, None, None)
    plots._plot_sky(report, tmp_path / "b.png", cfg, None, None)
    assert separation_arcsec(*targets[0], *propagate(gaia_pos, 2017.5)) < 1.0  # was 166″ off
    assert targets[1] == at_gaia_epoch(gaia_pos)


def test_select_neighbors_by_target_id():
    from star_report.plots.sky import select_neighbors

    rows = [{"source_id": "T", "delta_g": None}, {"source_id": "N", "delta_g": 0.0},
            {"source_id": "M", "delta_g": 2.0}]
    assert [r["source_id"] for r in select_neighbors(rows, 6, target_id="T")] == ["N", "M"]
    assert [r["source_id"] for r in select_neighbors(rows, 6)] == ["M"]


def test_sky_plotter_notes_missing_magnitudes(tmp_path, monkeypatch):
    from star_report.plots import sky

    monkeypatch.setattr(sky, "fetch_cutout", lambda *a: (_ for _ in ()).throw(ValueError("x")))
    rows = [{"source_id": "T", "ra": 1.0, "dec": 2.0, "delta_g": None},
            {"source_id": "N", "ra": 1.0, "dec": 2.0, "delta_g": None}]
    report = make_report()
    report.results["gaia_neighbors"] = SourceResult(source="gaia_neighbors", status="ok", data=rows)
    _, note = plots._plot_sky(report, tmp_path / "s.png", load_config(cwd=tmp_path), None, None)
    assert "Gaia neighbors have no G magnitudes; none shown." in note


def _fake_hips(monkeypatch, behavior):
    from astroquery.hips2fits import hips2fitsClass

    calls = []

    def query(self, **kw):
        calls.append((self.timeout, kw))
        return behavior()

    monkeypatch.setattr(hips2fitsClass, "query", query)
    return calls


def test_fetch_cutout_uses_hips2fits_when_reachable(tmp_path, monkeypatch):
    import io

    from astropy.io import fits

    from star_report.plots import sky

    monkeypatch.setattr(sky, "is_reachable", lambda host: True)
    calls = _fake_hips(monkeypatch, lambda: fits.open(io.BytesIO(_fits_bytes())))
    cfg = load_config(cwd=tmp_path)
    image, wcs, label = sky.fetch_cutout(10.0, 20.0, cfg, _Session(b""))
    assert label == "DSS2 red (CDS hips2fits)" and image.shape == (20, 20)
    timeout, kw = calls[0]
    assert timeout == cfg.sources.timeout_s
    assert kw["hips"] == cfg.plots.sky_survey and kw["projection"] == "TAN"
    assert kw["width"] == kw["height"] == 300
    assert kw["fov"].to("arcmin").value == cfg.plots.cutout_arcmin


def test_fetch_cutout_hips2fits_failure_falls_back(tmp_path, monkeypatch):
    from star_report.plots import sky

    monkeypatch.setattr(sky, "is_reachable", lambda host: True)

    def boom():
        raise ConnectionError("hips down")

    _fake_hips(monkeypatch, boom)
    session = _Session(_fits_bytes())
    _, _, label = sky.fetch_cutout(10.0, 20.0, load_config(cwd=tmp_path), session)
    assert "STScI" in label and len(session.calls) == 1


def test_fetch_cutout_both_fail_propagates_and_plotter_draws_fallback(tmp_path, monkeypatch):
    from star_report.plots import sky

    monkeypatch.setattr(sky, "is_reachable", lambda host: True)

    def boom():
        raise ConnectionError("hips down")

    _fake_hips(monkeypatch, boom)
    cfg = load_config(cwd=tmp_path)
    with pytest.raises(ValueError, match="not return a FITS"):
        sky.fetch_cutout(10.0, 20.0, cfg, _Session(b"<html>"))
    path, note = plots._plot_sky(make_report(), tmp_path / "s.png", cfg, None, _Session(b"<html>"))
    assert path.read_bytes().startswith(PNG) and "Sky image unavailable" in note


# ---- phase-folded light curve ----

def _sector(seed, period=None, amp=0.01, start=0.0, label="Sector 1 (SPOC)"):
    """A 27-day sector at 10-minute cadence with a 1-day gap; a sinusoid if period is given."""
    rng = np.random.default_rng(seed)
    t = np.arange(start, start + 27.0, 10 / 1440)
    t = t[(t < start + 13.0) | (t > start + 14.0)]
    flux = 1 + rng.normal(0, 0.002, t.size)
    if period:
        flux += amp * np.sin(2 * np.pi * t / period)
    return SectorCurve(label, t, flux)


def test_fold_detected_when_every_sector_shows_the_period(tmp_path):
    from star_report.plots.lightcurve import detect_fold

    curves = [_sector(1, 2.3), _sector(2, 2.3, start=60.0)]
    found = detect_fold(curves, load_config(cwd=tmp_path))
    assert found.ok and found.period == pytest.approx(2.3, rel=0.01)
    assert found.fap < 1e-3 and (found.agree, found.segments) == (2, 2)


def test_no_fold_for_noise(tmp_path):
    from star_report.plots.lightcurve import detect_fold

    found = detect_fold([_sector(3), _sector(4, start=60.0)], load_config(cwd=tmp_path))
    assert not found.ok


def test_no_fold_when_only_one_sector_shows_the_period(tmp_path):
    from star_report.plots.lightcurve import detect_fold

    found = detect_fold([_sector(5, 2.3), _sector(6, start=60.0)], load_config(cwd=tmp_path))
    assert found.fap < 1e-3  # the combined data alone would pass
    assert not found.ok and (found.agree, found.segments) == (1, 2)


def test_a_single_sector_is_split_into_its_two_orbits(tmp_path):
    from star_report.plots.lightcurve import detect_fold

    found = detect_fold([_sector(7, 2.3)], load_config(cwd=tmp_path))
    assert found.ok and (found.agree, found.segments) == (2, 2)


def test_fold_note_names_a_known_period_twice_the_fold(tmp_path):
    from star_report.plots.lightcurve import FoldResult, fold_note

    found = FoldResult(ok=True, period=0.8629, fap=1e-30, agree=6, segments=6)
    note = fold_note(found, [("TOI 1091.01", 1.725841)], load_config(cwd=tmp_path))
    assert "TOI 1091.01 (1.7258 d) is twice the folded period" in note
    assert "2P = 1.7258 d" in note and "odd and even" in note
    assert "half the true period" in note


def test_qlp_light_curves_use_the_detrended_flux(tmp_path, monkeypatch):
    import lightkurve as lk
    from astropy.table import Table

    class Product:
        def download(self, quality_bitmask="default"):
            lc = lk.LightCurve(time=np.arange(5.0), flux=np.array([7.0, 7, 7, 7, 14]))
            lc["kspsap_flux"] = np.full(5, 3.0)
            lc.meta.update(SECTOR=54, AUTHOR="QLP")
            return lc

    class FakeSearch:
        table = Table({"author": ["QLP"], "exptime": [600.0], "sequence_number": [54],
                       "mission": ["TESS Sector 54"]})

        def __len__(self):
            return 1

        def __getitem__(self, i):
            return Product()

    monkeypatch.setattr(lk, "search_lightcurve", lambda *a, **k: FakeSearch())
    curves, _ = lightcurve.fetch_lightcurves(make_report().identity, load_config(cwd=tmp_path))
    assert np.allclose(curves[0].flux, 1.0)  # flat kspsap_flux, not sap_flux (one point at 2x)
    assert curves[0].label == "Sector 54 (QLP, kspsap_flux)"


def test_make_plots_puts_the_fold_after_the_light_curve(tmp_path, monkeypatch):
    def lc_stage(report, path, cfg, cache, session):
        path.write_bytes(PNG)
        fold = path.with_name("fold.png")
        fold.write_bytes(PNG)
        return path, None, {"fold": (fold, "folded note")}

    monkeypatch.setitem(plots.PLOTTERS, "cmd", lambda r, p, *a: (p.write_bytes(PNG) and None) or (p, None))
    monkeypatch.setitem(plots.PLOTTERS, "lightcurve", lc_stage)
    monkeypatch.setitem(plots.PLOTTERS, "sky", lambda *a: (None, None))
    paths, notes = plots.make_plots(make_report(), tmp_path / "plots", load_config(cwd=tmp_path), None)
    assert list(paths) == ["cmd", "lightcurve", "fold"] and notes == {"fold": "folded note"}


def test_plot_fold_draws_p_and_2p(tmp_path, monkeypatch):
    from star_report.plots.lightcurve import FoldResult, plot_fold

    titles, styles = [], []
    real = plt.Figure.savefig
    monkeypatch.setattr(plt.Figure, "savefig", lambda self, *a, **k: (
        titles.extend(ax.get_title() for ax in self.axes),
        styles.extend((ln.get_marker(), ln.get_linestyle(), ln.get_color())
                      for ax in self.axes for ln in ax.get_lines()),
        real(self, *a, **k))[2])
    found = FoldResult(ok=True, period=2.3, fap=1e-20, agree=2, segments=2)
    path = plot_fold([_sector(1, 2.3)], found, tmp_path / "fold.png")
    assert path.read_bytes().startswith(PNG)
    assert [t.split(" = ")[0] for t in titles] == ["Folded on P", "Folded on 2P"]
    assert titles[1].startswith("Folded on 2P = 4.6 d")
    assert not any(ls == "-" for _, ls, _ in styles)  # no line: binned points instead
    assert ("o", "None", "black") in styles and (".", "None", "0.8") in styles


# ---- y-axis ranges: isolated outliers ----

def _capture_ranges(monkeypatch):
    """Record each saved figure's y-limits and axis texts, per axes."""
    seen = []
    real = plt.Figure.savefig
    monkeypatch.setattr(plt.Figure, "savefig", lambda self, *a, **k: (
        seen.extend((ax.get_ylim(), [t.get_text() for t in ax.texts]) for ax in self.axes),
        real(self, *a, **k))[1])
    return seen


def test_isolated_outliers_flags_single_points_and_keeps_runs():
    from star_report.plots.lightcurve import isolated_outliers

    f = 1 + np.random.default_rng(0).normal(0, 0.002, 300)
    f[50] = 0.25        # one low point
    f[120] = 1.5        # one high point
    f[80:82] = 0.95     # a two-point dip: a short transit at long cadence
    f[200:206] = 0.97   # a longer transit
    f[0] = 0.2          # an end point has one neighbor and is never flagged
    assert np.flatnonzero(isolated_outliers(f, 5.0)).tolist() == [50, 120]


def test_isolated_outliers_tolerate_short_and_nan_input():
    from star_report.plots.lightcurve import isolated_outliers

    assert isolated_outliers(np.array([1.0, 0.2]), 5.0).tolist() == [False, False]
    f = np.array([1.0, 1.001, np.nan, 0.999, 1.0, 0.3, 1.0, 1.002])
    assert np.flatnonzero(isolated_outliers(f, 5.0)).tolist() == [5]


def test_light_curve_y_range_leaves_out_isolated_outliers_but_keeps_a_transit(tmp_path, monkeypatch):
    cfg = load_config(cwd=tmp_path)
    curve = _sector(1)
    f = curve.flux.copy()
    f[500], f[1500] = 0.25, 0.42       # two stray points, as in TIC 385180287 Sector 40
    f[1000:1003] = 0.95                 # a three-point transit
    seen = _capture_ranges(monkeypatch)
    plot_lightcurves([SectorCurve("Sector 40 (QLP)", curve.time, f)], [], cfg, tmp_path / "lc.png")
    (lo, hi), texts = seen[0]
    assert 0.9 < lo < 0.95 and 1.005 < hi < 1.02
    assert "2 points outside the plotted range" in texts


def test_light_curve_y_range_unchanged_without_outliers(tmp_path, monkeypatch):
    cfg = load_config(cwd=tmp_path)
    seen = _capture_ranges(monkeypatch)
    plot_lightcurves([_sector(1)], [], cfg, tmp_path / "lc.png")
    (lo, hi), texts = seen[0]
    assert 0.98 < lo < 1.0 < hi < 1.02
    assert not any("outside" in t for t in texts)


def test_fold_y_range_leaves_out_isolated_outliers(tmp_path, monkeypatch):
    from star_report.plots.lightcurve import FoldResult, plot_fold

    curve = _sector(1, 2.3)
    f = curve.flux.copy()
    f[700], f[2100] = 0.25, 0.42
    seen = _capture_ranges(monkeypatch)
    found = FoldResult(ok=True, period=2.3, fap=1e-20, agree=2, segments=2)
    plot_fold([SectorCurve(curve.label, curve.time, f)], found, tmp_path / "fold.png",
              outlier_sigma=load_config(cwd=tmp_path).plots.isolated_outlier_sigma)
    assert len(seen) == 2
    for (lo, hi), texts in seen:
        assert 0.97 < lo < 0.99 and 1.01 < hi < 1.03
        assert "2 points outside the plotted range" in texts


def test_plot_stage_passes_the_outlier_threshold_to_the_fold(tmp_path, monkeypatch):
    from star_report.plots import lightcurve

    got = {}
    monkeypatch.setattr(lightcurve, "fetch_lightcurves", lambda ident, cfg: ([_sector(1, 2.3)], None))
    monkeypatch.setattr(lightcurve, "plot_fold",
                        lambda curves, found, path, **kw: (got.update(kw), path.write_bytes(PNG), path)[2])
    cfg = load_config(cwd=tmp_path)
    lightcurve.plot_stage(make_report(), tmp_path / "lightcurve.png", cfg)
    assert got == {"outlier_sigma": cfg.plots.isolated_outlier_sigma}
