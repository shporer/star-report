"""Names, slugs, the parameter comparison table, disagreement and flags."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from typing import Any

from star_report.config import FlagsConfig, ParametersConfig
from star_report.models import ParamCell, ParamRow, SourceResult, StarIdentity

_PREFIXES = ("NAME ", "V* ", "EM* ", "** ", "* ")


def display_name(main_id: str) -> str:
    name = main_id
    for prefix in _PREFIXES:
        if name.startswith(prefix):
            name = name[len(prefix):]
            break
    return " ".join(name.split())


def gaia_dr3_label(identity: StarIdentity) -> str | None:
    """'Gaia DR3 <id>', marked when the ID is SIMBAD's and the Gaia archive did not confirm it."""
    if not identity.gaia_dr3_id:
        return None
    label = f"Gaia DR3 {identity.gaia_dr3_id}"
    return f"{label} (from SIMBAD, unconfirmed)" if identity.gaia_dr3_unconfirmed else label


def gaia_dr4_label(identity: StarIdentity) -> str | None:
    return f"Gaia DR4 {identity.gaia_dr4_id}" if identity.gaia_dr4_id else None


def slugify(name: str) -> str:
    slug = re.sub(r"\s+", "_", name)
    slug = re.sub(r"[^A-Za-z0-9+._-]", "", slug)
    slug = re.sub(r"_+", "_", slug).strip("._-")
    return slug or "star"


# (key, label, unit, decimals, gaia spec, tic (value, err), simbad key)
# gaia spec: list of (kind, column, note) tried in order; kind "ap" uses
# <column>_lower/_upper, "dist" uses r_lo_/r_hi_, "plain" has no error. The spec is Gaia DR3's;
# Gaia DR4 uses the same one except where _DR4_SPEC differs (it has no Bailer-Jones distances).
_ROWS: list[tuple[str, str, str, int, list[tuple[str, str, str | None]],
                  tuple[str, str | None] | None, str | None]] = [
    ("teff", "Teff", "K", 0,
     [("ap", "teff_gspspec", "GSP-Spec"), ("ap", "teff_gspphot", "GSP-Phot")],
     ("Teff", "e_Teff"), None),
    ("logg", "log g", "dex", 2,
     [("ap", "logg_gspspec", "GSP-Spec"), ("ap", "logg_gspphot", "GSP-Phot")],
     ("logg", "e_logg"), None),
    ("mh", "[M/H]", "dex", 2,
     [("ap", "mh_gspspec", "GSP-Spec"), ("ap", "mh_gspphot", "GSP-Phot")],
     ("MH", "e_MH"), None),
    ("radius", "Radius", "R☉", 3, [("ap", "radius_flame", "FLAME")], ("rad", "e_rad"), None),
    ("mass", "Mass", "M☉", 3, [("ap", "mass_flame", None)], ("mass", "e_mass"), None),
    ("lum", "Luminosity", "L☉", 3, [("ap", "lum_flame", None)], ("lum", "e_lum"), None),
    ("distance", "Distance", "pc", 1,
     [("dist", "photogeo", "Bailer-Jones photogeo"), ("dist", "geo", None)],
     ("d", "e_d"), None),
    ("age", "Age", "Gyr", 2, [("ap", "age_flame", None)], None, None),
    ("V", "V", "mag", 3, [], ("Vmag", "e_Vmag"), "V"),
    ("G", "G", "mag", 3, [("plain", "phot_g_mean_mag", None)], ("GAIAmag", None), None),
    ("Tmag", "T", "mag", 3, [], ("Tmag", "e_Tmag"), None),
]
# DR4 puts GSP-Phot first: its GSP-Spec (ap_rvs) reaches G ~ 14, where it is poor (TIC 415768242:
# GSP-Spec Teff 3966 ± 323 K, GSP-Phot 5038 K, TIC 4735 K). DR3 had GSP-Spec for bright stars only.
_DR4_SPEC: dict[str, list[tuple[str, str, str | None]]] = {
    **{key: [("ap", f"{key}_gspphot", "GSP-Phot"), ("ap", f"{key}_gspspec", "GSP-Spec")]
       for key in ("teff", "logg", "mh")},
    "distance": [("ap", "distance_gspphot", "GSP-Phot")],
}


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return None if math.isnan(value) else float(value)


