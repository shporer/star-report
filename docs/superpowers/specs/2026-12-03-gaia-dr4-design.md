# Gaia DR4 as the main Gaia catalogue: design

- **Date:** 2026-12-03
- **Status:** Design approved in chat 2026-12-03 (option "Switch to DR4").
- **Owner:** Avi Shporer (MIT)

## Why

Gaia DR4 is public in the ESA archive's TAP service (`gaiadr4.*` tables). Compared with DR3 it has
about twice the time baseline, better astrometry, per-source RV variability statistics, tests for
signals that follow Gaia's scan direction, resolved-pair solutions and exoplanet candidates. For
the four stars checked on 2026-12-03 (TIC 385180287, 410355638, 133788692, 415768242) DR4 found:
the TESS period of TIC 385180287 in Gaia G (0.5531 d), an ECL best class for TIC 410355638, a
1.20 d rotation period for TIC 133788692, and, for TIC 415768242, a companion at 0.45″ (ΔG 3.3)
behind its DR3 RUWE of 2.26, with RV scatter 4.4 times the errors.

## Goals

- Gaia DR4 is the Gaia catalogue the report is built on: identity position, core parameters,
  neighbors, sky chart, CMD, non-single-star solutions and variability.
- The report says what DR4 knows about variability in photometry, RVs and astrometry, and when a
  signal follows Gaia's scan direction (a neighbor, not the star).
- DR3 stays where other services need it (SIMBAD, TIC, the wide-binary catalogue, APOGEE, the
  Exoplanet Archive) and as a comparison column in the parameter table.

## Non-goals

- No plots of DR4 epoch data. The DataLink service answers HTTP 500 (2026-12-03); a follow-up adds
  them once it works.
- No DR3/DR4 switch in config: one code path, DR4.
- No `nss_multiple_orbits`, crowded-field or galaxy/QSO tables.
- No new retries (rule 4). DR4 and DR3 come from the same archive, so an outage hits both.

## Identity (`resolve.py`, `models.py`, `coords.py`)

- `StarIdentity.gaia_dr4_id: str | None`. `Position.source` gains `"gaia_dr4"`, `resolved_via`
  gains `"gaia_dr4"`. DR4's reference epoch is 2017.5 (`ref_epoch`, checked 2026-12-03).
- The DR3 chain runs as now (SIMBAD's DR3 ID, the TIC's DR2 ID through `dr2_neighbourhood`, the
  positional fallback). Then the DR3 ID is converted with `gaiadr4.dr3_neighbourhood`
  (`WHERE dr3_source_id = …`): rows with `probable_match` true win, then the smallest
  `angular_distance` (mas). The chosen DR4 ID is looked up in `gaiadr4.gaia_source`.
- The identity position comes from the DR4 row when there is one, else from DR3, SIMBAD, TIC as now.
- New warning when `dr3_neighbourhood` lists DR4 sources besides the chosen one: DR3 merged them.
  Example (TIC 415768242): "Gaia DR3 2723701068931866752 is two sources in Gaia DR4: the target
  is DR4 2723701068932330496; DR4 2723701068932330368 lies 0.45″ away (ΔG 3.3)."
- Stars with no DR3 match: after the existing DR3 positional fallback fails, a DR4 cone at 2017.5
  with the same brightness check (`resolve.match_radius_arcsec`, `max_mag_mismatch`). A DR4 match
  is converted back to DR3 through `dr3_neighbourhood` (probable match only).
- New input form `Gaia DR4 <digits>`: DR4 lookup, DR3 through `dr3_neighbourhood`, then the chain
  as for a DR3 input. A name of last resort is "Gaia DR4 <id>".
- The close-pair warning (W2) uses the DR4 cone. W1 (TIC's DR2 vs SIMBAD's DR3) is unchanged.
- When the DR4 step fails with an archive error, the report keeps the DR3 identity and one warning
  says DR4 could not be checked; DR4 sources are skipped with "no Gaia DR4 ID". The unconfirmed-DR3
  outage path is unchanged.
