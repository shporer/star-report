"""Quick-look plots. Each plotter failing becomes a note; the others still run."""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

from star_report.cache import Cache  # noqa: E402
from star_report.config import Config  # noqa: E402
from star_report.coords import at_gaia_epoch  # noqa: E402
from star_report.models import Report  # noqa: E402
from star_report.plots import cmd, gaia_rv, lightcurve, sky  # noqa: E402
from star_report.sources.base import make_session  # noqa: E402

log = logging.getLogger("star_report.plots")

# A plotter writes its PNG to `path` and returns (path or None, note or None), optionally with a
# third item: further plots it drew, {name: (path or None, note or None)}, listed after its own.
Plotter = Callable[[Report, Path, Config, Cache, object], tuple[Path | None, str | None]]


def _plot_cmd(report, path, cfg, cache, session):
    background = cmd.load_background()  # bundled with the package: no network
    results, label = report.results, report.identity.main_name
    target = cmd.target_point(results)  # Gaia DR4
    if target is not None:
        return cmd.plot_cmd(background, target, label, path), None
    target = cmd.target_point(results, "gaia_core_dr3")
    if target is not None:
        return cmd.plot_cmd(background, target, label, path), cmd.DR3_NOTE
    if cmd.has_gaia_row(results) or cmd.has_gaia_row(results, "gaia_core_dr3"):
        return cmd.plot_cmd(background, None, label, path), cmd.NO_PARALLAX_NOTE  # Gaia decides
    target = cmd.tic_point(results)  # no Gaia data (an outage, or the star is not in Gaia)
    if target is not None:
        return cmd.plot_cmd(background, target, label, path, from_tic=True), cmd.TIC_NOTE
    return (cmd.plot_cmd(background, None, label, path, empty_title=cmd.NO_DATA_TITLE),
            cmd.NO_DATA_NOTE)


def _plot_lightcurve(report, path, cfg, cache, session):
    return lightcurve.plot_stage(report, path, cfg)


def _plot_sky(report, path, cfg, cache, session):
    ra, dec = at_gaia_epoch(report.identity.position)  # the epoch the neighbors are drawn at
    target = (float(ra), float(dec))
    res = report.results.get("gaia_neighbors")
    note = None
    neighbors: list[dict] = []
    if res is not None and res.status == "ok" and isinstance(res.data, list):
        neighbors = sky.select_neighbors(res.data, cfg.plots.neighbor_max_delta_g,
                                         target_id=report.identity.gaia_dr4_id)
        if res.data and not any(isinstance(n, dict) and isinstance(n.get("delta_g"), int | float)
                                for n in res.data):
            note = "Gaia neighbors have no G magnitudes; none shown."
    else:
        note = "Gaia neighbors unavailable; only the target is marked."
    try:
        image, wcs, label = sky.fetch_cutout(target[0], target[1], cfg, session)
    except Exception as e:  # noqa: BLE001 - fall back to the no-image chart
        log.warning("sky cutout failed: %s: %s", type(e).__name__, e)
        image, wcs, label = None, None, ""
        msg = f"Sky image unavailable ({type(e).__name__}: {e})."
        note = f"{note} {msg}" if note else msg
    return sky.plot_sky(image, wcs, target, neighbors, cfg, label, path), note


def _plot_gaia_rv(report, path, cfg, cache, session):
    """Gaia DR4 epoch RVs; nothing (no plot, no note) when the star has none or the source failed,
    which the source list already reports."""
    res = report.results.get("gaia_epoch_rv")
    if res is None or res.status != "ok" or not isinstance(res.data, dict):
        return None, None
    return gaia_rv.plot_epoch_rv(res.data, report.identity.main_name, path,
                                 cfg.plots.gaia_rv_range_pad)


# Report order.
PLOTTERS: dict[str, Plotter] = {"cmd": _plot_cmd, "lightcurve": _plot_lightcurve,
                                "sky": _plot_sky, "gaia_rv": _plot_gaia_rv}


def make_plots(report: Report, plots_dir: Path, cfg: Config,
               cache: Cache) -> tuple[dict[str, str], dict[str, str]]:
    plots_dir = Path(plots_dir)
    plots_dir.mkdir(parents=True, exist_ok=True)
    session = make_session(cfg.sources.timeout_s)
    paths: dict[str, str] = {}
    notes: dict[str, str] = {}
    for name, plotter in PLOTTERS.items():
        try:
            result = plotter(report, plots_dir / f"{name}.png", cfg, cache, session)
        except Exception as e:  # noqa: BLE001 - one plot must never sink the report
            log.warning("plot %s failed: %s: %s", name, type(e).__name__, e)
            notes[name] = f"{type(e).__name__}: {e}"
            continue
        path, note = result[0], result[1]
        extras = result[2] if len(result) > 2 else {}
        if path is not None:
            paths[name] = f"{plots_dir.name}/{name}.png"
        if note:
            notes[name] = note
        for extra, (extra_path, extra_note) in extras.items():
            if extra_path is not None:
                paths[extra] = f"{plots_dir.name}/{Path(extra_path).name}"
            if extra_note:
                notes[extra] = extra_note
    return paths, notes