def _span_err(lo: Any, hi: Any) -> float | None:
    lo, hi = _num(lo), _num(hi)
    return None if lo is None or hi is None else (hi - lo) / 2


def _gaia_cell(data: Mapping[str, Any], spec: list[tuple[str, str, str | None]]) -> ParamCell | None:
    for kind, col, note in spec:
        if kind == "ap":
            src = data.get("ap") or {}
            value = _num(src.get(col))
            err = _span_err(src.get(f"{col}_lower"), src.get(f"{col}_upper"))
        elif kind == "dist":
            src = data.get("distance") or {}
            value = _num(src.get(f"r_med_{col}"))
            err = _span_err(src.get(f"r_lo_{col}"), src.get(f"r_hi_{col}"))
            note = note or f"Bailer-Jones {col}"
        else:
            value, err = _num(data.get(col)), None
        if value is not None:
            return ParamCell(value=value, err=err, note=note)
    return None


def _cell(data: Mapping[str, Any], value_key: str, err_key: str | None) -> ParamCell | None:
    value = _num(data.get(value_key))
    if value is None:
        return None
    return ParamCell(value=value, err=_num(data.get(err_key)) if err_key else None)


def _ok_data(results: Mapping[str, SourceResult], name: str) -> Mapping[str, Any] | None:
    res = results.get(name)
    if res is None or res.status != "ok" or not isinstance(res.data, Mapping):
        return None
    return res.data


def disagree(a: ParamCell, b: ParamCell, sigma: float, fraction: float,
             absolute: float | None) -> bool:
    if a.value is None or b.value is None:
        return False
    diff = abs(a.value - b.value)
    if a.err is not None and b.err is not None:
        return diff > sigma * math.hypot(a.err, b.err)
    if absolute is not None:
        return diff > absolute
    mean = (abs(a.value) + abs(b.value)) / 2
    return mean > 0 and diff / mean > fraction


def parameter_rows(results: Mapping[str, SourceResult], cfg: ParametersConfig) -> list[ParamRow]:
    """Cells "gaia" (Gaia DR4), "gaia_dr3", "tic" and "simbad"; every pair is compared."""
    gaia = _ok_data(results, "gaia_core")
    gaia_dr3 = _ok_data(results, "gaia_core_dr3")
    tic = _ok_data(results, "tic")
    simbad = _ok_data(results, "simbad")
    rows: list[ParamRow] = []
    for key, label, unit, decimals, gspec, tspec, skey in _ROWS:
        cells: dict[str, ParamCell] = {}
        dr4_spec = _DR4_SPEC.get(key, gspec)
        if gaia is not None and dr4_spec and (c := _gaia_cell(gaia, dr4_spec)):
            cells["gaia"] = c
        if gaia_dr3 is not None and gspec and (c := _gaia_cell(gaia_dr3, gspec)):
            cells["gaia_dr3"] = c
        if tic is not None and tspec and (c := _cell(tic, *tspec)):
            cells["tic"] = c
        if simbad is not None and skey and (c := _cell(simbad, skey, None)):
            cells["simbad"] = c
        if not cells:
            continue
        values = list(cells.values())
        absolute = cfg.disagreement_absolute.get(key)
        flagged = any(
            disagree(values[i], values[j], cfg.disagreement_sigma,
                     cfg.disagreement_fraction, absolute)
            for i in range(len(values)) for j in range(i + 1, len(values))
        )
        rows.append(ParamRow(key=key, label=label, unit=unit, decimals=decimals,
                             cells=cells, disagree=flagged))
    return rows


