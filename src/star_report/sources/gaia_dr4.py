"""Gaia DR4: the resolver's lookups and the DR4 sources, via the ESA TAP service.

DR4 renamed many DR3 columns (for example classifier_best_class_name, acceleration_ra,
first_derivative_velocity, solution_type), so each table has its own column map here.
"""

from __future__ import annotations

from typing import Any

import requests

from star_report.sources.base import tap_rows
from star_report.sources.gaia import _LOOKUP_COLS, TAP_URL, _id, _int_id, _norm_lookup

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
