"""Gaia DR3: the resolver's lookups and the DR3 core source (the comparison column), via the
ESA TAP service. Helpers shared with the DR4 sources live here too."""

from __future__ import annotations

from typing import Any

import requests

from star_report.sources.base import Source, SourceContext, tap_rows

TAP_URL = "https://gea.esac.esa.int/tap-server/tap"
# Epoch data (DataLink). DR4 rejects DATA_STRUCTURE=INDIVIDUAL with HTTP 500; it wants
# DATAMODEL_STANDARD.
DATALINK_URL = "https://gea.esac.esa.int/data-server/data"

_SOURCE_COLS = [
    "source_id", "ra", "dec", "ref_epoch", "parallax", "parallax_error", "pmra", "pmdec",
    "phot_g_mean_mag", "phot_bp_mean_mag", "phot_rp_mean_mag", "bp_rp", "ruwe",
    "radial_velocity", "radial_velocity_error", "has_rvs", "phot_variable_flag",
    "non_single_star",
]
_AP_BASES = [f"{q}_{m}" for m in ("gspphot", "gspspec") for q in ("teff", "logg", "mh")] + [
    f"{q}_flame" for q in ("radius", "mass", "lum", "age")
]
_AP_COLS = [c for b in _AP_BASES for c in (b, f"{b}_lower", f"{b}_upper")]
_DIST_COLS = ["r_med_geo", "r_lo_geo", "r_hi_geo",
              "r_med_photogeo", "r_lo_photogeo", "r_hi_photogeo"]
_LOOKUP_COLS = ["source_id", "ra", "dec", "ref_epoch", "parallax", "pmra", "pmdec",
                "radial_velocity", "phot_g_mean_mag", "bp_rp"]

_CORE_ADQL = (
    "SELECT " + ", ".join(
        [f"g.{c}" for c in _SOURCE_COLS] + [f"ap.{c}" for c in _AP_COLS]
        + [f"d.{c}" for c in _DIST_COLS])
    + " FROM gaiadr3.gaia_source AS g"
    " LEFT JOIN gaiadr3.astrophysical_parameters AS ap ON ap.source_id = g.source_id"
    " LEFT JOIN external.gaiaedr3_distance AS d ON d.source_id = g.source_id"
    " WHERE g.source_id = {id}"
)


def _id(value: Any) -> str | None:
    return None if value is None else str(int(value))


def _int_id(gaia_id: str) -> int:
    return int(str(gaia_id).strip())  # int() also rejects anything that is not digits


def _norm_lookup(row: dict) -> dict:
    out = dict(row)
    out["source_id"] = _id(row.get("source_id"))
    return out


def by_id(dr3_id: str, session: requests.Session) -> dict | None:
    adql = (f"SELECT {', '.join(_LOOKUP_COLS)} FROM gaiadr3.gaia_source "
            f"WHERE source_id = {_int_id(dr3_id)}")
    rows = tap_rows(TAP_URL, adql, session)
    return _norm_lookup(rows[0]) if rows else None


def cone_adql(ra: float, dec: float, radius_arcsec: float) -> str:
    r_deg = radius_arcsec / 3600
    point = f"POINT('ICRS', {ra!r}, {dec!r})"
    return (
        f"SELECT {', '.join(_LOOKUP_COLS)}, "
        f"3600 * DISTANCE(POINT('ICRS', ra, dec), {point}) AS dist_arcsec "
        f"FROM gaiadr3.gaia_source "
        f"WHERE 1=CONTAINS(POINT('ICRS', ra, dec), CIRCLE('ICRS', {ra!r}, {dec!r}, {r_deg!r})) "
        f"ORDER BY dist_arcsec"
    )


def cone(ra: float, dec: float, radius_arcsec: float, session: requests.Session) -> list[dict]:
    return [_norm_lookup(r) for r in tap_rows(TAP_URL, cone_adql(ra, dec, radius_arcsec), session)]


def _neighbourhood(adql: str, session: requests.Session) -> list[dict]:
    out = []
    for r in tap_rows(TAP_URL, adql, session):
        out.append({**r, "dr2_source_id": _id(r.get("dr2_source_id")),
                    "dr3_source_id": _id(r.get("dr3_source_id"))})
    return out


_NBH_COLS = "dr2_source_id, dr3_source_id, angular_distance, magnitude_difference"


def dr3_from_dr2(dr2_id: str, session: requests.Session) -> list[dict]:
    return _neighbourhood(
        f"SELECT {_NBH_COLS} FROM gaiadr3.dr2_neighbourhood "
        f"WHERE dr2_source_id = {_int_id(dr2_id)}", session)


def dr2_from_dr3(dr3_id: str, session: requests.Session) -> list[dict]:
    return _neighbourhood(
        f"SELECT {_NBH_COLS} FROM gaiadr3.dr2_neighbourhood "
        f"WHERE dr3_source_id = {_int_id(dr3_id)}", session)


class GaiaCoreDr3(Source):
    """Gaia DR3 core parameters: the comparison column, with Bailer-Jones distances."""
    name = "gaia_core_dr3"
    group = "gaia"
    service = "Gaia DR3 (ESA TAP)"
    catalog_version = "Gaia DR3"
    needs = ("gaia_dr3_id",)

    def query(self, ctx: SourceContext) -> dict:
        return {"source_id": ctx.identity.gaia_dr3_id}

    def fetch(self, ctx: SourceContext) -> Any:
        adql = _CORE_ADQL.format(id=_int_id(ctx.identity.gaia_dr3_id))
        return tap_rows(TAP_URL, adql, ctx.session)

    def parse(self, raw: Any, ctx: SourceContext) -> dict | None:
        if not raw:
            return None
        row = raw[0]
        out = {c: row.get(c) for c in _SOURCE_COLS}
        out["source_id"] = _id(row.get("source_id"))
        out["ap"] = {c: row.get(c) for c in _AP_COLS}
        out["distance"] = {c: row.get(c) for c in _DIST_COLS}
        return out


def _safe_id(gaia_id: Any) -> int | None:
    try:
        return _int_id(gaia_id)
    except (TypeError, ValueError):
        return None


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if value == value else None


def _dicts(value: Any) -> list[dict]:
    return [r for r in value if isinstance(r, dict)] if isinstance(value, list) else []


def _all_ok(outcomes: list[tuple[str, Any]]) -> list[Any]:
    """parallel_map's results, or a raise, so nothing partial is cached.

    A query's own error is raised in preference to a timeout, so the service's message (an HTTP 503,
    say) is not hidden behind "timed out" when another query is still waiting.
    """
    for wanted in ("error", "timeout"):
        for status, value in outcomes:
            if status == wanted:
                raise value
    return [value for _, value in outcomes]