def flags(identity: StarIdentity, results: Mapping[str, SourceResult],
          cfg: FlagsConfig) -> list[str]:
    out: list[str] = []
    gaia = _ok_data(results, "gaia_core") or {}
    tic = _ok_data(results, "tic") or {}
    for release, data in (("DR4", gaia), ("DR3", _ok_data(results, "gaia_core_dr3") or {})):
        ruwe = _num(data.get("ruwe"))
        if ruwe is not None and ruwe > cfg.ruwe_max:
            out.append(f"Gaia {release} RUWE {ruwe:.1f}: possible unresolved companion")
    contratio = _num(tic.get("contratio"))
    if contratio is not None and contratio > cfg.contamination_max:
        out.append(f"TIC contamination ratio {contratio:.2f}")
    # Without a DR4 row (an outage, or no probable DR4 match), the DR3 row's flags stand in.
    release, row = ("DR4", gaia) if gaia else ("DR3", _ok_data(results, "gaia_core_dr3") or {})
    if row.get("phot_variable_flag") == "VARIABLE":
        text = f"Gaia {release} flags the star as photometrically variable"
        cls, score = row.get("phot_variable_best_class"), _num(row.get("phot_variable_score"))
        if isinstance(cls, str) and cls.strip():
            text += f" (best class {cls.strip()}" + (
                f", score {score_text(score)})" if score is not None else ")")
        out.append(text)
    nss = _num(row.get("non_single_star"))
    if nss is not None and nss > 0:
        out.append(f"Gaia {release} non-single-star flag set")
    out.extend(_epoch_flags(results, cfg))
    out.extend(_companion_flags(results))
    return out


def score_text(score: float) -> str:
    """Two decimals, or one significant figure below 0.01 (Kepler-10's 0.002 is not 0.00)."""
    return f"{score:.2f}" if abs(score) >= 0.01 or score == 0 else f"{score:.1g}"


def _epoch_stats(results: Mapping[str, SourceResult], key: str) -> Mapping[str, Any]:
    value = (_ok_data(results, "gaia_epoch_stats") or {}).get(key)
    return value if isinstance(value, Mapping) else {}


def _scan_flagged(sig: float | None, cfg: FlagsConfig) -> bool:
    return sig is not None and sig > cfg.gaia_scanangle_sig_max


def _g_band_period(results: Mapping[str, SourceResult],
                   cfg: FlagsConfig) -> tuple[float, float] | None:
    """(period in days, false-alarm probability) of DR4's G-band periodogram peak when it is
    significant and does not follow the scan direction; a missing scan test does not block it."""
    scan = _epoch_stats(results, "scan")
    freq, log_fap = _num(scan.get("g_freq")), _num(scan.get("g_log_fap"))
    if freq is None or freq <= 0 or log_fap is None:
        return None
    fap = 10 ** log_fap
    if fap >= cfg.gaia_period_fap_max or _scan_flagged(_num(scan.get("g_sig")), cfg):
        return None
    return 1 / freq, fap


def _epoch_flags(results: Mapping[str, SourceResult], cfg: FlagsConfig) -> list[str]:
    out: list[str] = []
    rv = _epoch_stats(results, "rv")
    ratio, n = _num(rv.get("ratio")), _num(rv.get("n"))
    if (ratio is not None and n is not None and ratio >= cfg.gaia_rv_scatter_ratio_max
            and n >= cfg.gaia_rv_min_epochs):
        text = f"Gaia DR4 RV scatter {ratio:.1f}× the errors over {n:.0f} epochs"
        std, rng = _num(rv.get("std_kms")), _num(rv.get("range_kms"))
        extras = ([f"σ = {std:.1f} km/s"] if std is not None else []) + (
            [f"range {rng:.0f} km/s"] if rng is not None else [])
        out.append(text + (f" ({', '.join(extras)})" if extras else ""))
    scan = _epoch_stats(results, "scan")
    if _scan_flagged(sig := _num(scan.get("g_sig")), cfg):
        out.append(f"Gaia DR4 G-band variation follows the scan direction (significance "
                   f"{sig:.0f}): likely light from a close neighbor")
    if _scan_flagged(sig := _num(scan.get("astro_sig")), cfg):
        out.append(f"Gaia DR4 astrometric signal follows the scan direction (significance "
                   f"{sig:.0f}): likely a close neighbor")
    if (peak := _g_band_period(results, cfg)) is not None:
        out.append(f"Gaia DR4 G-band period {peak[0]:.4f} d (FAP {peak[1]:.0e})")
    return out


def gaia_periods(results: Mapping[str, SourceResult], cfg: FlagsConfig) -> list[tuple[str, float]]:
    """Gaia DR4's periods for the periodogram marks: the G-band peak when it passes the flag's
    tests, then each variability-class period."""
    out: list[tuple[str, float]] = []
    if (peak := _g_band_period(results, cfg)) is not None:
        out.append(("Gaia DR4 G", peak[0]))
    vari = _ok_data(results, "gaia_vari") or {}
    for per in _dict_rows(vari.get("periods")):
        period = _num(per.get("period_d"))
        if per.get("type") and period is not None and period > 0:
            out.append((f"Gaia DR4 {per['type']}", period))
    return out


