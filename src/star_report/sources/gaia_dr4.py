"""Gaia DR4: the resolver's lookups and the DR4 sources, via the ESA TAP service.

DR4 renamed many DR3 columns (for example classifier_best_class_name, acceleration_ra,
first_derivative_velocity, solution_type), so each table has its own column map here.
"""

from __future__ import annotations

import csv
import io
from typing import Any

import requests

from star_report.coords import at_gaia_epoch
from star_report.sources.base import Source, SourceContext, parallel_map, tap_rows
from star_report.sources.gaia import (
    _LOOKUP_COLS, DATALINK_URL, TAP_URL, _all_ok, _dicts, _id, _int_id, _norm_lookup, _num,
    _safe_id)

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
        return _text(value)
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


def _text_id(value: Any) -> str | None:
    """A Gaia source ID as text, or None when it is not one."""
    sid = None if isinstance(value, bool) else _safe_id(value)
    return None if sid is None else str(sid)


# ---- gaia_neighbors: the DR4 cone around the target ----


class GaiaNeighbors(Source):
    name = "gaia_neighbors"
    group = "gaia"
    service = "Gaia DR4 (ESA TAP)"
    catalog_version = "Gaia DR4"
    needs = ("gaia_dr4_id",)

    def _radius(self, ctx: SourceContext) -> float:
        return ctx.config.sources.radius_arcsec["gaia_neighbors"]

    def query(self, ctx: SourceContext) -> dict:
        # Centred at DR4's epoch: during a Gaia outage the identity's position is SIMBAD's
        # J2000 one, which for a high-proper-motion star lies far from its Gaia source.
        ra, dec = at_gaia_epoch(ctx.identity.position)
        return {"release": "dr4", "ra": ra, "dec": dec, "radius_arcsec": self._radius(ctx)}

    def fetch(self, ctx: SourceContext) -> Any:
        q = self.query(ctx)
        return tap_rows(TAP_URL, cone_adql(q["ra"], q["dec"], q["radius_arcsec"]), ctx.session)

    def parse(self, raw: Any, ctx: SourceContext) -> list[dict] | None:
        rows = _dicts(raw)
        if not rows:
            return None
        target_id = str(ctx.identity.gaia_dr4_id)
        target_g = next((_num(r.get("phot_g_mean_mag")) for r in rows
                         if _text_id(r.get("source_id")) == target_id), None)
        out = []
        for r in rows:
            g = _num(r.get("phot_g_mean_mag"))
            out.append({
                "source_id": _text_id(r.get("source_id")),
                "ra": _num(r.get("ra")),
                "dec": _num(r.get("dec")),
                "G": g,
                "bp_rp": _num(r.get("bp_rp")),
                "dist_arcsec": _num(r.get("dist_arcsec")),
                "delta_g": g - target_g if g is not None and target_g is not None else None,
            })
        return out


# ---- gaia_nss: non-single-star solutions, resolved pairs, masses, exoplanet candidates ----

NUM, ID, TEXT = "number", "id", "text"

