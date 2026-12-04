# star-report

[![tests](https://github.com/shporer/star-report/actions/workflows/tests.yml/badge.svg)](https://github.com/shporer/star-report/actions/workflows/tests.yml)

Give it a star name, a catalog ID, or coordinates. It resolves the star, gathers catalog, archive,
light-curve and literature data from public services, and writes a self-contained HTML report, a
`data.json`, and a short terminal summary. An optional Claude-written overview and literature summary
sit on top of the data.

## What a report contains

- Identity: the resolved Gaia DR4, Gaia DR3, TIC and SIMBAD identifiers and the cross-match used.
  A warning says when one Gaia DR3 source is two sources in DR4.
- Parameters from Gaia DR4, Gaia DR3, the TIC and SIMBAD side by side, with disagreements and
  quality flags (RUWE per Gaia release, contamination) highlighted.
- Planets, TOIs and community TOIs (CTOIs): NASA Exoplanet Archive and ExoFOP.
- Companions: Gaia DR4 neighbors (at DR4's epoch, 2017.5); Gaia DR4 non-single-star orbits,
  astrometric accelerations, RV trends, resolved pairs, RVS orbits, companion masses and exoplanet
  candidates; WDS, SB9, and the El-Badry wide-binary catalog.
- Variability: Gaia DR4 variability classes, periods and flares, and a "Gaia DR4 variability"
  block with the photometric, RV and astrometric epoch statistics; VSX. Flags, with thresholds in
  `flags:`: RV scatter at least `gaia_rv_scatter_ratio_max` (3) times the errors over at least
  `gaia_rv_min_epochs` (10) epochs; a G-band or astrometric signal that follows Gaia's scan
  direction with significance above `gaia_scanangle_sig_max` (10), the mark of light from a close
  neighbor; a G-band period with false-alarm probability below `gaia_period_fap_max` (0.1%), which
  is also marked on the TESS periodogram with the Gaia class periods.
- Observation inventory: MAST, TESS sector pointing, ESO, Keck KOA, HARPS RV bank, APOGEE, LAMOST.
- Plots: color-magnitude diagram on a Gaia background, TESS light curve and periodogram, a
  phase-folded light curve when a period is significant (false-alarm probability < 0.1%) and recurs
  as the top peak in at least two sectors, a sky image with neighbors marked, and the Gaia DR4
  epoch RVs against time. The light-curve
  and folded plots fit their y-axis without isolated single-point outliers
  (`plots.isolated_outlier_sigma`) and say how many points fall outside; transits and eclipses
  always count.
- Literature: ADS records, with the most cited and most recent papers listed.
- Claude-written overview and literature summary (skipped with `--no-llm`).

## Install

Python 3.11 or newer.

```
git clone https://github.com/shporer/star-report.git
cd star-report
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
```

The `star-report` command is then at `.venv/bin/star-report`.

## Getting started

The catalogs and archives are public, so a report needs no account:

```
.venv/bin/star-report "HD 209458" --no-llm
```

Two optional pieces add the rest:

1. **Literature section:** a free NASA ADS API token, from
   [ADS settings](https://ui.adsabs.harvard.edu/user/settings/token), in the environment as
   `ADS_DEV_KEY`.
2. **Claude-written overview and literature summary:** your own Claude access, one of:
   - an Anthropic API key in `ANTHROPIC_API_KEY` (the default). Each report costs about
     $0.10-0.25, billed to your API account;
   - your own Claude Code login, with `llm.backend: claude-code` in a local `config.yaml` (see
     "Claude Code backend" below). No API key; the requests count against your Claude plan.

Without them the report still renders and states why those sections are missing.

## Credentials

Keys live in the environment only, never in files.

- `ADS_DEV_KEY`: needed for the literature section.
- The LLM sections need one of:
  - `ANTHROPIC_API_KEY`, or a profile from `ant auth login` (the default, `llm.backend: api`),
    billed to an Anthropic API organization;
  - a logged-in Claude Code with `llm.backend: claude-code`: no API key, and the requests count
    against your Claude plan's usage. See "Claude Code backend" below.

## Usage

```
star-report "HD 209458"
star-report "TIC 150428135" --no-llm
star-report --from-file targets.txt --no-open
```

`targets.txt` has one target per line; `#` starts a comment.

| Option | Effect |
|---|---|
| `TARGET ...` | star name, ID (`HD 209458`, `TIC 420814525`, `TOI-700`, `Gaia DR4 2723701068932330496`) or coordinates |
| `--from-file PATH` | read targets from a file |
| `--out DIR` | output directory (default: `output.dir`, `reports`) |
| `--no-llm` | skip the LLM-written sections |
| `--no-plots` | skip plots |
| `--no-pdf` | skip the PDF copy of the report |
| `--refresh` | ignore cached data and re-query (also regenerates the LLM text) |
| `--open` / `--no-open` | open the report in a browser (default: only for a single target) |
| `--config PATH` | config file to merge over the defaults |
| `-v`, `--verbose` | log one line per source |
| `--version` | print the version |

Typical timing: a cached rerun takes about 1 s. A cold run without the LLM takes about 40-80 s,
depending on service latency.

## Output layout

```
reports/<slug>/
  report.html    self-contained, open it directly
  report.pdf     the same report, printed by a headless Chrome, Chromium or Edge
  data.json      everything gathered, machine-readable
  plots/*.png
```

The PDF needs Chrome, Chromium or Edge; `output.pdf_browsers` lists where to look, and
`output.pdf_paper` sets letter or A4. Without a browser the HTML is still written, and the
terminal says why there is no PDF.

Raw query results are cached in `~/.cache/star-report` (`cache.dir`), with a per-service expiry.

## Configuration

Defaults are in `src/star_report/config.yaml`. To change something, create a `./config.yaml` (or pass
`--config PATH`) containing only the keys you change; it is deep-merged over the defaults. For example:

```yaml
llm:
  effort: medium
sources:
  enabled: {koa: false}
```

Everything tunable is there: enabled sources, search radii, VizieR catalog IDs, cache expiry, timeouts,
resolver tolerances, flag thresholds, plot settings, literature limits and the LLM settings.
A local `config.yaml` is git-ignored. Every timeout and `sources.max_workers` must be positive; an
invalid value is a configuration error (exit code 2).

## Mirrors and known service issues

- SIMBAD and VizieR: `servers.simbad` and `servers.vizier` list CDS first and the Harvard mirrors
  second. Once per run, each host in turn gets one small query (`servers.probes`), and the first
  that answers HTTP 200 with a VOTable within `servers.probe_timeout_s` (5 s) is used. The Harvard
  mirrors take over when CDS is unreachable, and also when it accepts connections but serves error
  pages, as on 2026-11-10. If no host answers, the first one is used.
- Sky image: CDS hips2fits when alasky is reachable; otherwise, or if hips2fits fails, the STScI DSS
  cutout service. If both fail, the report shows a Gaia-only neighbor chart.
- The Harvard VizieR mirror sometimes silently returns empty tables, and for the wide-binary catalog
  whether a row comes back can depend on the row limit. Empty results are rechecked after
  `cache.empty_expiry_days` (1 day), whatever their group's expiry. VizieR queries bypass
  astroquery's own cache, so that recheck and `--refresh` really ask VizieR again.
- ESA Gaia archive outages (on 2026-11-10 it rejected queries for hours with HTTP 503, "synchronous
  job rejected"). If the archive cannot confirm the Gaia DR3 ID that SIMBAD lists, the report keeps
  that ID, shows it as "Gaia DR3 … (from SIMBAD, unconfirmed)", and opens with one warning: what
  was kept, that the position is SIMBAD's (J2000), which identity checks did not run, and the
  archive's error. Sources keyed by the ID still run: the wide-binary catalog and APOGEE query
  VizieR, and the Gaia sources try the archive once and use results already in the cache. Without
  a Gaia DR3 row, the color-magnitude diagram places the star from the Gaia DR2 magnitudes and
  parallax in the TIC, drawn as an open star and labelled as such. Run the star again once the
  archive is back; `data.json` marks the ID with `identity.gaia_dr3_unconfirmed`. Gaia DR4 lives
  in the same archive: when the DR4 match cannot be made, the report keeps the DR3 identity, says
  DR4 could not be checked, and skips the DR4 sources.
- Gaia DR4 epoch RVs are plotted (`gaia_rv.png`) from the archive's DataLink service: epochs
  Gaia marks valid with their errors, invalid ones in grey within the plotted range
  (`plots.gaia_rv_range_pad`). A star whose epochs are all invalid gets a note instead (TIC
  415768242: 29 epochs, all invalid, -940 to +1000 km/s). DR4 light curves and astrometric time
  series are summarized from the statistics tables, not plotted. DataLink answers HTTP 500 to
  DR4 requests with `DATA_STRUCTURE=INDIVIDUAL` (deprecated); it needs `DATAMODEL_STANDARD`.
- ADS: the search API does not accept the `object:` field, so the name is first translated through
  ADS's `/v1/objects/query` endpoint and then searched with `doctype:(article OR eprint)`. If the
  translation fails, it searches for the exact phrase in abstracts. Each star gets two search
  requests: one sorted by citation count (up to `literature.max_records` records) for the most cited
  papers and the record count, and one sorted by date (`most_cited + most_recent` records) for the
  most recent papers.
- While CDS is down, ADS's own SIMBAD lookup fails too, so ADS matches papers by abstract text only
  and finds fewer. Those results stay cached for 7 days (`cache.expiry_days.ads`): after a CDS
  outage, rerun the affected stars with `--refresh`.
- KOA is queried through its public TAP service with pyvo (not pykoa).
- QLP time stamps: QLP's barycentric correction used a wrong observer position in Sectors 14, 15
  and 80, so those light curves are off by minutes (7-8 min for TIC 385180287 in Sector 14).
  star-report removes the error with the model from the AutoTTV project
  (`plots.qlp_time_corrections`; set a sector to `null` to leave it as delivered), labels the panel
  "time corrected" and says by how much in the plot note. QLP fixed the same kind of error for
  Sectors 74-79 in its v02 files, which MAST serves. SPOC and TESS-SPOC products are never changed.
- Timeouts: `sources.timeout_s` (30 s) by default, also for each lookup made while identifying the
  star; `sources.timeout_overrides` raises it per source.
  MAST is 90 s because its observation query can take about 45 s for stars in TESS's continuous
  viewing zone. Light-curve downloads use `plots.lightcurve_timeout_s` (120 s).
- The CMD background (50,000 Gaia DR3 stars within 100 pc) ships with the package in
  `src/star_report/data/cmd_background.csv.gz` (230 kB), so the diagram needs no network.
  `python scripts/make_cmd_background.py` rebuilds it from the Gaia archive; Gaia DR3 is a fixed
  release and the query is deterministic, so this is needed only if the query changes. It stays
  DR3 for now: the archive aborted the DR4 rebuild twice on 2026-12-03 (see `plots/cmd.py`).

## Claude Code backend (no API key)

With `llm.backend: claude-code`, the two LLM sections are written by Claude Code's print mode
(`claude -p`) on your Claude Code login, so no API key or API credit is needed. Setup:

1. Install Claude Code, then log in once from a terminal: `claude auth login`, choosing the account
   whose plan should be used. `claude-opus-5-5` needs Claude Code 2.1.280 or newer (`claude update`);
   an older version is refused with an error that names the version.
2. Put this in a local `config.yaml`:

   ```yaml
   llm:
     backend: claude-code
   ```

claude gets the report's own system prompt and output schema, and the configured model and effort.
It runs with no tools, settings, plugins or MCP servers, saves no session, and runs in an empty
temporary directory. Anthropic API credentials are kept from it: `ANTHROPIC_API_KEY` and
`ANTHROPIC_AUTH_TOKEN` are not passed, and `ant auth login` profiles are hidden. Without a login of
its own, claude would otherwise use such a profile and bill that API organization. When star-report
itself runs inside a Claude Code session, that session's own `CLAUDE*` and `ANTHROPIC_*` variables
are left out too.

`llm.claude_code.timeout_s` (600 s) limits each call; claude is stopped at the deadline.
`llm.claude_code.command` names the executable (default `claude`). A missing or logged-out Claude
Code, a usage limit or a timeout appears in the report as the reason the sections are missing.
Failures are not cached, so a later run fills them in. Each star is one large request (two if the
first answer cites a paper outside the list), so a long batch can reach the plan's usage limit
partway through.

## LLM cost

With the API backend, about $0.10-0.25 per report; the Claude Code backend counts against your
plan's usage instead. The model and effort are under `llm:` in the config (defaults:
`claude-opus-5-5`, `high`). For the API backend only, so are the token limit, the server-side
refusal fallback (on), the client's per-request timeout `llm.timeout_s` (300 s) and its retry count
`llm.max_retries` (1). The output is cached and never expires, so re-rendering is free;
`--refresh` regenerates it. The Claude Code backend has been run live; the API backend has not yet
been tested against the live API. Structured outputs (`output_config.format`) are sent without a
beta header. If your first API call fails with a `BadRequestError` about the output format (the
report shows it where the overview would be), please open an issue.

## Tests

```
.venv/bin/pytest            # offline; sockets are blocked
.venv/bin/pytest -m live    # real services; slow
```

Unit tests never touch the network; they run against recorded fixtures in `tests/fixtures/`. The live
suite (reference stars in `tests/reference_stars.yaml`) needs `ADS_DEV_KEY` and `ANTHROPIC_API_KEY`
set, and can fail when ESA Gaia, MAST or the VizieR mirror time out: re-run before debugging. The live
LLM tests (`test_llm_end_to_end` and `test_cold_run_time_with_llm`) skip when `ANTHROPIC_API_KEY` or
`ADS_DEV_KEY` isn't set; an `ant auth login` profile alone doesn't enable them.
`test_llm_end_to_end_claude_code` runs the writer through Claude Code instead; it skips unless
`ADS_DEV_KEY` is set and `claude auth status` reports a login.

Re-record fixtures from the live services:

```
python scripts/record_fixtures.py --source NAME [--star SLUG]
python scripts/record_fixtures.py --lookups [--star SLUG]
python scripts/record_fixtures.py --claude-code   # one writer reply via your Claude Code login
```

Rebuild the bundled CMD background (rarely needed; see "Mirrors and known service issues"):

```
python scripts/make_cmd_background.py [--timeout SECONDS]
```

## License

MIT; see [LICENSE](LICENSE). The data in each report come from the public services listed above;
cite them as their providers ask when you use the data.