def _ok_rows(results: Mapping[str, SourceResult], name: str) -> list[Mapping[str, Any]]:
    res = results.get(name)
    if res is None or res.status != "ok" or not isinstance(res.data, list):
        return []
    return [r for r in res.data if isinstance(r, Mapping)]


def _dict_rows(value: Any) -> list[Mapping[str, Any]]:
    return [r for r in value if isinstance(r, Mapping)] if isinstance(value, list) else []


def _tagged(items: list[tuple[Any, Any]]) -> list[str]:
    return [f"{ident} ({disp})" if disp else str(ident) for ident, disp in items if ident]


def toi_source(results: Mapping[str, SourceResult]) -> str | None:
    """The one source whose TOIs are shown: the archive when ok, else ExoFOP when ok."""
    if _ok_data(results, "exoplanet_archive") is not None:
        return "exoplanet_archive"
    if _ok_data(results, "exofop") is not None:
        return "exofop"
    return None


def toi_entries(results: Mapping[str, SourceResult]) -> list[tuple[Any, Any]]:
    """(toi, disposition) pairs from toi_source(); an ok archive with no TOIs gives []."""
    source = toi_source(results)
    if source is None:
        return []
    data = _ok_data(results, source) or {}
    key = "disposition" if source == "exoplanet_archive" else "disp_tfop"
    return [(t.get("toi"), t.get(key)) for t in _dict_rows(data.get("tois"))]


def ctoi_entries(results: Mapping[str, SourceResult]) -> list[tuple[Any, Any]]:
    """(ctoi, disposition) pairs from ExoFOP, the only source of CTOIs; [] when it failed."""
    data = _ok_data(results, "exofop") or {}
    return [(c.get("ctoi"), c.get("disposition")) for c in _dict_rows(data.get("ctois"))]


def tagged(items: list[tuple[Any, Any]]) -> list[str]:
    """'ID (disposition)', or 'ID' without one; rows without an ID are left out."""
    return _tagged(items)


def _companion_flags(results: Mapping[str, SourceResult]) -> list[str]:
    out: list[str] = []
    archive = _ok_data(results, "exoplanet_archive")
    exofop = _ok_data(results, "exofop")

    planets = _dict_rows(archive.get("planets")) if archive else []
    if planets:
        n = len(planets)
        out.append(f"{n} confirmed planet{'s' if n != 1 else ''}")
    tois = _tagged(toi_entries(results))
    if tois:
        out.append("TOIs: " + ", ".join(tois))
    ctois = _tagged(ctoi_entries(results))
    if ctois:
        out.append("CTOIs: " + ", ".join(ctois))
    kois = _tagged([(k.get("koi"), k.get("disposition"))
                    for k in _dict_rows(archive.get("kois"))]) if archive else []
    if kois:
        out.append("KOIs: " + ", ".join(kois))

    neighbors = {r.get("source_id"): r for r in _ok_rows(results, "gaia_neighbors")}
    for row in _ok_rows(results, "gaia_nss"):
        if (text := _nss_flag(row, neighbors)) is not None:
            out.append(text)

    vari = _ok_data(results, "gaia_vari") or {}
    for cls in _dict_rows(vari.get("classes")):
        if cls.get("class"):
            out.append(f"Gaia DR4 variability class: {cls['class']}")
    for per in _dict_rows(vari.get("periods")):
        period = _num(per.get("period_d"))
        if per.get("type") and period is not None:
            out.append(f"Gaia DR4 {per['type']} period {period:.3f} d")
    flares = _num(vari.get("flares"))
    if flares is not None and flares > 0:
        out.append(f"Gaia DR4 flaring star: {flares:.0f} flare{'s' if flares != 1 else ''}")

    for row in _ok_rows(results, "vsx"):
        if not row.get("name") or not row.get("type"):
            continue
        text = f"VSX: {row['name']}, type {row['type']}"
        period = _num(row.get("period_d"))
        if period is not None:
            text += f", P = {period:.10g} d"
        out.append(text)

    for row in _ok_rows(results, "wds"):
        sep = _num(row.get("sep_arcsec"))
        if row.get("wds") is None or sep is None:
            continue
        label = " ".join(str(row[k]) for k in ("wds", "disc", "comp") if row.get(k))
        text = f"WDS {label}: {sep:.1f}″"
        if row.get("last_obs") is not None:
            text += f" (observed {row['last_obs']})"
        out.append(text)

    for row in _ok_rows(results, "sb9"):
        period = _num(row.get("period_d"))
        if period is None:
            continue
        text = f"SB9 orbit: P = {period:.10g} d"
        k1 = _num(row.get("k1_kms"))
        if k1 is not None:
            text += f", K1 = {k1:.10g} km/s"
        out.append(text)

    for row in _ok_rows(results, "wide_binaries"):
        sep = _num(row.get("sep_arcsec"))
        if row.get("companion") is None or sep is None:
            continue
        text = f"Gaia wide binary: Gaia DR3 {row['companion']} at {sep:.1f}″"
        sep_au = _num(row.get("sep_au"))
        if sep_au is not None:
            text += f" ({sep_au:.0f} au)"
        chance = _num(row.get("R_chance"))
        if chance is not None:
            text += f", R = {chance:.2g}"
        out.append(text)
    return out


