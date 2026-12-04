"""Layered configuration: packaged defaults, deep-merged with an optional override file."""

from __future__ import annotations

import os
from importlib.resources import files
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    NonNegativeInt,
    PositiveInt,
    ValidationError,
    field_validator,
)

# A timeout in seconds: positive and finite.
Seconds = Annotated[float, Field(gt=0, allow_inf_nan=False)]


class ConfigError(Exception):
    """Raised for YAML errors, unknown keys, bad types or values, and a missing explicit path."""


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OutputConfig(_Section):
    dir: Path
    open_single: bool
    pdf: bool
    pdf_paper: Literal["letter", "a4"]
    pdf_timeout_s: Seconds
    pdf_browsers: list[str]


# Hosts and probe paths go into https:// URLs as they are, so only plain names and paths are accepted.
Host = Annotated[str, Field(pattern=r"^[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?(?::[0-9]{1,5})?$")]
UrlPath = Annotated[str, Field(pattern=r"^/[A-Za-z0-9._~/-]*$")]


class ServerProbe(_Section):
    """One small GET per host; a host is used only if it answers 200 with one of content_types."""
    path: UrlPath
    params: dict[str, str | int]
    content_types: Annotated[list[str], Field(min_length=1)]


class ServerProbes(_Section):
    simbad: ServerProbe
    vizier: ServerProbe


class ServersConfig(_Section):
    simbad: list[Host]
    vizier: list[Host]
    probe_timeout_s: Seconds
    probes: ServerProbes


class CacheConfig(_Section):
    dir: Path
    empty_expiry_days: float
    expiry_days: dict[str, float | None]

    @field_validator("dir")
    @classmethod
    def _expand_home(cls, v: Path) -> Path:
        return v.expanduser()


class SourcesConfig(_Section):
    max_workers: PositiveInt  # 0 would leave run_sources waiting forever for a free slot
    timeout_s: Seconds
    timeout_overrides: dict[str, Seconds] = {}
    enabled: dict[str, bool]
    radius_arcsec: dict[str, float]
    vizier_catalogs: dict[str, str]
    koa_instruments: list[str]
    # Share of KOA's source timeout its instrument queries may use (0 < f < 1).
    koa_instrument_timeout_fraction: Annotated[float, Field(gt=0, lt=1, allow_inf_nan=False)]


class ResolveConfig(_Section):
    match_radius_arcsec: float
    coord_search_arcsec: float
    pair_radius_arcsec: float
    pair_max_delta_g: float
    max_mag_mismatch: float


class ParametersConfig(_Section):
    disagreement_sigma: float
    disagreement_fraction: float
    disagreement_absolute: dict[str, float]


class FlagsConfig(_Section):
    ruwe_max: float
    contamination_max: float
    gaia_rv_scatter_ratio_max: Annotated[float, Field(gt=0)]
    gaia_rv_min_epochs: Annotated[int, Field(ge=1)]
    gaia_scanangle_sig_max: Annotated[float, Field(gt=0)]
    gaia_period_fap_max: Annotated[float, Field(gt=0, lt=1)]


class PlotsConfig(_Section):
    enabled: bool
    max_sectors: int
    lightcurve_timeout_s: Seconds
    lightcurve_exclude_quality_bits: list[Annotated[int, Field(ge=0, le=31)]]
    lightcurve_detrended_columns: list[str]
    qlp_time_corrections: dict[Annotated[int, Field(ge=1)], Literal["s1415", "s7479"] | None]
    fold_max_period_d: Annotated[float, Field(gt=0)]
    fold_fap_max: Annotated[float, Field(gt=0, lt=1)]
    fold_period_tolerance: Annotated[float, Field(gt=0, lt=1)]
    fold_min_segments: Annotated[int, Field(ge=1)]
    isolated_outlier_sigma: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    cutout_arcmin: float
    sky_survey: str
    sky_fallback_survey: str
    neighbor_max_delta_g: float
    gaia_rv_range_pad: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    tess_pixel_arcsec: float
    cmd_background_rows: int
    cmd_background_timeout_s: Seconds
    periodogram_min_period_d: float
    periodogram_max_period_d: float
    period_merge_tolerance: float


class LiteratureConfig(_Section):
    max_records: int
    doctypes: list[str]
    most_cited: int
    most_recent: int


class ClaudeCodeConfig(_Section):
    command: Annotated[str, Field(min_length=1)]
    timeout_s: Seconds

    @field_validator("command")
    @classmethod
    def _expand_home(cls, v: str) -> str:
        return os.path.expanduser(v)


class LLMConfig(_Section):
    enabled: bool
    backend: Literal["api", "claude-code"]
    model: str
    effort: str
    max_tokens: int
    server_fallback: bool
    timeout_s: Seconds
    max_retries: NonNegativeInt
    claude_code: ClaudeCodeConfig


class Config(_Section):
    output: OutputConfig
    servers: ServersConfig
    cache: CacheConfig
    sources: SourcesConfig
    resolve: ResolveConfig
    parameters: ParametersConfig
    flags: FlagsConfig
    plots: PlotsConfig
    literature: LiteratureConfig
    llm: LLMConfig


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _read_yaml(text: str, origin: str) -> dict[str, Any]:
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"{origin}: invalid YAML: {' '.join(str(exc).split())}") from exc
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(f"{origin}: top level must be a mapping")
    return data


def load_config(path: Path | None = None, cwd: Path | None = None) -> Config:
    """Load defaults, then deep-merge `path`, else `<cwd>/config.yaml` if present."""
    defaults = _read_yaml(
        files("star_report").joinpath("config.yaml").read_text(encoding="utf-8"), "defaults"
    )
    if path is not None:
        source: Path | None = Path(path)
    else:
        local = (cwd if cwd is not None else Path.cwd()) / "config.yaml"
        source = local if local.exists() else None
    merged = defaults
    if source is not None:
        try:
            text = source.read_text(encoding="utf-8")
        except FileNotFoundError as exc:
            raise ConfigError(f"config file not found: {source}") from exc
        except OSError as exc:
            raise ConfigError(f"cannot read config file {source}: {exc}") from exc
        merged = _deep_merge(defaults, _read_yaml(text, str(source)))
    try:
        return Config.model_validate(merged)
    except ValidationError as exc:
        parts = [f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()]
        raise ConfigError("invalid configuration: " + "; ".join(parts)) from exc


def ads_token() -> str | None:
    """ADS_DEV_KEY from the environment; empty counts as unset."""
    return os.environ.get("ADS_DEV_KEY") or None
