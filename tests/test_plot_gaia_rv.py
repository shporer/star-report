"""The Gaia DR4 epoch-RV plot."""

from __future__ import annotations

from conftest import make_report

from star_report import plots
from star_report.config import load_config
from star_report.models import SourceResult
from star_report.plots import gaia_rv

PNG = b"\x89PNG"


def _epoch(t, rv, err=2.0, valid=True):
    return {"t": t, "rv": rv, "err": err, "valid": valid}


DATA = {"epochs": [_epoch(1776.0, 30.0), _epoch(1900.0, 32.0), _epoch(2000.0, 28.0),
                   _epoch(2100.0, 31.0, valid=False), _epoch(2200.0, -940.0, valid=False)],
        "n": 5, "n_valid": 3}


def test_plot_writes_png_and_counts_invalid_epochs(tmp_path):
    path, note = gaia_rv.plot_epoch_rv(DATA, "TIC 1", tmp_path / "gaia_rv.png", pad=0.3)
    assert path.read_bytes()[:4] == PNG
    assert note.startswith("3 valid Gaia DR4 epoch RVs over 0.6 yr")
    assert "scatter 2.0 km/s, median error 2.0 km/s" in note
    assert "2 epochs Gaia marks invalid are grey, 1 of them outside the plotted range" in note


def test_plot_note_without_invalid_epochs(tmp_path):
    data = {"epochs": DATA["epochs"][:3], "n": 3, "n_valid": 3}
    _, note = gaia_rv.plot_epoch_rv(data, "TIC 1", tmp_path / "gaia_rv.png", pad=0.3)
    assert "invalid" not in note


def test_no_plot_without_valid_epochs(tmp_path):
    data = {"epochs": [_epoch(1.0, 5.0, valid=False), _epoch(2.0, 900.0, valid=False)],
            "n": 2, "n_valid": 0}
    path, note = gaia_rv.plot_epoch_rv(data, "TIC 1", tmp_path / "gaia_rv.png", pad=0.3)
    assert path is None and not (tmp_path / "gaia_rv.png").exists()
    assert note == "Gaia DR4 has 2 epoch RVs, none of them marked valid; not plotted."


def test_single_valid_epoch_without_error_still_plots(tmp_path):
    data = {"epochs": [_epoch(1.0, 5.0, err=None)], "n": 1, "n_valid": 1}
    path, note = gaia_rv.plot_epoch_rv(data, "TIC 1", tmp_path / "gaia_rv.png", pad=0.3)
    assert path.read_bytes()[:4] == PNG and note.startswith("1 valid Gaia DR4 epoch RV ")


def _report(result):
    report = make_report()
    if result is not None:
        report.results["gaia_epoch_rv"] = result
    return report


def test_plotter_draws_from_the_source_result(tmp_path):
    report = _report(SourceResult(source="gaia_epoch_rv", status="ok", data=DATA))
    path, note = plots._plot_gaia_rv(report, tmp_path / "gaia_rv.png", load_config(), None, None)
    assert path is not None and "3 valid" in note


def test_plotter_is_silent_without_data(tmp_path):
    for result in (None, SourceResult(source="gaia_epoch_rv", status="empty"),
                   SourceResult(source="gaia_epoch_rv", status="error", error="HTTP 500"),
                   SourceResult(source="gaia_epoch_rv", status="ok", data="junk")):
        assert plots._plot_gaia_rv(_report(result), tmp_path / "gaia_rv.png", load_config(),
                                   None, None) == (None, None)


def test_gaia_rv_plot_comes_after_the_sky_chart():
    assert list(plots.PLOTTERS) == ["cmd", "lightcurve", "sky", "gaia_rv"]