# kind -> (DR4 table, has solution_type, {parsed key: (column, value kind)}). One source can have
# solutions in several tables (HD 18284 in DR3: an SB1 orbit and an Acceleration7).
_NSS = {
    "orbit": ("nss_two_body_orbit", True, {
        "period_d": ("period", NUM), "period_err": ("period_error", NUM),
        "ecc": ("eccentricity", NUM), "k1_kms": ("semi_amplitude_primary", NUM),
        "inclination": ("inclination", NUM), "mass_ratio": ("mass_ratio", NUM)}),
    # mas/yr^2; the derivatives, in mas/yr^3, exist for Acceleration9 only
    "acceleration": ("nss_acceleration_astro", True, {
        "accel_ra": ("acceleration_ra", NUM), "accel_ra_err": ("acceleration_ra_error", NUM),
        "accel_dec": ("acceleration_dec", NUM), "accel_dec_err": ("acceleration_dec_error", NUM),
        "deriv_accel_ra": ("derivative_acceleration_ra", NUM),
        "deriv_accel_ra_err": ("derivative_acceleration_ra_error", NUM),
        "deriv_accel_dec": ("derivative_acceleration_dec", NUM),
        "deriv_accel_dec_err": ("derivative_acceleration_dec_error", NUM),
        "significance": ("significance", NUM)}),
    # km/s, km/s/d and km/s/d^2; the second derivative exists for SecondDegreeTrendSB1 only
    "trend": ("nss_non_linear_spectro", True, {
        "mean_velocity": ("mean_velocity", NUM), "mean_velocity_err": ("mean_velocity_error", NUM),
        "first_deriv_velocity": ("first_derivative_velocity", NUM),
        "first_deriv_velocity_err": ("first_derivative_velocity_error", NUM),
        "second_deriv_velocity": ("second_derivative_velocity", NUM),
        "second_deriv_velocity_err": ("second_derivative_velocity_error", NUM)}),
    # separation in mas and au, position angle in degrees; both stars share one parallax
    "resolved_pair": ("nss_resolved_pair", True, {
        "secondary_id": ("source_id_secondary", ID), "sep_mas": ("separation", NUM),
        "sep_au": ("separation_au", NUM), "pa_deg": ("position_angle", NUM),
        "parallax": ("parallax", NUM), "parallax_err": ("parallax_error", NUM)}),
    # the RVS orbit table has no solution type, so it is not called SB1 or SB2
    "rvs_orbit": ("rvs_two_body_orbit", False, {
        "period_d": ("period", NUM), "period_err": ("period_error", NUM),
        "ecc": ("eccentricity", NUM), "k1_kms": ("semi_amplitude_primary", NUM)}),
    # solar masses
    "masses": ("nss_masses", False, {
        "m1": ("m1", NUM), "m1_lower": ("m1_lower", NUM), "m1_upper": ("m1_upper", NUM),
        "m2": ("m2", NUM), "m2_lower": ("m2_lower", NUM), "m2_upper": ("m2_upper", NUM)}),
    "exoplanet": ("gaia_exoplanet_candidates", True, {
        "candidate_id": ("gaia_candidate_id", TEXT), "confirmed_id": ("gaia_confirmed_id", TEXT),
        "known_system": ("known_system", TEXT), "origin": ("origin", TEXT)}),
}
_NSS_TABLES = [table for table, _, _ in _NSS.values()]


def _text(value: Any) -> str | None:
    return (value.strip() or None) if isinstance(value, str) else None


_CONVERT = {NUM: _num, ID: _text_id, TEXT: _text}


def _nss_adql(table: str, typed: bool, cols: dict, sid: int) -> str:
    selected = ["source_id", *(["solution_type"] if typed else []),
                *(col for col, _ in cols.values())]
    return f"SELECT {', '.join(selected)} FROM gaiadr4.{table} WHERE source_id = {sid}"


class GaiaNss(Source):
    name = "gaia_nss"
    group = "gaia"
    service = "Gaia DR4 (ESA TAP)"
    catalog_version = "Gaia DR4"
    needs = ("gaia_dr4_id",)

    def query(self, ctx: SourceContext) -> dict:
        # The release and table list are part of the cache key, so DR3 payloads, or ones
        # cached before a table was added, are not reused.
        return {"release": "dr4", "source_id": ctx.identity.gaia_dr4_id,
                "tables": list(_NSS_TABLES)}

    def fetch(self, ctx: SourceContext) -> Any:
        sid = _safe_id(ctx.identity.gaia_dr4_id)
        if sid is None:
            return {}
        adql = [_nss_adql(table, typed, cols, sid) for table, typed, cols in _NSS.values()]
        # The tables are queried concurrently in daemon threads; nothing partial is cached.
        rows = _all_ok(parallel_map(lambda q: tap_rows(TAP_URL, q, ctx.session), adql,
                                    self.timeout_s(ctx.config), name="gaia_nss"))
        return dict(zip(_NSS_TABLES, rows, strict=True))

    def parse(self, raw: Any, ctx: SourceContext) -> list[dict] | None:
        if not isinstance(raw, dict):
            return None
        out = []
        for kind, (table, typed, cols) in _NSS.items():
            for r in _dicts(raw.get(table)):
                out.append({"kind": kind,
                            "type": _text(r.get("solution_type")) if typed else None,
                            **{key: _CONVERT[vk](r.get(col)) for key, (col, vk) in cols.items()}})
        return out or None


