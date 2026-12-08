# TTC Delay Pipeline

A batch data pipeline for the TTC's public subway delay records (2014 to today,
published monthly by the City of Toronto). It downloads the raw files, keeps
every version, loads them into a warehouse, and models them for analysis.

**Status:** Stage 1 of 6 (extraction) is done.

| Stage | What | Status |
|---|---|---|
| 1 | Extract: download raw files from the City's portal, with no duplicate downloads | ✅ |
| 2 | Load: raw files → DuckDB | ⏳ |
| 3 | Transform: dbt staging + star schema + tests | ⏳ |
| 4 | Enrich: daily weather | ⏳ |
| 5 | Orchestrate: Airflow in Docker; CI with GitHub Actions | ⏳ |
| 6 | Cloud (BigQuery) + dashboard | ⏳ |

## Quick start

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run ttc-extract-subway          # or: uv run python -m ttc_delay_pipeline.extract.subway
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

See [`docs/data_notes.md`](docs/data_notes.md) for what the data looks like
and the cleaning it needs.

## Data source

City of Toronto Open Data, [TTC Subway Delay Data](https://open.toronto.ca/dataset/ttc-subway-delay-data/),
used under the Open Government Licence – Toronto. Raw data is not committed
to this repo.
