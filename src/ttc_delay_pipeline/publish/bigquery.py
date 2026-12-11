"""Copy the raw DuckDB tables to BigQuery so dbt can rebuild the models there.

Run it from the project folder (after the local loads):

    uv run ttc-publish-bigquery
    cd dbt && uv run dbt build --target bigquery

Login: `gcloud auth application-default login` (no key files).
Settings: TTC_GCP_PROJECT (default ttc-delay-pipeline), TTC_BQ_LOCATION (default US).

Design, shaped by the free BigQuery sandbox:
- Each table is exported from DuckDB to Parquet and sent with a batch load
  job that replaces the whole table (WRITE_TRUNCATE). Load jobs are free, and
  replacing whole tables needs no INSERT/UPDATE/DELETE, which the sandbox
  doesn't allow.
- The sandbox counts storage against a lifetime 10 GiB cap, so a table is
  only uploaded when it changed. Each BigQuery table's description holds a
  fingerprint (row count + last load time); if it matches, the upload is skipped.
- Sandbox tables expire after 60 days; a weekly run keeps everything fresh.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import duckdb
from google.api_core.exceptions import NotFound
from google.cloud import bigquery

log = logging.getLogger(__name__)

RAW_DATASET = "raw"
# BigQuery rejects column names starting with these (case-insensitive).
RESERVED_PREFIXES = (
    "_partition",
    "_table_",
    "_file_",
    "_row_timestamp",
    "__root__",
    "_colidentifier",
)
TABLES = ["subway_delays", "weather_daily"]
DEFAULT_PROJECT = "ttc-delay-pipeline"
DEFAULT_LOCATION = "US"


@dataclass
class RunSummary:
    uploaded: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def fingerprint(con: duckdb.DuckDBPyConnection, table: str) -> str:
    """Changes whenever the loaders add or replace rows in the table."""
    rows, last = con.execute(f"SELECT count(*), max(_loaded_at) FROM raw.{table}").fetchone()
    return f"ttc fingerprint: rows={rows}; last_loaded_at={last}"


def current_fingerprint(client: bigquery.Client, table_id: str) -> str | None:
    try:
        return client.get_table(table_id).description
    except NotFound:
        return None


def check_column_names(con: duckdb.DuckDBPyConnection, table: str) -> None:
    cols = [r[0] for r in con.execute(f"DESCRIBE raw.{table}").fetchall()]
    bad = [c for c in cols if c.lower().startswith(RESERVED_PREFIXES)]
    if bad:
        raise ValueError(
            f"raw.{table} has column names BigQuery rejects: {bad}. "
            "Run ttc-load-subway and ttc-load-weather once to migrate the database."
        )


def upload_table(
    client: bigquery.Client,
    con: duckdb.DuckDBPyConnection,
    table: str,
    table_id: str,
    description: str,
) -> int:
    with tempfile.TemporaryDirectory() as tmp:
        parquet = Path(tmp) / f"{table}.parquet"
        con.execute(f"COPY raw.{table} TO '{parquet.as_posix()}' (FORMAT parquet)")
        config = bigquery.LoadJobConfig(
            source_format=bigquery.SourceFormat.PARQUET,
            write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
            destination_table_description=description,
        )
        with parquet.open("rb") as f:
            job = client.load_table_from_file(f, table_id, job_config=config)
        job.result()  # wait; raises if BigQuery rejected the load
    return job.output_rows


def run(
    db_path: Path,
    client: bigquery.Client,
    project: str,
    location: str,
    force: bool = False,
) -> RunSummary:
    summary = RunSummary()
    dataset = bigquery.Dataset(f"{project}.{RAW_DATASET}")
    dataset.location = location
    client.create_dataset(dataset, exists_ok=True)

    with duckdb.connect(str(db_path), read_only=True) as con:
        for table in TABLES:
            table_id = f"{project}.{RAW_DATASET}.{table}"
            check_column_names(con, table)
            fp = fingerprint(con, table)
            if not force and current_fingerprint(client, table_id) == fp:
                log.info("Skip (unchanged since last upload): %s", table_id)
                summary.skipped.append(table)
                continue
            rows = upload_table(client, con, table, table_id, fp)
            log.info("Uploaded %s rows to %s", f"{rows:,}", table_id)
            summary.uploaded.append(table)

    log.info("Done: %d tables uploaded, %d unchanged", len(summary.uploaded), len(summary.skipped))
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Copy raw DuckDB tables to BigQuery.")
    parser.add_argument("--db", type=Path, default=Path("data/warehouse/ttc.duckdb"))
    parser.add_argument("--project", default=os.environ.get("TTC_GCP_PROJECT", DEFAULT_PROJECT))
    parser.add_argument("--location", default=os.environ.get("TTC_BQ_LOCATION", DEFAULT_LOCATION))
    parser.add_argument("--force", action="store_true", help="upload even if unchanged")
    parser.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    client = bigquery.Client(project=args.project, location=args.location)
    run(args.db, client, args.project, args.location, force=args.force)
    return 0


if __name__ == "__main__":
    sys.exit(main())
