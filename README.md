# TTC Delay Pipeline

![CI](https://github.com/mtsany/ttc-delay-pipeline/actions/workflows/ci.yml/badge.svg)

A batch data pipeline for the TTC's public subway delay records (2014 to today,
published monthly by the City of Toronto). It downloads the raw files, keeps
every version, loads them into a warehouse, and models them for analysis.

**Status:** All stages are done. The pipeline runs daily in Airflow, and a weekly
job keeps BigQuery and the dashboard up to date.

**[Station map →](https://mtsany.github.io/ttc-delay-pipeline/)** · **[Dashboard (Looker Studio) →](https://lookerstudio.google.com/reporting/ca8dfb83-2fce-4714-a34c-c82ec26113e9)**

| Stage | What | Status |
|---|---|---|
| 1 | Extract: download raw files from the City's portal, with no duplicate downloads | ✅ |
| 2 | Load: raw files → DuckDB, with no duplicate loads | ✅ |
| 3 | Transform: dbt staging + star schema + data tests | ✅ |
| 4 | Enrich: daily Toronto weather (Open-Meteo) | ✅ |
| 5a | CI: GitHub Actions runs lint, tests and a dbt parse on every push | ✅ |
| 5b | Orchestrate: Airflow 3.4 in Docker, daily schedule | ✅ |
| 6a | Cloud: the same dbt models run on BigQuery (free sandbox) | ✅ |
| 6b | Dashboard: Looker Studio on BigQuery, refreshed weekly by Airflow | ✅ |
| 7 | Station map: interactive web map of delays by station (MapLibre, GitHub Pages) | ✅ |

## Quick start

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run ttc-extract-subway   # download new/changed files  -> data/raw/subway/<date>/
uv run ttc-extract-weather  # daily weather, by year       -> data/raw/weather/<date>/
uv run ttc-load-subway      # load into DuckDB             -> data/warehouse/ttc.duckdb
uv run ttc-load-weather
cd dbt
uv run dbt build            # seeds, models and data tests
cd ..
uv run pytest
```

The first run downloads about 10 files into `data/raw/subway/<today>/`. Runs
after that download only what changed on the portal.

## How extraction works

```
City CKAN API (package_show)
        │  list of resources
        ▼
select data files ── skip readme, code lookup, JSON/XML copies, datastore dumps
        │
        ▼
compare with _manifest.json ── same last_modified? → skip (no download)
        │  new or changed
        ▼
download → data/raw/subway/<run date>/<file>   (via .part file, renamed at end)
        │
        ▼
same SHA-256 as before? → discard copy, update date only
otherwise              → keep file, record in manifest
```

### Design decisions

- **Find links through the API.** The City changes download links when it republishes a file, so links are never hard-coded.
- **Never overwrite raw data.** The since-2025 file is replaced in full every month. Keeping each version in a dated folder means any load can be rerun or audited later.
- **Two-step change detection.** The portal's `last_modified` date avoids downloading unchanged files. A content hash catches files whose date changed while the bytes didn't.
- **Crash-safe writes.** Downloads go to `.part` files and the manifest is written via a temp file, so an interrupted run never leaves a file that looks complete.
- **Offline tests.** Tests use a saved API response (`tests/fixtures/`) and a fake HTTP session, so they are fast and don't depend on the portal being up.

## How loading works

`raw.subway_delays` holds every row from every downloaded file version
(273,049 rows as of Dec 2026, covering Jan 2014 to Oct 2026), with these
columns:

- The 10 source columns, **all stored as text**. Casting happens in dbt
  staging, so one bad value can never break the load; it gets caught by a
  test instead.
- Metadata: `_source_file`, `_source_name`, `_downloaded_on` (the download
  date), `_sheet`, `_row_number` and `_loaded_at`. Every row can be traced
  back to its file and row.

`raw.load_log` records each file's hash. Files already loaded are skipped,
and each file loads in a single transaction, so a crash never leaves half a
file behind. Every version of the since-2025 file is kept; staging selects
the latest one.

## How transformation works (dbt)

```
raw.subway_delays (text, all versions)
        │
        ▼
staging.stg_subway_delays   latest version of each file → drop 269 exact duplicates
        │                   → cast types → standardize line / bound / station
        ▼
marts.fct_subway_delays ── dim_date
  (1 row per incident)  ── dim_station
                        ── dim_line         (seed)
                        ── dim_delay_code   (seed + codes seen in data)
                        ── dim_weather      (joined on date)

marts.agg_daily_delays    one row per day: incidents, delay minutes, weather
```

- **Line** is free text with ~120 spellings ("YU / BD", "B/D", bus routes
  typed by mistake). The `line_code` macro maps them to 1/2/3/4, MULTI,
  OTHER or UNKNOWN.
- **Delay codes** missing from the TTC's published list (~4% of incidents)
  are kept and flagged (`is_in_ttc_code_list`), not dropped.
- **Tests**: unique and not-null keys, relationships from the fact table to
  every dimension, valid values for direction and line, non-negative
  minutes, no missing months, plus warning-level checks on unknown codes and
  on the source's weekday column.

## Weather (Stage 4)

`ttc-extract-weather` requests one calendar year at a time from the
Open-Meteo historical archive for downtown Toronto and saves the JSON
unchanged. Finished years are downloaded once. The current year is
downloaded again only when newer days exist (the archive runs about 5 days
behind). `dim_weather` sorts each day into Heavy snow / Snow / Heavy rain /
Rain / Dry, using thresholds documented in the model. `agg_daily_delays` keeps
days with zero incidents, so per-day averages by weather type are fair.

## Orchestration (Airflow)

```
extract_subway ─┐
                ├─> load_subway ─> load_weather ─> dbt_build      daily at 7:00 Toronto time
extract_weather ┘

plan ─> publish ─> dbt_build_bigquery                              Sundays at 8:00
```

```bash
cd airflow
docker compose up -d --build   # first start ~5 min; then http://localhost:8080 (airflow / airflow)
docker compose down            # stop
```

In the UI, unpause `ttc_delay_pipeline` (new DAGs start paused), then press
▶ to trigger a run. Do the same for `ttc_bigquery_weekly` once the login
below is set up.

- **Trimmed official setup.** Based on Airflow 3.4.0's docker-compose, using
  LocalExecutor instead of Celery: 5 containers instead of 8, which suits one
  laptop. For local use only, not production.
- **Separate Python environment.** The pipeline's packages (pandas, DuckDB,
  dbt) are installed from `uv.lock` into their own virtual environment inside
  the image, so dbt's and Airflow's dependency pins never clash. The repo is
  mounted into the container, so code changes need no rebuild; a rebuild is
  only needed when `uv.lock` changes.
- **Daily is cheap.** Every step is idempotent, so a run with nothing new
  finishes in seconds.
- **Sequential loads.** The two extract tasks run in parallel; the loads
  run one at a time because DuckDB allows a single writer.
- **No retry on `dbt_build`.** A failed data test means bad data, which a
  retry won't fix. The run fails visibly instead.

### Weekly BigQuery job

`ttc_bigquery_weekly` copies the raw tables to BigQuery and rebuilds the dbt
models there, which the dashboard reads. Its first task, `plan`
(`ttc-plan-bigquery`), decides how much work is needed:

| Plan | When | What runs |
|---|---|---|
| `skip` | no new data, nothing expires within 14 days | nothing (tasks show as skipped) |
| `update` | new raw data since the last upload | upload changed tables, `dbt build` |
| `full` | a table is missing or expires within 14 days | delete and recreate every table (`--recreate`, `--full-refresh`) |

The `full` plan exists because sandbox tables are deleted 60 days after they
are *created*: replacing a table's rows doesn't reset that clock, but
recreating it does. So the dashboard never goes blank, even in months with
no new data.

**Login.** The containers use your own Google login, mounted read-only:

```bash
gcloud auth application-default login                       # once, on your machine
gcloud auth application-default set-quota-project ttc-delay-pipeline
cd airflow && docker compose up -d                           # picks up the new mount
```

On Windows the credentials file is in `%APPDATA%\gcloud`, which
`docker-compose.yaml` mounts by default. On macOS/Linux, set
`GCLOUD_CONFIG_DIR=~/.config/gcloud` first. No key file is created or committed.

## BigQuery (Stage 6)

The dbt project runs on two engines: DuckDB on the laptop (default) and
Google BigQuery in the cloud.

```bash
gcloud auth application-default login   # one-time login, no key files
uv run ttc-publish-bigquery              # copy raw tables -> BigQuery dataset `raw`
cd dbt
uv run dbt build --target bigquery       # build staging / marts / seeds in BigQuery
```

- **Same models, two engines.** The few SQL functions that differ between
  DuckDB and BigQuery (regex, date parsing, date spine, hashing) live in
  `dbt/macros/cross_db.sql`. Each macro writes the right SQL for the current
  target, so the models themselves contain no engine-specific code.
- **Built for the free sandbox.** No credit card is needed. Uploads are
  batch load jobs that replace whole tables (free, and no INSERT/UPDATE/DELETE,
  which the sandbox doesn't allow).
- **Saving storage.** The sandbox's storage cap is lifetime, and deleting data
  doesn't free it up. So each table stores a fingerprint (row count + last
  load time), and an unchanged table is never uploaded again.
- **Only the newest version of each file is uploaded.** Locally, raw keeps
  every monthly version of the since-2025 file for audit. The models only use
  the newest one, so only that goes to BigQuery.
- **Expiry.** Sandbox tables expire 60 days after they are created. The weekly
  Airflow job recreates them before that happens (see above).

## Station map (Stage 7)

An interactive map for finding the most problematic stations, built for
someone in TTC operations: [mtsany.github.io/ttc-delay-pipeline](https://mtsany.github.io/ttc-delay-pipeline/).

- **On the map:** every station as a circle. Size shows the chosen measure
  (delay minutes, incidents, or minutes per delay) and colour shows its rank.
- **Filters:** year range, line, and cause group (the TTC's own categories from
  the delay code's first letter: customers & other, security, infrastructure,
  train equipment, operations).
- **Ranking:** the 12 worst stations for the current filters.
- **Station panel:** monthly trend, delays by hour of day, cause mix, top 5 causes.
- **Shareable views:** the filters live in the URL, e.g. `#m=per&from=2024&station=Kennedy`.

```
fct_subway_delays ─> agg_station_month / _hour / _cause   (dbt)
                  ─> ttc-export-web ─> web/data/*.json    (about 230 KB gzipped)
                  ─> web/ (static page) ─> GitHub Pages   (on push)
```

- **No server.** The export step pre-aggregates everything into arrays
  aligned by month, cause group and year, so the browser can total any
  filter combination instantly. The site is plain files, free to host.
- **Station locations** come from the TTC's GTFS schedule feed
  (`ttc-extract-gtfs`, then `ttc-build-station-locations`), matched to the
  75 official names with the same alias table as the delay data. Line 3
  closed in 2023 and is no longer in the feed, so its five stations use
  fixed coordinates (noted in the code).
- **MapLibre GL JS** with CARTO's dark basemap: vector tiles drawn on the GPU.

To refresh the map's data after new delays come in:

```bash
cd dbt && uv run dbt build && cd ..
uv run ttc-export-web            # rewrites web/data/
git add web/data && git commit -m "Refresh station map data" && git push
```

To preview locally: `cd web && uv run python -m http.server 8000`, then open
http://localhost:8000.

## First findings (Jan 2014 – Oct 2026)

| Day type | Days | Avg incidents/day | Avg delay minutes/day |
|---|---|---|---|
| Heavy snow (≥ 5 cm) | 61 | 66.3 | **285.7** |
| Snow | 329 | 62.9 | 169.3 |
| Heavy rain (≥ 10 mm) | 283 | 61.1 | 164.0 |
| Rain | 978 | 58.5 | 143.4 |
| Dry | 3,036 | 57.2 | 142.6 |

On heavy-snow days, total delay minutes are about **2× a dry day**, while
the number of incidents is only ~16% higher, so each incident lasts longer.
In winter (Dec–Feb), extreme-cold days (low ≤ −15 °C) average 35% more
delay minutes than other winter days. These are correlations, not causes:
heavy-snow days are few (61), and the numbers don't adjust for the
upward trend in delays since 2019.

### Station names

The Station column has ~2,200 spellings for 75 stations: platform tags
(`ST GEORGE YUS`), renamed stations (`DUNDAS` → TMU, `EGLINTON WEST` →
Cedarvale), names cut off at 22 characters, plus yards, whole lines and
stretches between stations. `ttc-build-station-lookup` maps every spelling
with explicit rules and aliases. It doesn't use fuzzy matching, because that
confuses near-twins like Dundas / Dundas West. It writes the
`station_lookup` seed, which dbt joins in staging.

**Coverage:** 93.1% of incidents are at one of the 75 stations, 6.6% at a yard,
a whole line or between two stations, and 0.3% unmatched (607 rare spellings).
A dbt test warns if unmatched incidents rise above 1%, which means new
spellings have appeared and the lookup should be rebuilt.

See [`docs/data_notes.md`](docs/data_notes.md) for what the data looks like
and the cleaning it needs.

## Data sources

- City of Toronto Open Data, [TTC Subway Delay Data](https://open.toronto.ca/dataset/ttc-subway-delay-data/),
  used under the Open Government Licence – Toronto.
- Weather: [Open-Meteo](https://open-meteo.com/) historical weather API (ERA5
  reanalysis), CC BY 4.0. Generated using Copernicus Climate Change Service
  information.

Raw data is not committed to this repo.