- `coords.at_gaia_epoch` moves to 2017.5 (a `gaia_dr4` position is used as is); the DR3 epoch
  (2016.0) stays for the resolver's DR3 cone.
- Resolver lookups (`gaia_dr4_by_id`, `gaia_dr4_from_dr3`, `gaia_dr3_from_dr4`, `gaia_dr4_cone`)
  are cached in the `gaia` group and run through `call_with_timeout`, like the DR3 ones.

## Gaia sources (`sources/gaia.py`)

DR4 renamed many columns, so every table has its own column map. Source names are kept, so config,
templates and cache groups stay; each query dict names its release and tables, so cached DR3
payloads are never reused for DR4.

| Source | Tables | Notes |
|---|---|---|
| `gaia_core` (DR4) | `gaia_source` LEFT JOIN `all_source_flags`, `ap_xp`, `ap_rvs` | astrometry, RUWE, `astrometry_origin`, `unreliable_astrometry`, RV, `phot_variable_flag/best_class/score`, `non_single_star`, `sea_env_flag`, `has_epoch_photometry/astrometry/rv/rvs`; GSP-Phot, GSP-Spec and FLAME parameters with `_lower/_upper`; `distance_gspphot` |
| `gaia_core_dr3` (new) | today's DR3 core query | the comparison column; keeps Bailer-Jones distances and DR3 RUWE |
| `gaia_neighbors` (DR4) | `gaia_source` cone at 2017.5 | radius as now |
| `gaia_nss` (DR4) | `nss_two_body_orbit`, `nss_acceleration_astro`, `nss_non_linear_spectro`, `nss_resolved_pair`, `rvs_two_body_orbit`, `nss_masses`, `gaia_exoplanet_candidates` | `solution_type` replaces `nss_solution_type`; resolved pair keeps `separation` (mas), `separation_au`, `position_angle`, `source_id_secondary`, `parallax`; masses keep `m1`, `m2` with bounds |
| `gaia_vari` (DR4) | `vari_summary`, `vari_classifier_result`, class tables | `classifier_best_class_name/prob`; periods from `vari_eclipsing_binary.frequency`, `vari_long_period_variable.model_phot_frequency`, `vari_short_timescale.frequency`, `vari_rotation_modulation.best_rotation_period`, `vari_rrlyrae.pf`, `vari_cepheid.pf`, `vari_planetary_transit.transit_period`, `vari_compact_companion.period`; `vari_flaring_star.num_flares`; G statistics from the summary row (`num_selected_g_fov`, `std_dev_mag_g_fov`, `range_mag_g_fov`, `time_duration_g_fov`). `vari_ms_oscillator` no longer exists. |
| `gaia_epoch_stats` (new) | `vari_rad_vel_statistics`, `spurious_signal` | RV: `num_selected_rv`, `std_dev_rv`, `std_dev_over_rms_err_rv`, `range_rv`, `time_duration_rv`, `outlier_median_rv`. Scan tests: `phot_g_freq`, `phot_g_freq_fap` (log10), `phot_g_freq_sde`, `phot_g_scanangle_sig24`, `astro_circ_freq`, `astro_circ_freq_fap` (log10), `astro_scanangle_sig35` |

Multi-table sources query concurrently with `parallel_map` and cache nothing partial (`_all_ok`),
as now. DR4 `gaia_source` has no `rv_chisq_pvalue`, and `rv_renormalised_gof` was empty for three
of the four stars, so RV variability uses `vari_rad_vel_statistics`.

`physical_flags` of `nss_resolved_pair` is an undocumented boolean array, so the report does not
call a pair bound; it names the solution type and says DR4 fitted both with one parallax.

## Checks and flags (`derive.py`, thresholds in `config.yaml`)

All Gaia flags name their release.

- RUWE above `flags.ruwe_max`, per release ("Gaia DR4 RUWE …", "Gaia DR3 RUWE …"). When DR4 has no
  RUWE, the companion section says why (`astrometry_origin`, for example `gaia_source_environment`).
