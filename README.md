# TTC Delay Pipeline

![CI](https://github.com/mtsany/ttc-delay-pipeline/actions/workflows/ci.yml/badge.svg)

A batch data pipeline for the TTC's public subway delay records (2014 to today,
published monthly by the City of Toronto). It downloads the raw files, keeps
every version, loads them into a warehouse, and models them for analysis.

**Status:** Stages 1–4 of 6 (extract, load, transform, weather) are done.

| Stage | What | Status |
|---|---|---|
| 1 | Extract: download raw files from the City's portal, with no duplicate downloads | ✅ |
| 2 | Load: raw files → DuckDB, with no duplicate loads | ✅ |
| 3 | Transform: dbt staging + star schema + data tests | ✅ |
| 4 | Enrich: daily Toronto weather (Open-Meteo) | ✅ |
| 5a | CI: GitHub Actions runs lint, tests and a dbt parse on every push | ✅ |
| 5b | Orchestrate: Airflow in Docker, monthly schedule | ⏳ |
| 6 | Cloud (BigQuery) + dashboard | ⏳ |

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
- Metadata: `_source_file`, `_source_name`, `_file_version` (the download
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

### Known limitations

- Station names are only lightly cleaned (case, spacing, the "STATION"
  suffix): 2,170 distinct names remain, though the top 80 cover 94% of
  incidents. Next step: a station alias seed, e.g. "SCARB CTR" →
  "SCARBOROUGH CENTRE".

See [`docs/data_notes.md`](docs/data_notes.md) for what the data looks like
and the cleaning it needs.

## Data sources

- City of Toronto Open Data, [TTC Subway Delay Data](https://open.toronto.ca/dataset/ttc-subway-delay-data/),
  used under the Open Government Licence – Toronto.
- Weather: [Open-Meteo](https://open-meteo.com/) historical weather API (ERA5
  reanalysis), CC BY 4.0. Generated using Copernicus Climate Change Service
  information.

Raw data is not committed to this repo.
