"""Gaia DR4: the resolver's lookups and the DR4 sources, via the ESA TAP service.

DR4 renamed many DR3 columns (for example classifier_best_class_name, acceleration_ra,
first_derivative_velocity, solution_type), so each table has its own column map here.
"""

from __future__ import annotations

from typing import Any

import requests

from star_report.sources.base import Source, SourceContext, tap_rows
from star_report.sources.gaia import (
    _LOOKUP_COLS, TAP_URL, _id, _int_id, _norm_lookup, _num, _safe_id)

_NBH_COLS = "source_id, dr3_source_id, angular_distance, magnitude_difference, probable_match"


def by_id(dr4_id: str, session: requests.Session) -> dict | None:
    adql = (f"SELECT {', '.join(_LOOKUP_COLS)} FROM gaiadr4.gaia_source "
            f"WHERE source_id = {_int_id(dr4_id)}")
    rows = tap_rows(TAP_URL, adql, session)
    return _norm_lookup(rows[0]) if rows else None


def cone_adql(ra: float, dec: float, radius_arcsec: float) -> str:
    r_deg = radius_arcsec / 3600
    point = f"POINT('ICRS', {float(ra)!r}, {float(dec)!r})"
    return (
        f"SELECT {', '.join(_LOOKUP_COLS)}, "
        f"3600 * DISTANCE(POINT('ICRS', ra, dec), {point}) AS dist_arcsec "
        f"FROM gaiadr4.gaia_source "
        f"WHERE 1=CONTAINS(POINT('ICRS', ra, dec), "
        f"CIRCLE('ICRS', {float(ra)!r}, {float(dec)!r}, {float(r_deg)!r})) "
        f"ORDER BY dist_arcsec"
    )


def cone(ra: float, dec: float, radius_arcsec: float, session: requests.Session) -> list[dict]:
    return [_norm_lookup(r) for r in tap_rows(TAP_URL, cone_adql(ra, dec, radius_arcsec), session)]


def _neighbourhood(where: str, session: requests.Session) -> list[dict]:
    """gaiadr4.dr3_neighbourhood rows: DR4 source_id and dr3_source_id as text,
    angular_distance in mas, probable_match True when both are the same object."""
    rows = tap_rows(TAP_URL, f"SELECT {_NBH_COLS} FROM gaiadr4.dr3_neighbourhood WHERE {where}",
                    session)
    out = []
    for r in rows:
        match: Any = r.get("probable_match")
        out.append({**r, "source_id": _id(r.get("source_id")),
                    "dr3_source_id": _id(r.get("dr3_source_id")),
                    "probable_match": bool(match is True or match == 1)})
    return out


def dr4_from_dr3(dr3_id: str, session: requests.Session) -> list[dict]:
    return _neighbourhood(f"dr3_source_id = {_int_id(dr3_id)}", session)


def dr3_from_dr4(dr4_id: str, session: requests.Session) -> list[dict]:
    return _neighbourhood(f"source_id = {_int_id(dr4_id)}", session)


# ---- gaia_core: gaia_source with its flags and astrophysical parameters ----

_TEXT_COLS = ["astrometry_origin", "phot_variable_flag", "phot_variable_best_class"]
_INT_COLS = ["rv_nb_transits", "non_single_star", "sea_env_flag", "has_epoch_rvs"]
_BOOL_COLS = ["unreliable_astrometry", "has_epoch_photometry", "has_epoch_astrometry",
              "has_epoch_rv"]
_SOURCE_COLS = [
    "source_id", "ra", "dec", "ref_epoch", "parallax", "parallax_error", "pmra", "pmdec",
    "phot_g_mean_mag", "phot_bp_mean_mag", "phot_rp_mean_mag", "bp_rp", "ruwe",
    "astrometric_excess_noise", "ipd_frac_multi_peak", "astrometry_origin",
    "unreliable_astrometry", "radial_velocity", "radial_velocity_error", "rv_nb_transits",
    "phot_variable_flag", "phot_variable_best_class", "phot_variable_score",
]
_FLAG_COLS = ["non_single_star", "sea_env_flag", "has_epoch_photometry", "has_epoch_astrometry",
              "has_epoch_rv", "has_epoch_rvs"]


def _with_bounds(bases: list[str]) -> list[str]:
    return [c for b in bases for c in (b, f"{b}_lower", f"{b}_upper")]


_XP_COLS = _with_bounds([f"{q}_gspphot" for q in ("teff", "logg", "mh")]
                        + [f"{q}_flame" for q in ("radius", "mass", "lum", "age")]
                        + ["distance_gspphot"])
_RVS_COLS = _with_bounds([f"{q}_gspspec" for q in ("teff", "logg", "mh")])
_CORE_ADQL = (
    "SELECT " + ", ".join(
        [f"g.{c}" for c in _SOURCE_COLS] + [f"f.{c}" for c in _FLAG_COLS]
        + [f"xp.{c}" for c in _XP_COLS] + [f"rvs.{c}" for c in _RVS_COLS])
    + " FROM gaiadr4.gaia_source AS g"
    " LEFT JOIN gaiadr4.all_source_flags AS f ON f.source_id = g.source_id"
    " LEFT JOIN gaiadr4.ap_xp AS xp ON xp.source_id = g.source_id"
    " LEFT JOIN gaiadr4.ap_rvs AS rvs ON rvs.source_id = g.source_id"
    " WHERE g.source_id = {id}"
)


def _value(col: str, value: Any) -> Any:
    """A gaia_source or all_source_flags value of the column's type, else None."""
    if col in _TEXT_COLS:
        return (value.strip() or None) if isinstance(value, str) else None
    if col in _BOOL_COLS:
        return bool(value) if isinstance(value, bool) or value in (0, 1) else None
    if col in _INT_COLS:
        number = _num(value)
        return int(number) if number is not None and number.is_integer() else None
    return _num(value)


class GaiaCore(Source):
    """Gaia DR4 core parameters: astrometry, photometry, RV, flags, GSP-Phot, GSP-Spec, FLAME."""
    name = "gaia_core"
    group = "gaia"
    service = "Gaia DR4 (ESA TAP)"
    catalog_version = "Gaia DR4"
    needs = ("gaia_dr4_id",)

    def query(self, ctx: SourceContext) -> dict:
        return {"release": "dr4", "tables": ["gaia_source", "all_source_flags", "ap_xp", "ap_rvs"],
                "source_id": ctx.identity.gaia_dr4_id}

    def fetch(self, ctx: SourceContext) -> Any:
        adql = _CORE_ADQL.format(id=_int_id(ctx.identity.gaia_dr4_id))
        return tap_rows(TAP_URL, adql, ctx.session)

    def parse(self, raw: Any, ctx: SourceContext) -> dict | None:
        if not isinstance(raw, list) or not raw or not isinstance(raw[0], dict):
            return None
        row = raw[0]
        out = {c: _value(c, row.get(c)) for c in _SOURCE_COLS + _FLAG_COLS}
        source_id = _safe_id(row.get("source_id"))
        out["source_id"] = None if source_id is None else str(source_id)
        out["ap"] = {c: _num(row.get(c)) for c in _XP_COLS + _RVS_COLS}
        return out
