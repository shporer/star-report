"""Rich terminal summary."""

from __future__ import annotations

from pathlib import Path

from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table

from star_report.derive import (
    ctoi_entries,
    display_name,
    gaia_dr3_label,
    gaia_dr4_label,
    header_line,
    toi_entries,
    toi_source,
)
from star_report.models import Report
from star_report.render.html import STATUS_LABELS

_MARKS = {"ok": ("✓", "green"), "empty": ("·", "dim"), "error": ("✗", "red"),
          "timeout": ("✗", "red"), "skipped": ("-", "dim")}


def _cell(c, decimals: int) -> str:
    if c is None or c.value is None:
        return "-"
    text = f"{c.value:.{decimals}f}"
    if c.err is not None:
        text += f" ± {c.err:.{decimals}f}"
    return text


def _planet_count(report: Report) -> str:
    """'N confirmed' when the archive answered (empty means none); 'unknown' when it did not."""
    arch = report.results.get("exoplanet_archive")
    if arch is not None and arch.status == "empty":
        return "0 confirmed"
    if arch is None or arch.status != "ok" or not isinstance(arch.data, dict):
        return "unknown"
    planets = arch.data.get("planets")
    count = len([p for p in planets if isinstance(p, dict)]) if isinstance(planets, list) else 0
    return f"{count} confirmed"


def _planets_line(report: Report) -> str:
    if toi_source(report.results) is None:
        return ""
    tois = [str(t) for t, _ in toi_entries(report.results) if t]
    text = f"Planets: {_planet_count(report)}"
    if tois:
        text += f"; TOIs: {', '.join(tois)}"
    ctois = [str(c) for c, _ in ctoi_entries(report.results) if c]
    if ctois:
        text += f"; CTOIs: {', '.join(ctois)}"
    return text


def _data(report: Report, name: str) -> dict:
    res = report.results.get(name)
    return res.data if res is not None and res.status == "ok" and isinstance(res.data, dict) else {}


def _data_line(report: Report) -> str:
    """One line: TESS sectors observed/upcoming and the counts of ESO, KOA and HARPS spectra."""
    tp = _data(report, "tess_pointing")
    observed = [s for s in tp.get("observed") or [] if isinstance(s, int)]
    upcoming = [s for s in tp.get("upcoming") or [] if isinstance(s, dict)]
    eso = _data(report, "eso").get("total")
    koa_data = _data(report, "koa")
    koa = sum(i.get("frames") or 0 for i in koa_data.get("instruments") or []
              if isinstance(i, dict) and isinstance(i.get("frames"), int))
    unchecked = [e["instrument"] for e in koa_data.get("errors") or []
                 if isinstance(e, dict) and isinstance(e.get("instrument"), str)]
    koa_text = f"KOA {koa}" + (f" ({', '.join(unchecked)} not checked)" if unchecked else "")
    harps = _data(report, "harps_rvbank").get("n_rv")
    return (f"Data: TESS sectors {len(observed)} observed, {len(upcoming)} upcoming; "
            f"ESO {eso if isinstance(eso, int) else 0}, {koa_text}, HARPS {harps if isinstance(harps, int) else 0}")


def print_summary(report: Report, report_path: Path | None, console: Console,
                  pdf: tuple[Path | None, str | None] | None = None) -> None:
    """pdf: (path, None) for a printed PDF, (None, reason) when it was not written."""
    ident = report.identity
    lines = [f"[bold]{escape(display_name(ident.main_name))}[/bold]"]
    ids = []
    if ident.tic_id is not None:
        ids.append(f"TIC {ident.tic_id}")
    if label := gaia_dr4_label(ident):
        ids.append(label)
    if label := gaia_dr3_label(ident):
        ids.append(label)
    for key in ("HD", "HIP"):
        if key in ident.other_ids:
            ids.append(ident.other_ids[key] if ident.other_ids[key].startswith(key)
                       else f"{key} {ident.other_ids[key]}")
    lines.append(escape("  ".join(ids)))
    desc = header_line(report.results, report.parameters)
    if desc:
        lines.append(escape(desc))
    console.print(Panel("\n".join(lines), expand=True))

    if report.parameters:
        table = Table(show_header=True, header_style="bold")
        table.add_column("Parameter")
        for col in ("Gaia DR4", "Gaia DR3", "TIC", "SIMBAD"):
            table.add_column(col, justify="right")
        for row in report.parameters:
            label = f"{row.label} ({row.unit})" if row.unit else row.label
            if row.disagree:
                label = f"[yellow]⚠ {escape(label)}[/yellow]"
            else:
                label = escape(label)
            table.add_row(label, *(_cell(row.cells.get(k), row.decimals)
                                   for k in ("gaia", "gaia_dr3", "tic", "simbad")))
        console.print(table)
    else:
        console.print("No parameters available", style="dim")

    for text in [*ident.warnings, *report.flags]:
        console.print(f"⚠ {escape(text)}", style="yellow")

    planets_line = _planets_line(report)
    if planets_line:
        console.print(escape(planets_line))

    console.print(escape(_data_line(report)))

    if report.llm.status == "ok":
        console.print(f"[bold]Overview[/bold] [dim](LLM-written, {escape(report.llm.model or '?')})[/dim]")
        console.print(escape(report.llm.overview or ""))
    else:
        console.print(f"LLM sections not included: {escape(report.llm.reason or 'not available')}", style="dim")

    for name, res in report.results.items():
        mark, style = _MARKS[res.status]
        label = STATUS_LABELS[res.status]
        if res.status in ("error", "timeout", "skipped") and res.error:
            label = f"{label}: {res.error}"
        elif res.status == "ok" and res.error:  # answered, but part of it failed
            mark, style = "!", "yellow"
            label = f"{label} ({res.error})"
        origin = ""
        if res.provenance is not None and res.status in ("ok", "empty"):
            origin = "  (cache)" if res.provenance.from_cache else "  (live)"
        console.print(f"[{style}]{mark}[/{style}] {escape(name)}  {escape(label)}{origin}"
                      f"  {res.elapsed_s:.1f} s", soft_wrap=True)

    if report_path is not None:
        console.print(f"Report: {report_path}", soft_wrap=True, highlight=False)
    if pdf is not None:
        path, reason = pdf
        console.print(f"PDF: {path}" if path is not None else f"PDF not written: {reason}",
                      soft_wrap=True, highlight=False, markup=False)