# ---- gaia_vari: variability classes, periods, flares and G-band statistics ----

# in_vari_<flag> -> (DR4 table, period column, True when the column is a frequency in 1/d).
# vari_ms_oscillator is gone in DR4; the long-period variables' frequency is model_phot_frequency.
_VARI_PERIODS = {
    "eclipsing_binary": ("vari_eclipsing_binary", "frequency", True),
    "long_period_variable": ("vari_long_period_variable", "model_phot_frequency", True),
    "short_timescale": ("vari_short_timescale", "frequency", True),
    "rotation_modulation": ("vari_rotation_modulation", "best_rotation_period", False),
    "rrlyrae": ("vari_rrlyrae", "pf", False),
    "cepheid": ("vari_cepheid", "pf", False),
    "planetary_transit": ("vari_planetary_transit", "transit_period", False),
    "compact_companion": ("vari_compact_companion", "period", False),
}
# parsed key -> vari_summary column; the G-band field-of-view statistics (mag, days)
_G_STATS = {"n": "num_selected_g_fov", "std_mag": "std_dev_mag_g_fov",
            "range_mag": "range_mag_g_fov", "span_d": "time_duration_g_fov"}
_SUMMARY_COLS = ["source_id", "in_vari_classifier_result", "in_vari_flaring_star",
                 *(f"in_vari_{f}" for f in _VARI_PERIODS), *_G_STATS.values()]


def _count(value: Any) -> int | None:
    number = _num(value)
    return int(number) if number is not None and number.is_integer() else None


