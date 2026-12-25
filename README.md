# TTC Subway Delays: an end-to-end data pipeline

![CI](https://github.com/mtsany/ttc-delay-pipeline/actions/workflows/ci.yml/badge.svg)

I built this project to collect and analyze every TTC subway delay recorded since 2014, about 275,000 incidents, from the [City of Toronto Open Data Portal](https://open.toronto.ca/dataset/ttc-subway-delay-data/). Everything runs on free tiers.

The City updates the delay files periodically. In particular, the file covering 2025 onward is replaced in full each month rather than simply having new rows appended. I wanted to keep a copy of each published version, load the data into a warehouse, and make it easier to explore delay patterns over time. The pipeline handles extraction, loading, cleaning, transformation, and scheduled publication. It also adds historical weather data so daily delay patterns can be compared with local conditions.

The pipeline runs daily in Airflow. A weekly job copies the raw tables to BigQuery and rebuilds the dbt models there, which power the Looker Studio dashboard. The station map is a separate static site built from aggregated data.


**[Open the station map](https://mtsany.github.io/ttc-delay-pipeline/)** ·
**[Open the Looker Studio dashboard](https://lookerstudio.google.com/reporting/ca8dfb83-2fce-4714-a34c-c82ec26113e9)**

[![Station map: TTC subway stations sized and coloured by delay minutes](docs/station_map.png)](https://mtsany.github.io/ttc-delay-pipeline/)

**Stack:** Python · DuckDB · dbt · BigQuery · Airflow · Docker · GitHub Actions · Looker Studio · MapLibre

## How it fits together

```
 City of Toronto open data          Open-Meteo
 (delays, schedules/GTFS)           (daily weather)
            │                              │
            ▼                              ▼
   extract: only new/changed files, every version kept     data/raw/
            │
            ▼
   load: text-only raw tables, each file once              DuckDB  raw.*
            │
            ▼
   dbt: staging → star schema → aggregates, 73 tests       DuckDB  staging.* / marts.*
            │                                   │
            │ weekly: publish + dbt build       │ export
            ▼                                   ▼
   BigQuery (free sandbox) ──> Looker Studio     web/data/*.json ──> station map
                               dashboard                            (GitHub Pages)

 Airflow (Docker): daily 7:00 pipeline, Sunday 8:00 BigQuery job
 GitHub Actions: lint + tests + dbt parse on every push; deploys the map
```

## What the data shows (Jan 2014 – Nov 2026)

- **The worst stations are the busiest interchanges and terminals.** Kennedy
  (34,097 delay minutes) and Bloor-Yonge (31,005) lead, followed by St George,
  Eglinton and Finch. Explore any station on the
  [map](https://mtsany.github.io/ttc-delay-pipeline/).
- **Delays stepped up and stayed up.** Average delay minutes per month rose
  from about 3,900 (2018 – mid-2021) to about 6,000 since 2022, a 53% increase.

**Snow roughly doubles delays, and the next day is still bad.**

| Day type | Days | Avg incidents/day | Avg delay minutes/day |
|---|---|---|---|
| Heavy snow (≥ 5 cm) | 61 | 66.3 | **285.7** |
| Day after heavy snow¹ | 59 | 64.1 | **228.8** |
| Snow | 329 | 62.9 | 169.3 |
| Heavy rain (≥ 10 mm) | 285 | 61.4 | 164.2 |
| Rain | 985 | 58.7 | 143.3 |
| Dry | 3,057 | 57.4 | 142.8 |

¹ Classified by the previous day's snowfall, so these days also appear in the other rows.

On heavy-snow days, incidents rise only ~16% but delay minutes double, so
each incident lasts longer. The day after is still 58% above a normal day
(145.0), even with little new snow; Jan 25–26, 2026 is the extreme case.
These are correlations, not causes: there are only ~60 heavy-snow days, and
the numbers don't adjust for the rising trend.

## Getting started

The local pipeline uses [uv](https://docs.astral.sh/uv/) to manage its Python environment.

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


On the first run, the subway extractor downloads the available source files into `data/raw/subway/<run-date>/`. Later runs check the portal for updates and download only files that are new or have changed. Weather data is stored separately under `data/raw/weather/`.

The local warehouse is created at `data/warehouse/ttc.duckdb`.

## Repository layout

```
src/ttc_delay_pipeline/
  extract/      download from the City's portal (subway, weather, GTFS)
  load/         raw files -> DuckDB raw tables, each file once
  reference/    station name lookup and station locations (generate dbt seeds)
  publish/      DuckDB -> BigQuery, and the weekly job's plan step
  export/       dbt marts -> JSON for the station map
dbt/            models (staging, marts), seeds, macros, tests
airflow/        Docker Compose setup and the two DAGs
web/            the station map (static HTML/JS + exported data)
tests/          53 pytest tests, all offline
.github/        CI (lint, tests, dbt parse) and the map's deploy
docs/           data notes, screenshots
```

## How data is collected

### TTC delay files

The extractor uses the City's CKAN `package_show` API to find the resources in the [TTC Subway Delay Data dataset](https://open.toronto.ca/dataset/ttc-subway-delay-data/). It selects the data files and ignores supporting files such as readme documents, code lookup files, JSON/XML copies, and datastore dumps. Download links are discovered from the API response rather than being hard-coded, since the City can change a file's URL when it republishes it.

The extractor checks each resource's `last_modified` timestamp against a local `_manifest.json`. If the timestamp has not changed, it skips the download. When a file does need to be downloaded, the extractor compares its SHA-256 hash with the previous version. This catches cases where the portal timestamp changes even though the file contents do not.

Downloads are written to a temporary `.part` file and renamed only after the download completes. The manifest is also written through a temporary file. That way, an interrupted run should not leave a partial download or manifest that looks complete.

The raw files are never overwritten. Each run stores files in a dated directory, which makes it possible to trace a warehouse record back to the source version that contained it. This matters especially for the file covering 2025 onward, because the City replaces that file every month.

### What the source files look like

The portal has changed its file structure over time:

| Period | Format | Notes |
|---|---|---|
| January 2014–April 2017 | XLSX | First partial-year file |
| May–December 2017 | XLSX | Second partial-year file |
| 2018–2024 | XLSX | One file per year; some years contain multiple monthly sheets |
| 2025 onward | CSV | Replaced in full each month; JSON and XML copies are also published |

The older Excel files are not completely consistent. Sheet names vary, and the 2017–2021 workbooks use monthly sheets (60 sheets in total). The loader reads the sheets by position instead of relying on a particular sheet name, and it processes every sheet in a workbook.

The 2023 and 2024 workbooks each have 10 source columns. The newer CSV adds an `_id` field supplied by the City's datastore. That ID can change between refreshes, so the pipeline does not use it as a key.

### Loading into DuckDB

The `raw.subway_delays` table holds the rows from every downloaded file version. As of December 2026, it contains 326,460 rows covering January 2014 through November 2026.

The 10 source fields are initially stored as text. Type conversion happens later in dbt staging. This keeps a malformed value in one row from stopping an entire file load; the transformation layer can handle the value and the data tests can flag it.

The loader adds metadata to each row so it can be traced back to its source:

- `_source_file` and `_source_name` identify the source file.
- `_downloaded_on` records when the file was downloaded.
- `_sheet` and `_row_number` identify the sheet and row for Excel sources.
- `_loaded_at` records when the row was loaded.

A separate `raw.load_log` table stores file hashes. Files that have already been loaded are skipped, and each file is loaded in a single transaction so a failed load does not leave half a file in the warehouse. The raw layer keeps every downloaded version of the file covering 2025 onward; the staging model selects the latest version for analysis.

## Transforming the data with dbt

The dbt project builds a staging layer and a small star schema. The main flow is:

```text
raw.subway_delays
  (source rows and file versions)
        |
        v
staging.stg_subway_delays
  latest version of each file
  remove exact duplicate rows
  cast types and standardize station, line, and bound values
        |
        v
marts.fct_subway_delays  ---- dim_date
  one row per incident    ---- dim_station
                           ---- dim_line
                           ---- dim_delay_code
                           ---- dim_weather

marts.agg_daily_delays
  one row per date, with incident counts, delay minutes, and weather
```

A few parts of the source need special handling:

- **Stations:** The source's `Station` field has roughly 2,200 different spellings for 75 stations. Some include platform labels, shortened names, old station names, yards, entire subway lines, or sections between stations. The `ttc-build-station-lookup` command creates an explicit lookup using rules and aliases. It does not use fuzzy matching, since similar names such as Dundas and Dundas West can be confused. 93.1% of incidents match one of the 75 stations, 6.6% are at a yard, a whole line, or between two stations, and 0.3% are unmatched (99.7% classified); a test warns if the unmatched share rises above 1%.
- **Lines:** The `Line` field contains around 120 spellings, including combinations such as `YU/BD` and occasional bus routes entered by mistake. The `line_code` macro maps these to `1`, `2`, `3`, `4`, `MULTI`, `OTHER`, or `UNKNOWN`.
- **Delay codes:** About 3.9% of the historical rows use codes that are not in the TTC's published code list. These records are kept and flagged with `is_in_ttc_code_list` instead of being discarded. The code description source also contains a double-encoded dash character, which is repaired in the `delay_codes` seed.
- **Duplicate records:** Staging removes 269 exact duplicate rows from the full history. The newer data alone contains 66 exact duplicates when the unstable `_id` field is ignored.
- **Direction and weekday values:** Invalid `Bound` values are set to `NULL`. The source's `Day` field is kept and checked against the weekday calculated from `Date`; a warning test flags any disagreement, so the date is treated as authoritative.
- **Incident key:** After exact duplicates are removed, the 10 source fields are unique together. The `delay_id` is generated as an MD5 hash of those fields.

The model tests check unique and non-null keys, relationships between the fact table and dimensions, valid direction and line values, non-negative delay minutes, and missing months. Some checks are warnings rather than errors. For example, unfamiliar delay codes or discrepancies in the source's weekday field should be visible without necessarily stopping the entire pipeline.

The `marts.agg_daily_delays` model also retains dates with zero incidents. This is important for daily averages: excluding quiet days would overstate the average number of delays.

## Data model

| Table | Grain (one row per…) | Rows |
|---|---|---|
| `fct_subway_delays` | incident | 275,505 |
| `dim_date` | calendar day, 2014 onward | 4,741 |
| `dim_station` | station name as cleaned (75 subway stations + yards, lines, other locations) | 1,078 |
| `dim_line` | line code (`1`, `2`, `3`, `4`, `MULTI`, `OTHER`, `UNKNOWN`) | 7 |
| `dim_delay_code` | delay code, with the TTC's cause group | 240 |
| `dim_weather` | day of weather | 4,734 |
| `agg_daily_delays` | day: incidents and delay minutes next to that day's weather | 4,717 |
| `agg_station_month` | station × month × cause group (station map) | 43,662 |
| `agg_station_hour` | station × year × hour of day (station map) | 21,008 |
| `agg_station_cause` | station × year × delay code (station map) | 37,459 |

Row counts as of December 2026. The fact table joins to every dimension through tested relationships. The `agg_*` tables are pre-aggregated for the dashboard and the station map, and a test checks that the station tables add up to the fact table.

## Testing

- **53 pytest tests**, all offline. Saved API responses and fake HTTP and BigQuery clients stand in for the real services, so the tests run in seconds and never depend on the portal being up.
- **73 dbt data tests** on 14 models and 5 seeds: keys, relationships, accepted values, non-negative minutes, no missing months, and aggregates that add up, plus warnings when unknown delay codes or unmatched station names rise.
- **CI:** GitHub Actions runs ruff, pytest, and `dbt parse` on every push.
- In Airflow, a failed dbt test fails the run, so bad data never reaches the marts silently.

## Weather data

The weather extractor requests one calendar year at a time from the [Open-Meteo historical weather API](https://open-meteo.com/), using a point in downtown Toronto (43.6532, -79.3832) and the local time zone.

The downloaded JSON is kept unchanged. Completed years are downloaded once. The current year is checked again when newer days become available; the archive is usually about five days behind, so the latest delay records may not have corresponding weather data yet.

The source variables include maximum and minimum temperature, precipitation, rain, snowfall, and maximum wind speed. Mean temperature is calculated in dbt from the maximum and minimum. Missing weather values remain `NULL`; they are not converted to zero.

The `dim_weather` model groups dates into five categories: Heavy snow, Snow, Heavy rain, Rain, and Dry. The precipitation and snowfall thresholds are defined in the model. The daily aggregate joins weather to delay records by date.

## Orchestration (Airflow)

Airflow runs in Docker. The daily DAG extracts the two datasets and then loads them before building the local dbt models. The extraction tasks can run at the same time because they download independent data. The DuckDB load tasks run one after the other because DuckDB supports only one writer at a time.

The weekly DAG handles the BigQuery publication separately.

```text
Daily, 7:00 a.m. Toronto time

extract_subway  ----\
                    +--> load_subway --> load_weather --> dbt_build
extract_weather ----/

Weekly, Sundays at 8:00 a.m. Toronto time

plan --> publish --> dbt_build_bigquery
```

To start Airflow locally:

```bash
cd airflow
docker compose up -d --build
```

The first startup builds the images. Once the containers are running, open [http://localhost:8080](http://localhost:8080) and sign in with the default local credentials (`airflow` / `airflow`), unless you have changed them in the Compose configuration. Newly added DAGs are paused by default, so unpause `ttc_delay_pipeline` and trigger a run from the Airflow UI. Set up Google authentication before unpausing `ttc_bigquery_weekly`.

To stop the environment:

```bash
docker compose down
```

The Docker setup is based on Airflow 3.4.0's Docker Compose configuration and uses LocalExecutor rather than Celery. It runs five containers instead of eight, which is sufficient for local use. It is intended for a laptop or development environment, not as a production Airflow deployment.

The pipeline's Python dependencies are installed from `uv.lock` into a separate virtual environment inside the Airflow image. This keeps packages such as pandas, DuckDB, and dbt separate from Airflow's own dependency pins. The repository is mounted into the container, so ordinary code changes do not require an image rebuild; changes to `uv.lock` do.

The tasks are designed to be idempotent. If there is no new source data, a daily run has very little work to do. The dbt task is not automatically retried after a data test fails: retrying the same build would not fix a data quality problem, so the failure remains visible in Airflow.

## Publishing to BigQuery

The dbt project runs on two engines: DuckDB on the laptop (default) and
Google BigQuery in the cloud. The few SQL functions that differ between the two
(regex, date parsing, date spine, hashing) live in `dbt/macros/cross_db.sql`.
Each macro writes the right SQL for the current target, so the models
themselves contain no engine-specific code.

After logging in to Google Cloud (see **Login** below), publish the raw tables
and build the models in BigQuery:

```bash
uv run ttc-publish-bigquery
cd dbt
uv run dbt build --target bigquery
```

The project is configured for the BigQuery sandbox, so it does not require a credit card. The sandbox has restrictions: tables expire 60 days after they are created, and the pipeline uses batch load jobs that replace whole tables rather than `INSERT`, `UPDATE`, or `DELETE` statements.

To save storage, each uploaded table stores a fingerprint (its row count and last load time) in its description, and a table whose fingerprint hasn't changed is not uploaded again. Only the newest version of each source file is uploaded: the local raw layer keeps every monthly version for audit, but the models only use the newest one.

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

## Station map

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

To refresh the map's data after new delay records have been loaded:

```bash
cd dbt && uv run dbt build && cd ..
uv run ttc-export-web            # rewrites web/data/
git add web/data && git commit -m "Refresh station map data" && git push
```

To preview locally: `cd web && uv run python -m http.server 8000`, then open
http://localhost:8000.

## Performance

Measured on a laptop, full history (Dec 2026):

| Step | Time | Notes |
|---|---|---|
| Extract subway files | 1.5 s | unchanged files are skipped |
| Load subway files | 11 s → **4 s** | switched the Excel reader to calamine (4.8× faster parsing), same output |
| `dbt build` on DuckDB | ~3.5 s | all models and tests |
| Publish to BigQuery | ~10 s | free batch load jobs |
| `dbt build` on BigQuery | 24 s → **20 s** | more dbt threads |
| Airflow image build | 272 s → **194 s** | built once and shared, instead of once per container |

On a day with no new data, the daily run finishes in seconds, because every
step is idempotent.

## Problems I hit and how I fixed them

- **BigQuery rejected a column name.** The first upload failed: BigQuery
  reserves column names starting with `_FILE_`, and the raw tables had
  `_file_version`. I renamed it to `_downloaded_on` in the loaders and dbt,
  added an automatic migration for existing databases, and added a check that
  stops any upload with a reserved name before it reaches BigQuery.
- **Sandbox tables quietly expire.** In the free sandbox, tables are deleted 60
  days after they are *created*, and replacing a table's rows doesn't reset
  that. The dashboard would have gone blank in a quiet month. The weekly job's
  `plan` step now checks every table's expiry and recreates them all when any
  is within 14 days.
- **A fix that broke on the second run.** The fingerprint that tells the
  pipeline a table is unchanged was saved as part of the load job. That works
  when BigQuery creates a table but is rejected when replacing one, so the
  weekly job failed on its first real run. The fingerprint is now saved in a
  separate metadata update after the load, and the test's fake BigQuery client
  now rejects the same thing the real one does.
- **2,200 spellings of 75 stations.** Station names are free text: platform
  tags, renamed stations, names cut at 22 characters. Fuzzy matching would
  merge near-twins like Dundas and Dundas West, so the lookup uses explicit
  aliases and rules instead, and a test warns when new spellings appear.
- **Garbled text in the City's code list.** Dashes in the delay-code file
  appeared as `â€“`: the file had been encoded as UTF-8 twice. The seed is
  repaired by reversing the extra encoding, not by find-and-replace.
- **A `.gitignore` rule that hid the map's data.** `data/` (meant for raw
  downloads) also matched `web/data/`, which would have deployed a map with
  no data. The rule now matches only the top-level folder.

## What I'd change for production

This runs on one laptop and free tiers. For a production version:

- **Alerting.** Nothing notifies anyone when the 7:00 run fails. Add failure
  alerts (Slack or email) and dbt source freshness checks, so stale data is
  caught as well as broken data.
- **Credentials.** The containers use my personal Google login. Production
  would use a service account with the minimum permissions, stored in a
  secret manager.
- **Scale.** Every dbt model is rebuilt in full each run, which is fine at
  300,000 rows. At 100× the data: incremental models, BigQuery tables
  partitioned by date, and object storage (e.g. GCS) instead of local raw files.
- **One writer.** DuckDB allows a single writer, so loads run one at a time.
  With more sources, the warehouse should be BigQuery (or similar) end to end.
- **Orchestration.** Airflow on one laptop isn't highly available. A managed
  service (Cloud Composer, MWAA) would fit, with backfills and retries tuned
  per task.
- **Map refresh.** Updating the map is a manual export and commit. It could run
  from the weekly job and open a pull request automatically.

## Data sources

- City of Toronto Open Data, [TTC Subway Delay Data](https://open.toronto.ca/dataset/ttc-subway-delay-data/)
  and [TTC Routes and Schedules](https://open.toronto.ca/dataset/ttc-routes-and-schedules/) (GTFS,
  for station locations and line shapes), used under the Open Government Licence – Toronto.
- Weather: [Open-Meteo](https://open-meteo.com/) historical weather API (ERA5
  reanalysis), CC BY 4.0. Generated using Copernicus Climate Change Service
  information.
- Map tiles: © [CARTO](https://carto.com/attributions), map data ©
  [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors.

Raw data is not committed to this repo.
