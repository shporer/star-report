# star-report

CLI that takes a star name, ID or coordinates, gathers catalog, archive, light-curve and literature
data, and writes an HTML report, `data.json` and a terminal summary, with an optional Claude-written
overview. Built for Avi Shporer (MIT, observational exoplanet science) and colleagues; target stars
are mostly TESS host stars and candidates. See README.md for user-facing docs.

## Project layout

```
star-report/
├── CLAUDE.md, README.md
├── pyproject.toml
├── src/star_report/
│   ├── cli.py            Argument parsing, target loop.
│   ├── pipeline.py       Resolve -> run sources -> derive -> plots -> LLM -> render.
│   ├── config.py         Loads config.yaml (packaged defaults + local override, deep-merged).
│   ├── config.yaml       Packaged defaults. All tunables.
│   ├── cache.py          Per-group expiry cache (~/.cache/star-report).
│   ├── models.py         Data classes.
│   ├── coords.py, resolve.py   Target parsing and cross-matching to Gaia DR3 / DR4 / TIC.
│   ├── derive.py         Parameter comparison, disagreement and quality flags.
│   ├── writer.py         Claude-written overview and literature summary.
│   ├── sources/          One module per service, plus base.py and registry.py.
│   ├── plots/            cmd, lightcurve, sky, gaia_rv.
│   ├── data/             cmd_background.csv.gz (the bundled CMD background).
│   └── render/           html.py, pdf.py, terminal.py, templates/ (Jinja partials).
├── scripts/record_fixtures.py   Records live payloads into tests/fixtures/.
├── scripts/make_cmd_background.py   Rebuilds the bundled CMD background from Gaia.
├── tests/                Offline tests, fixtures/, reference_stars.yaml, test_live.py.
├── reports/              Output (git-ignored).
└── config.yaml           Optional local override (git-ignored).
```

## Key commands

- `.venv/bin/star-report "HD 209458"`: full report. Add `--no-llm`, `--no-plots`, `--refresh`, `-v`.
- `.venv/bin/star-report --from-file targets.txt --no-open`: batch.
- `.venv/bin/pytest -q`: offline suite (sockets blocked). GitHub Actions runs it on Python 3.11 and
  3.13 for pushes to `main` and for pull requests (`.github/workflows/tests.yml`).