def _nss_flag(row: Mapping[str, Any], neighbors: Mapping[Any, Mapping[str, Any]]) -> str | None:
    """The flag for one gaia_nss row; masses (shown in the report) give none."""
    kind, sol, period = row.get("kind"), row.get("type"), _num(row.get("period_d"))
    if kind == "resolved_pair":
        text = "Gaia DR4 resolved pair"
        sec = row.get("secondary_id")
        if sec:
            text += f": Gaia DR4 {sec}"
        if (sep := _num(row.get("sep_mas"))) is not None:
            text += f" at {sep / 1000:.2f}″"
        if (sep_au := _num(row.get("sep_au"))) is not None:
            text += f" ({sep_au:.0f} au)"
        if (pa := _num(row.get("pa_deg"))) is not None:
            text += f", PA {pa:.0f}°"
        if sec and (dg := _num((neighbors.get(sec) or {}).get("delta_g"))) is not None:
            text += f", ΔG {dg:.1f}"
        return text + (f" ({sol})" if sol else "")
    if kind == "rvs_orbit":
        return f"Gaia DR4 RVS orbit, P = {period:.2f} d" if period is not None else None
    if kind == "exoplanet":
        text = "Gaia DR4 exoplanet candidate"
        if cand := row.get("candidate_id"):
            text += f" {cand}"
        if sol:
            text += f" ({sol})"
        if known := row.get("known_system"):
            text += f", known system {known}"
        return text
    if kind == "masses" or not sol:
        return None
    if period is not None:
        return f"Gaia DR4 {sol} orbit, P = {period:.2f} d"
    return f"Gaia DR4 {sol} solution"


def description_line(results: Mapping[str, SourceResult], rows: list[ParamRow]) -> str:
    parts: list[str] = []
    simbad = _ok_data(results, "simbad") or {}
    if sp_type := simbad.get("sp_type"):
        parts.append(str(sp_type))
    by_key = {r.key: r for r in rows}
    vrow = by_key.get("V")
    if vrow:
        cell = vrow.cells.get("simbad") or vrow.cells.get("tic")
        if cell and cell.value is not None:
            parts.append(f"V = {cell.value:.2f}")
    drow = by_key.get("distance")
    if drow:
        cell = drow.cells.get("gaia") or drow.cells.get("gaia_dr3") or drow.cells.get("tic")
        if cell and cell.value is not None:
            parts.append(f"{cell.value:.1f} pc")
    return ", ".join(parts)


def simbad_references(results: Mapping[str, SourceResult]) -> str:
    """'SIMBAD: N references' when SIMBAD answered with a numeric reference count, else ''."""
    count = _num((_ok_data(results, "simbad") or {}).get("nbref"))
    if count is None or not math.isfinite(count):
        return ""
    n = int(count)
    return f"SIMBAD: {n} reference{'s' if n != 1 else ''}"