class GaiaVari(Source):
    name = "gaia_vari"
    group = "gaia"
    service = "Gaia DR4 (ESA TAP)"
    catalog_version = "Gaia DR4"
    needs = ("gaia_dr4_id",)

    def query(self, ctx: SourceContext) -> dict:
        return {"release": "dr4", "source_id": ctx.identity.gaia_dr4_id}

    def fetch(self, ctx: SourceContext) -> Any:
        sid = _safe_id(ctx.identity.gaia_dr4_id)
        if sid is None:
            return {"summary": None}
        rows = tap_rows(TAP_URL, f"SELECT {', '.join(_SUMMARY_COLS)} FROM gaiadr4.vari_summary "
                                 f"WHERE source_id = {sid}", ctx.session)
        if not rows:
            return {"summary": None}
        summary = {k: v for k, v in rows[0].items() if k != "source_id"}
        summary["source_id"] = _text_id(rows[0].get("source_id"))
        queries = {"classifier": (
            "SELECT classifier_name, classifier_best_class_name, classifier_best_class_prob "
            f"FROM gaiadr4.vari_classifier_result WHERE source_id = {sid}")}
        flags = [f for f in _VARI_PERIODS if summary.get(f"in_vari_{f}") is True]
        for f in flags:
            table, col, _ = _VARI_PERIODS[f]
            queries[f] = f"SELECT {col} FROM gaiadr4.{table} WHERE source_id = {sid}"
        if summary.get("in_vari_flaring_star") is True:
            queries["flares"] = ("SELECT num_flares FROM gaiadr4.vari_flaring_star "
                                 f"WHERE source_id = {sid}")
        # Independent queries run concurrently in daemon threads; nothing partial is cached.
        got = dict(zip(queries, _all_ok(parallel_map(
            lambda adql: tap_rows(TAP_URL, adql, ctx.session), list(queries.values()),
            self.timeout_s(ctx.config), name="gaia_vari")), strict=True))
        return {"summary": summary, "classifier": got["classifier"],
                "periods": {f: got[f] for f in flags}, "flares": got.get("flares", [])}

    def parse(self, raw: Any, ctx: SourceContext) -> dict:
        if not isinstance(raw, dict) or not isinstance(raw.get("summary"), dict):
            return {}
        summary = raw["summary"]
        classes = []
        for r in _dicts(raw.get("classifier")):
            name = _text(r.get("classifier_best_class_name"))
            if name:
                classes.append({"classifier": _text(r.get("classifier_name")), "class": name,
                                "score": _num(r.get("classifier_best_class_prob"))})
        periods = []
        by_flag = raw.get("periods")
        for flag, (_, col, is_freq) in _VARI_PERIODS.items():
            for r in _dicts(by_flag.get(flag)) if isinstance(by_flag, dict) else []:
                v = _num(r.get(col))
                if v is None or v <= 0:
                    continue
                periods.append({"type": flag, "period_d": 1 / v if is_freq else v})
        flares = next((n for r in _dicts(raw.get("flares"))
                       if (n := _count(r.get("num_flares"))) is not None), None)
        g_stats = {key: _num(summary.get(col)) for key, col in _G_STATS.items()}
        g_stats["n"] = _count(summary.get(_G_STATS["n"]))
        return {"classes": classes, "periods": periods, "flares": flares,
                "g_stats": g_stats if any(v is not None for v in g_stats.values()) else None}


# ---- gaia_epoch_stats: RV scatter and the scan-direction tests ----

_RV_STATS = {"n": "num_selected_rv", "std_kms": "std_dev_rv", "ratio": "std_dev_over_rms_err_rv",
             "range_kms": "range_rv", "span_d": "time_duration_rv", "outlier": "outlier_median_rv"}
# phot_g_freq_fap and astro_circ_freq_fap are log10 false-alarm probabilities
_SCAN = {"g_freq": "phot_g_freq", "g_log_fap": "phot_g_freq_fap", "g_sde": "phot_g_freq_sde",
         "g_sig": "phot_g_scanangle_sig24", "astro_freq": "astro_circ_freq",
         "astro_log_fap": "astro_circ_freq_fap", "astro_sig": "astro_scanangle_sig35"}
_EPOCH_TABLES = {"rv": ("vari_rad_vel_statistics", _RV_STATS),
                 "spurious": ("spurious_signal", _SCAN)}


class GaiaEpochStats(Source):
    """Statistics of the DR4 epoch data: RV scatter, and signals that follow the scan direction."""
    name = "gaia_epoch_stats"
    group = "gaia"
    service = "Gaia DR4 (ESA TAP)"
    catalog_version = "Gaia DR4"
    needs = ("gaia_dr4_id",)

    def query(self, ctx: SourceContext) -> dict:
        return {"release": "dr4", "source_id": ctx.identity.gaia_dr4_id,
                "tables": [table for table, _ in _EPOCH_TABLES.values()]}

    def fetch(self, ctx: SourceContext) -> Any:
        sid = _safe_id(ctx.identity.gaia_dr4_id)
        if sid is None:
            return {key: [] for key in _EPOCH_TABLES}
        adql = [f"SELECT source_id, {', '.join(cols.values())} FROM gaiadr4.{table} "
                f"WHERE source_id = {sid}" for table, cols in _EPOCH_TABLES.values()]
        # Both tables are queried concurrently in daemon threads; nothing partial is cached.
        rows = _all_ok(parallel_map(lambda q: tap_rows(TAP_URL, q, ctx.session), adql,
                                    self.timeout_s(ctx.config), name="gaia_epoch_stats"))
        return dict(zip(_EPOCH_TABLES, rows, strict=True))

    def parse(self, raw: Any, ctx: SourceContext) -> dict | None:
        if not isinstance(raw, dict):
            return None
        out = {}
        for key, out_key in (("rv", "rv"), ("spurious", "scan")):
            _, cols = _EPOCH_TABLES[key]
            row = next(iter(_dicts(raw.get(key))), None)
            out[out_key] = None if row is None else {k: _num(row.get(c)) for k, c in cols.items()}
        if out["rv"] is not None:
            out["rv"]["n"] = _count(raw["rv"][0].get("num_selected_rv"))
        return out if out["rv"] is not None or out["scan"] is not None else None