- `.venv/bin/pytest -m live`: real services; slow; needs `ADS_DEV_KEY` and `ANTHROPIC_API_KEY`.
  Timeouts from Gaia, MAST or the VizieR mirror are transient: re-run first. When ESA's Gaia TAP is
  overloaded it rejects synchronous queries with HTTP 503 ("Server overloaded: synchronous job
  rejected due to maximum number of synchronous queued jobs (150) reached"), and connections time
  out or drop; single queries are hit too (2026-11-10, 17:07-17:50 UTC and 20:10-22:00). Our
  User-Agent and our few concurrent queries were not the cause. Wait before re-running.
- `python scripts/record_fixtures.py --source NAME [--star SLUG]` or `--lookups`: re-record fixtures.
  `--claude-code` records one `claude -p` writer reply.
- `python scripts/make_cmd_background.py [--timeout S]`: rebuild the bundled CMD background.

## Configuration

All tuning lives in `src/star_report/config.yaml`. Never hardcode radii, timeouts, thresholds, catalog
IDs, model names or expiry in Python. A local `./config.yaml` or `--config` file holds only changed
keys and is deep-merged over the defaults.

## Behavioral rules

1. **Tunables only in config.yaml.**
2. **Secrets only in the environment**: `ADS_DEV_KEY`, `ANTHROPIC_API_KEY`. Never in code, config,
   fixtures, logs or docs.
3. **Unit tests never touch the network.** Record fixtures with `scripts/record_fixtures.py` and
   test parsers against them, including malformed payloads.
4. **Respect services.** No query loops; honor ADS rate-limit headers; use the cache. Don't add
   retries that hammer a service that is down.
5. **Never commit** `reports/`, a local `config.yaml`, `.DS_Store` or `.superpowers/`.
6. **Python 3.11 compatibility**: no 3.12-only syntax (e.g. nested-quote f-strings).
7. **Coerce every value interpolated into ADQL or a URL**, and make parsers tolerate malformed payloads.
8. **Network work that can hang runs in a daemon thread**, never in a ThreadPoolExecutor the
   interpreter joins at exit. This applies inside sources too: run concurrent queries with
   `sources.base.parallel_map`, and a single slow call with `call_with_timeout`.
9. **The LLM writer must never crash the report.** Failures degrade to a stated reason in the report.

## Adding a source

1. A `Source` subclass in `sources/` (fetch, parse, query, name, group, service).
2. Register it in `registry.build_sources`, in report order.
3. Record fixtures, then write parser tests against them (include malformed shapes).
4. Add a template partial, or extend one, and a terminal line if needed.
5. Add `sources.enabled.<name>` to `config.yaml` (plus a radius, catalog ID, timeout override or
   cache group if needed).

## When the user asks to change behavior

- Radii, timeouts, enabled sources, cache expiry, thresholds, plot settings, literature limits:
  edit `config.yaml`.
- LLM backend, model, effort or token limit: `llm:` in `config.yaml`. Prompt and output handling:
  `writer.py`.
- Server mirrors: `servers:` in `config.yaml`.
- New data product: add a source (above). New report section: a template partial in `render/templates/`.
- Changing flag or disagreement logic: `derive.py`, with thresholds from config.

## Things to remember

- CDS hosts (SIMBAD, VizieR, alasky) were unreachable on 2026-11-09; on 2026-11-10 they accepted TCP
  connections but answered SIMBAD TAP and VizieR queries with 404 "Page unavailable" pages. Config
  lists the Harvard mirrors second, and `pick_server` uses the first host whose small HTTP probe
  (`servers.probes`) answers 200 with a VOTable, so both kinds of outage fall back to Harvard. The
  sky image still checks alasky by TCP (`is_reachable`) and falls back from hips2fits to STScI DSS,
  then to a Gaia-only neighbor chart.
- The Harvard VizieR mirror can silently return empty tables, and the wide-binary catalog depends on
  row_limit. Empty results are rechecked after `cache.empty_expiry_days`. Every VizieR query passes
  `cache=False`: astroquery caches by default for 7 days, which defeated that recheck and
  `--refresh` until 2026-11-11 (TOI-700's VSX entry read "no data found").
- Resolver lookups run through `call_with_timeout` (`sources.timeout_s`): astroquery's MAST catalog
  client sets no socket timeout, so a silent server would otherwise hang identification.
- Gaia archive outages. When `gaia_by_id` fails (not "no such source") for the DR3 ID SIMBAD lists,
  the resolver keeps it with `StarIdentity.gaia_dr3_unconfirmed`, and one warning built by
  `_gaia_outage_warning` replaces the generic W6 for Gaia (kept ID, position source, checks not
  run, archive error). The ID is labelled "(from SIMBAD, unconfirmed)" by `derive.gaia_dr3_label`
  and left out of the writer's identifiers. The neighbor cone and the sky-chart target use
  `coords.at_gaia_epoch`, so a SIMBAD J2000 position is moved to 2017.5 (a Gaia DR4 one is used
  as is, keeping cache keys). The CMD places the target from the DR4 row, else the DR3 row, else
  `cmd.tic_point` (TIC `gaiabp`, `gaiarp`, `GAIAmag`, `plx`, only with `PARflag == "gaia2"`).
  The tic source's cache key includes a hash of `tic.COLUMNS`.
- TESS light curves are downloaded with lightkurve's default quality mask plus
  `plots.lightcurve_exclude_quality_bits` (bit 30, QLP's own exclusion flag); Kepler and K2 keep
  the default. lightkurve's default keeps QLP bit 30, which let stray-light spikes up to 2470x the
  median through (TIC 133788692 Sector 81). No sigma clipping: it would cut transits and flares.
  QLP light curves use QLP's detrended flux (`plots.lightcurve_detrended_columns`: `kspsap_flux`
  or `det_flux`, by file version); SPOC keeps PDCSAP. The folded plot (`fold.png`, from
  `lightcurve.detect_fold`) needs the top Lomb-Scargle peak below `plots.fold_max_period_d` to have
  Baluev FAP < `fold_fap_max` in all data AND to be the top peak (same period within
  `fold_period_tolerance`, FAP below the threshold) in at least `fold_min_segments` and half of the
  segments (sectors, or a single sector's two orbits). The Baluev FAP alone passed for TIC 133788692's
  systematics (FAP ~1e-27); the cross-sector test rejects them (1 of 2) and keeps TOI-1091 (6 of 6).
  A plotter may return a third item, extra plots {name: (path, note)}, placed after its own.
  The light-curve and folded plots fit their y-axis without isolated outliers
  (`lightcurve.isolated_outliers`: one point apart from both neighbors, same side, by more than
  `plots.isolated_outlier_sigma` robust sigmas of the point-to-point differences); runs of two or
  more points always count, and a note gives the number outside. TIC 385180287 Sector 40 has
  points at 0.25 and 0.42 that squashed its fold. The data themselves are never clipped.
- CTOIs come only from ExoFOP (`derive.ctoi_entries`): a flag after the TOIs, the terminal
  "Planets" line, and `ctois` in the writer's fact sheet. That key is added only when a star has
  CTOIs, so other stars' fact sheets, and their cached LLM text, are unchanged. Before 2026-11-27
  the overview of CTOI TIC 410355638.01 said "no planets, TOIs or KOIs".
- Since 2026-12-03 Gaia DR4 is the main Gaia catalog; `gaia_core_dr3` keeps DR3 as the comparison
  column (Bailer-Jones distances, DR3 RUWE) and DR3 IDs stay where other services need them. The
  resolver finds DR3 first (SIMBAD, the TIC's DR2 ID, the cone), then DR4 through
  `gaiadr4.dr3_neighbourhood`, probable matches only; a DR3 source with more DR4 rows gets the
  split warning (TIC 415768242: a 0.45″ pair). Without a DR3 match, a DR4 cone at 2017.5. DR4's
  epoch is 2017.5, and DR4 renamed many columns (`solution_type`, `classifier_best_class_name`,
  `model_phot_frequency`, `has_epoch_rvs` is a short, not a boolean), so each table has its own
  column map. DR4 `gaia_source` has no `rv_chisq_pvalue` and `rv_renormalised_gof` was empty for
  three of the four stars checked, so RV variability uses `vari_rad_vel_statistics`.
  `flags.gaia_scanangle_sig_max` is 10, not 5: it rests on five stars (the pair scores 23 and 16,
  single stars 1.5-3.8, Barnard's star 6.1 with no neighbor). DataLink (DR4 epoch data) answers
  HTTP 500 to `DATA_STRUCTURE=INDIVIDUAL`, deprecated for DR4; `DATAMODEL_STANDARD` works. On
  2026-12-03 that 500 was mistaken for an outage. The `gaia_epoch_rv` source fetches
  `EPOCH_PARAMETERS_RVS_SINGLE` (HTTP 200 with an empty body means no epoch RVs) and
  `plots/gaia_rv.py` draws valid epochs, invalid ones grey only within the plotted range.
- On 2026-11-25 the Gaia archive was offline for DR4 preparation: every endpoint, TAP included,
  answered HTTP 200 with an HTML maintenance page, which pyvo reports as "DALFormatError:
  ValueError: 1:0: syntax error". Nothing is cached from such answers; rerun after the archive returns.
- QLP time stamps in Sectors 14, 15 and 80 carry errors from QLP's barycentric correction (wrong
  observer position; minutes). `plots/qlp_time.py` is a port of AutoTTV's `qlp_time_fix.error_s`
  (identical to 0.0 s on 100 random stars and times); `fetch_lightcurves` applies it to QLP
  products of the sectors in `plots.qlp_time_corrections` and appends ", time corrected" to the
  label. QLP's v02 files for Sectors 74-79 are already fixed and MAST serves v02 (checked
  2026-11-27); Sector 80 is v01. AutoTTV's per-star row (TIC 272829240, Sector 85 orbit 2) is not
  ported.
- ADS search rejects `object:`. The name is translated via `/v1/objects/query` first, with an
  abstract-phrase fallback.
- KOA goes through its TAP service with pyvo, not pykoa. Each instrument is its own cache entry
  (`KeckKoa.cached_fetch`, keyed `{ra, dec, radius, instrument}`), and a failed instrument writes
  none, so the next run asks KOA only for that instrument. On 2026-11-27 nirc2 and mosfire failed
  for TOI-1091 with a Keck-side "ORA-00955: name is already used by an existing object", and the
  old single entry cached that partial answer for 7 days. The report, the source list, the
  terminal data line and the overview's fact sheet name the instruments not checked. The
  instruments get `sources.koa_instrument_timeout_fraction` of KOA's timeout, so a hung one is
  "not checked" instead of turning all of KOA into "timed out". If it answers later, that answer
  is cached.
- MAST needs a 90 s timeout for TESS continuous viewing zone stars (`sources.timeout_overrides`).
- LLM backends: `llm.backend: api` (Anthropic SDK) or `claude-code` (`claude -p` on the user's
  Claude Code login, no API key). The claude-code path never passes `ANTHROPIC_API_KEY` or
  `ANTHROPIC_AUTH_TOKEN`, and it points `ANTHROPIC_CONFIG_DIR` at an empty directory (dropping
  `ANTHROPIC_PROFILE`): without its own login, claude falls back to an `ant auth login` profile and
  bills that API org. Inside a Claude Code session it also drops every `CLAUDE*`/`ANTHROPIC_*`
  variable (`CLAUDE_CONFIG_DIR` excepted): the desktop app's session variables make a nested
  claude fail to authenticate. `--bare` is not an option, because it never reads the OAuth login.
  Inside a session, `claude auth status` reports the host session's account, not the CLI's own
  login; check it with those variables stripped.
- The writer first ran live on 2026-11-10, through the Claude Code backend. Prompt v1's text was
  accurate but too long (a 10-sentence overview, 4 literature paragraphs with Markdown headings that
  the HTML printed literally). Prompt v4 adds plain-text, length and source-naming rules; HD 209458
  then came out at 5 sentences and 3 paragraphs, every claim backed by its abstract. The model
  groups citations as `[A, B]` or `[A; B]`: `models.CITATION_RE` covers those in the citation check
  and the links. The API path has not been run live yet. Claude Code needs 2.1.280
  or newer for `claude-opus-5-5`. LLM output is cached forever; `--refresh` regenerates.
- Cost is about $0.10-0.25 per report with the default model and effort.
- The PDF (`render/pdf.py`) is the HTML's print version (`render_html(for_print=True)`: sections
  expanded, `@page` size from `output.pdf_paper`), printed by the first browser in
  `output.pdf_browsers` with `--headless=new` and a throwaway `--user-data-dir`, in its own
  process group so a timeout kills its helpers too. A failed print removes any older
  report.pdf. Tests never start a real browser: a conftest fixture makes `find_browser` find
  none unless a test is marked `pdf_browser` (tests/test_pdf.py uses a fake browser script).
- The CMD background (50k Gaia stars) ships in `src/star_report/data/cmd_background.csv.gz`, so
  the CMD makes no network call. Until 2026-11-11 it was downloaded on first use, which timed out
  for new users while the Gaia archive was slow. Rebuild it with `scripts/make_cmd_background.py`
  (deterministic: the 2026-11-11 rebuild matched the earlier download row for row). It is still
  Gaia DR3: the DR4 rebuild's async job was aborted by the archive twice on
  2026-12-03 (the DR3 query too). The module docstring of `plots/cmd.py` lists what to switch.