def header_line(results: Mapping[str, SourceResult], rows: list[ParamRow]) -> str:
    """The line under the star's name in the report and the terminal summary."""
    return " · ".join(t for t in (description_line(results, rows), simbad_references(results)) if t)


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def gaia_dr4_variability_lines(results: Mapping[str, SourceResult]) -> list[str]:
    """The report's "Gaia DR4 variability" block: photometry, RVs and astrometry, each line left
    out when DR4 gave nothing for it, and parts of a line left out when missing."""
    core = _ok_data(results, "gaia_core") or {}
    g_stats = _mapping((_ok_data(results, "gaia_vari") or {}).get("g_stats"))
    epoch = _ok_data(results, "gaia_epoch_stats") or {}
    scan, rv = _mapping(epoch.get("scan")), _mapping(epoch.get("rv"))
    lines: list[str] = []

    parts: list[str] = []
    flag = core.get("phot_variable_flag")
    if isinstance(flag, str) and flag.strip():
        extras = []
        if isinstance(cls := core.get("phot_variable_best_class"), str) and cls.strip():
            extras.append(f"best class {cls.strip()}")
        if (score := _num(core.get("phot_variable_score"))) is not None:
            extras.append(f"score {score_text(score)}")
        parts.append(f"variability flag {flag.strip()}"
                     + (f" ({', '.join(extras)})" if extras else ""))
    if (n := _num(g_stats.get("n"))) is not None:
        text = f"{n:.0f} G epochs"
        if (std := _num(g_stats.get("std_mag"))) is not None:
            text += f", std {std:.3f} mag"
        if (rng := _num(g_stats.get("range_mag"))) is not None:
            text += f", range {rng:.3f} mag"
        parts.append(text)
    peak = []
    if (freq := _num(scan.get("g_freq"))) is not None and freq > 0:
        text = f"G periodogram peak {1 / freq:.4g} d"
        if (log_fap := _num(scan.get("g_log_fap"))) is not None:
            text += f" (log FAP {log_fap:.1f})"
        peak.append(text)
    if (sig := _num(scan.get("g_sig"))) is not None:
        peak.append(f"scan-direction significance {sig:.1f}")
    if peak:
        parts.append(", ".join(peak))
    if parts:
        lines.append("Photometry: " + "; ".join(parts) + ".")

    if (n := _num(rv.get("n"))) is not None:
        text = f"RVs: {n:.0f} epochs"
        if (span := _num(rv.get("span_d"))) is not None:
            text += f" over {span:.0f} d"
        std, ratio = _num(rv.get("std_kms")), _num(rv.get("ratio"))
        if std is not None:
            text += f", σ = {std:.1f} km/s" + (f" ({ratio:.1f}× the errors)" if ratio is not None
                                               else "")
        elif ratio is not None:
            text += f", scatter {ratio:.1f}× the errors"
        if (rng := _num(rv.get("range_kms"))) is not None:
            text += f", range {rng:.0f} km/s"
        lines.append(text + ".")

    parts = []
    if (ruwe := _num(core.get("ruwe"))) is not None:
        parts.append(f"RUWE {ruwe:.2f}")
    elif core:
        origin = core.get("astrometry_origin")
        parts.append(f"no RUWE (astrometry from {origin})" if origin else "no RUWE")
    if (sig := _num(scan.get("astro_sig"))) is not None:
        parts.append(f"scan-direction significance {sig:.1f}")
    if (freq := _num(scan.get("astro_freq"))) is not None and freq > 0:
        text = f"circular-orbit periodogram peak {1 / freq:.4g} d"
        if (log_fap := _num(scan.get("astro_log_fap"))) is not None:
            text += f" (log FAP {log_fap:.1f})"
        parts.append(text)
    if parts:
        lines.append("Astrometry: " + "; ".join(parts) + ".")
    return lines


_EPOCH_KINDS = (("has_epoch_photometry", "photometry"), ("has_epoch_astrometry", "astrometry"),
                ("has_epoch_rv", "RVs"), ("has_epoch_rvs", "RVS spectra"))


def gaia_epoch_data_line(results: Mapping[str, SourceResult]) -> str | None:
    """Which Gaia DR4 epoch data exist for the star; None without a DR4 row."""
    core = _ok_data(results, "gaia_core")
    if core is None:
        return None
    kinds = [name for key, name in _EPOCH_KINDS
             if (v := _num(core.get(key))) is not None and v > 0 or core.get(key) is True]
    return f"Gaia DR4 epoch data: {', '.join(kinds) if kinds else 'none'}."