- DR4 `phot_variable_flag` VARIABLE, with best class and score when given.
- DR4 `non_single_star` > 0; NSS solutions as now, plus: resolved pair (secondary ID, separation in
  arcsec and au, position angle, ΔG from the neighbor cone, solution type); RVS orbit (the table
  has no solution type, so it is not called SB2);
  exoplanet candidate (`gaia_candidate_id`, `solution_type`, `known_system`).
- RV variability: `std_dev_over_rms_err_rv` ≥ `flags.gaia_rv_scatter_ratio_max` (3) with
  `num_selected_rv` ≥ `flags.gaia_rv_min_epochs` (10). Text gives the ratio, epochs, scatter and
  range. TIC 415768242 (4.4, 16 epochs) is flagged; TIC 133788692 (1.8) is not.
- Scan direction: `phot_g_scanangle_sig24` or `astro_scanangle_sig35` > `flags.gaia_scanangle_sig_max`
  (5): "Gaia DR4 G-band variation follows the scan direction (significance 23): likely light from
  a close neighbor". The three single stars score 1.7-3.6, the pair 23 and 16; the threshold rests
  on these four stars.
- G-band period: `phot_g_freq` when 10^`phot_g_freq_fap` < `flags.gaia_period_fap_max` (0.001) and
  the photometric scan test passes. Class periods as now, labelled DR4.

## Plots

- Periodogram marks and the fold note: the passing G-band period and the class periods join the
  known planet and TOI periods ("Gaia DR4 G", "Gaia DR4 rotation_modulation"), so the fold note says
  when TESS and Gaia agree.
- CMD: the bundled background is rebuilt from `gaiadr4.gaia_source` with the same cuts
  (`scripts/make_cmd_background.py`). The target comes from the DR4 row, else the DR3 row, else TIC.
- Sky chart: DR4 neighbors at epoch 2017.5.

## Report, terminal, overview

- IDs: "Gaia DR4 …" first, then "Gaia DR3 …". Parameter table columns: Gaia DR4, Gaia DR3, TIC,
  SIMBAD; the disagreement test covers every pair, DR3 vs DR4 included.
- Companions section: resolved pair, RVS orbit, masses, exoplanet candidate. A "Gaia DR4
  variability" block: photometry (flag, class, G statistics, G-band period, scan test), RVs (the
  statistics), astrometry (RUWE or why none, scan test, circular-orbit periodogram peak).
- Inventory: which DR4 epoch data exist (`has_epoch_*`).
- Terminal: Gaia DR4 ID line and the new flags.
- Writer: `identifiers` gains "Gaia DR4"; the flags carry the new findings. The fact sheet changes
  for every star, so every overview is regenerated once (about $0.10-0.25 each).

## Config

```yaml
sources.enabled: {gaia_core_dr3: true, gaia_epoch_stats: true}   # added to the existing map
flags:
  gaia_rv_scatter_ratio_max: 3
  gaia_rv_min_epochs: 10
  gaia_scanangle_sig_max: 5
  gaia_period_fap_max: 0.001
```

## Testing

- Fixtures recorded with `scripts/record_fixtures.py` for the existing reference stars plus two new
  ones, TIC 415768242 (split, resolved pair, RV and scan flags) and TIC 133788692 (rotation), for
  every DR4 source and resolver lookup. The other two stars are checked in the final rerun.
- A DR3 source with no `probable_match` row in `dr3_neighbourhood` gets no DR4 ID; a warning names
  the nearest DR4 source.
- Parser tests per source, including malformed payloads (missing tables, non-numeric values, empty
  rows, a DR4 row without RUWE).
- Resolver tests: probable match chosen over a closer non-match, the split warning, DR4 failure
  keeping DR3, no-DR3 star found by the DR4 cone, `Gaia DR4 <id>` input.
- Flag tests at, below and above each threshold.
- `tests/reference_stars.yaml` gains DR4 IDs; the live suite checks them.

## Docs

README (DR4 in the data list, the new flags), CLAUDE.md (identity chain, DR4 epoch, the column
renames, DataLink status).