_EPOCH_RV_PRODUCT = "EPOCH_PARAMETERS_RVS_SINGLE"
# obs_time_rv is in Gaia time, BJD(TCB) - 2455197.5 d.
_EPOCH_RV_COLS = ["transit_id", "obs_time_rv", "radial_velocity", "radial_velocity_error",
                  "rv_validity_flag", "rv_invalid_reason"]


class GaiaEpochRv(Source):
    """The DR4 epoch radial velocities (single-star model), from the archive's DataLink service.

    Invalid epochs are kept and marked: Gaia sets rv_validity_flag false for low signal-to-noise
    transits (TIC 415768242: all 29, at expected S/N 1-2, spanning -940 to +1000 km/s).
    """
    name = "gaia_epoch_rv"
    group = "gaia"
    service = "Gaia DR4 (ESA DataLink)"
    catalog_version = "Gaia DR4"
    needs = ("gaia_dr4_id",)

    def query(self, ctx: SourceContext) -> dict:
        return {"release": "dr4", "source_id": ctx.identity.gaia_dr4_id,
                "product": _EPOCH_RV_PRODUCT}

    def fetch(self, ctx: SourceContext) -> Any:
        sid = _safe_id(ctx.identity.gaia_dr4_id)
        if sid is None:
            return []
        params = {"ID": f"Gaia DR4 {sid}", "RELEASE": "Gaia DR4",
                  "RETRIEVAL_TYPE": _EPOCH_RV_PRODUCT, "DATA_STRUCTURE": "DATAMODEL_STANDARD",
                  "FORMAT": "csv", "VALID_DATA": "false"}
        resp = ctx.session.get(DATALINK_URL, params=params, timeout=self.timeout_s(ctx.config))
        resp.raise_for_status()
        if "csv" not in resp.headers.get("Content-Type", "csv"):  # an HTML maintenance page
            raise ValueError(f"DataLink answered {resp.headers.get('Content-Type')}, not CSV")
        # A star without epoch RVs gets HTTP 200 and an empty body.
        return [{c: row.get(c) for c in _EPOCH_RV_COLS}
                for row in csv.DictReader(io.StringIO(resp.text))]

    def parse(self, raw: Any, ctx: SourceContext) -> dict | None:
        epochs = []
        for row in _dicts(raw):
            t, rv = _finite(row.get("obs_time_rv")), _finite(row.get("radial_velocity"))
            if t is None or rv is None:
                continue
            err = _finite(row.get("radial_velocity_error"))
            flag = row.get("rv_validity_flag")
            epochs.append({"t": t, "rv": rv, "err": err if err is not None and err > 0 else None,
                           "valid": flag is True or str(flag).strip().lower() == "true"})
        if not epochs:
            return None
        epochs.sort(key=lambda e: e["t"])
        return {"epochs": epochs, "n": len(epochs), "n_valid": sum(e["valid"] for e in epochs)}


def _finite(value: Any) -> float | None:
    """A finite float from a number or a numeric string (DataLink's CSV), else None."""
    if isinstance(value, str):
        try:
            value = float(value)
        except ValueError:
            return None
    number = _num(value)
    return number if number is not None and abs(number) != float("inf") else None
