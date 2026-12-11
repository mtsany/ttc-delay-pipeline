"""Load the raw weather JSON files into DuckDB (raw.weather_daily).

Run it from the project folder (after ttc-extract-weather):

    uv run ttc-load-weather

Same rules as the subway loader: files already in raw.load_log are skipped,
each file loads in one transaction, and every downloaded version is kept.
The current year is re-downloaded as new days appear, so a date can show up
in several file versions; dbt staging keeps the newest one.

Unlike the subway files, the JSON values are already typed by the API
(numbers or null), so they are stored as DOUBLE rather than text.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date
from pathlib import Path

import duckdb
import pandas as pd

from ttc_delay_pipeline.extract.weather import DAILY_VARIABLES
from ttc_delay_pipeline.load.common import (
    LOAD_LOG_DDL,
    loaded_hashes,
    record_load,
    rename_legacy_columns,
    sha256_of,
)

log = logging.getLogger(__name__)

SOURCE = "weather"

DDL = """
CREATE SCHEMA IF NOT EXISTS raw;

CREATE TABLE IF NOT EXISTS raw.weather_daily (
    date               VARCHAR,
    temperature_2m_max DOUBLE,
    temperature_2m_min DOUBLE,
    precipitation_sum  DOUBLE,
    rain_sum           DOUBLE,
    snowfall_sum       DOUBLE,
    wind_speed_10m_max DOUBLE,
    latitude           DOUBLE,
    longitude          DOUBLE,
    _source_file       VARCHAR,
    _downloaded_on      DATE,
    _loaded_at         TIMESTAMP
);
"""


def find_raw_files(data_dir: Path) -> list[Path]:
    root = data_dir / "raw" / SOURCE
    return sorted(
        (p for p in root.glob("*/*.json") if p.is_file()),
        key=lambda p: (p.parent.name, p.name),
    )


def read_file(path: Path) -> pd.DataFrame:
    body = json.loads(path.read_text(encoding="utf-8"))
    daily = body["daily"]
    missing = {"time", *DAILY_VARIABLES} - set(daily)
    if missing:
        raise ValueError(f"{path.name}: missing daily variables {sorted(missing)}")

    df = pd.DataFrame({"date": daily["time"], **{v: daily[v] for v in DAILY_VARIABLES}})
    for v in DAILY_VARIABLES:
        df[v] = pd.to_numeric(df[v]).astype("float64")
    df["latitude"] = float(body.get("latitude"))
    df["longitude"] = float(body.get("longitude"))
    return df


def load_file(con: duckdb.DuckDBPyConnection, path: Path, data_dir: Path, sha: str) -> int:
    rel = path.relative_to(data_dir).as_posix()
    df = read_file(path)
    df["_source_file"] = rel
    df["_downloaded_on"] = date.fromisoformat(path.parent.name)

    con.execute("BEGIN TRANSACTION")
    try:
        con.execute("DELETE FROM raw.weather_daily WHERE _source_file = ?", [rel])
        con.register("incoming", df)
        cols = ", ".join(["date", *DAILY_VARIABLES, "latitude", "longitude"])
        con.execute(
            f"INSERT INTO raw.weather_daily "
            f"SELECT {cols}, _source_file, _downloaded_on, current_timestamp FROM incoming"
        )
        con.unregister("incoming")
        record_load(con, rel, sha, len(df))
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    return len(df)


def run(data_dir: Path, db_path: Path) -> dict[str, int]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    loaded: dict[str, int] = {}
    with duckdb.connect(str(db_path)) as con:
        con.execute(LOAD_LOG_DDL)
        rename_legacy_columns(
            con, "raw.weather_daily"
        )  # old databases: _file_version -> _downloaded_on
        con.execute(DDL)
        already = loaded_hashes(con)
        for path in find_raw_files(data_dir):
            rel = path.relative_to(data_dir).as_posix()
            sha = sha256_of(path)
            if already.get(rel) == sha:
                log.info("Skip (already loaded): %s", rel)
                continue
            loaded[rel] = load_file(con, path, data_dir, sha)
            log.info("Loaded %d days from %s", loaded[rel], rel)
        total = con.execute("SELECT count(DISTINCT date) FROM raw.weather_daily").fetchone()[0]
    log.info(
        "Done: %d files loaded this run; raw.weather_daily covers %s days",
        len(loaded),
        f"{total:,}",
    )
    return loaded


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Load raw weather files into DuckDB.")
    parser.add_argument("--data-dir", type=Path, default=Path("data"), help="default: ./data")
    parser.add_argument("--db", type=Path, default=Path("data/warehouse/ttc.duckdb"))
    parser.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    run(args.data_dir, args.db)
    return 0


if __name__ == "__main__":
    sys.exit(main())
