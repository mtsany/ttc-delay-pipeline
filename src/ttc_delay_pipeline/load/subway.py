"""Load the raw subway delay files into DuckDB.

Run it from the project folder (after extraction):

    uv run ttc-load-subway

What it produces, in data/warehouse/ttc.duckdb:

- raw.subway_delays: every row from every downloaded file version, stored as
  text, plus metadata columns saying where each row came from.
- raw.load_log: one row per file loaded (path, hash, row count, time).

Design:
- Raw = text. Nothing is cast here, so a bad value (e.g. a typo in a time)
  can never make the load fail. Types are applied in the dbt staging layer,
  where bad values can be found and tested.
- Idempotent. A file whose hash is already in raw.load_log is skipped, so
  running the loader twice doesn't duplicate rows.
- Every version is kept. The since-2025 file is replaced on the portal each
  month; each download is loaded with its folder date as _file_version, and
  the staging layer picks the latest version of each file.
- One transaction per file: if a file fails halfway, none of its rows stay
  behind, and the next run loads it again cleanly.
"""

from __future__ import annotations

import argparse
import hashlib
import logging
import sys
from datetime import date
from pathlib import Path

import duckdb
import pandas as pd

log = logging.getLogger(__name__)

SOURCE = "subway"
DATA_EXTENSIONS = {".xlsx", ".csv"}

# Source column -> raw table column. Every file since 2014 uses these 10 names.
COLUMNS = {
    "Date": "date",
    "Time": "time",
    "Day": "day",
    "Station": "station",
    "Code": "code",
    "Min Delay": "min_delay",
    "Min Gap": "min_gap",
    "Bound": "bound",
    "Line": "line",
    "Vehicle": "vehicle",
}

DDL = """
CREATE SCHEMA IF NOT EXISTS raw;

CREATE TABLE IF NOT EXISTS raw.subway_delays (
    date          VARCHAR,
    time          VARCHAR,
    day           VARCHAR,
    station       VARCHAR,
    code          VARCHAR,
    min_delay     VARCHAR,
    min_gap       VARCHAR,
    bound         VARCHAR,
    line          VARCHAR,
    vehicle       VARCHAR,
    _source_file  VARCHAR,     -- e.g. raw/subway/2026-12-08/ttc-subway-delay-2024.xlsx
    _source_name  VARCHAR,     -- file name, stable across versions
    _file_version DATE,        -- download date (the dated folder)
    _sheet        VARCHAR,     -- Excel sheet name, NULL for CSV
    _row_number   INTEGER,     -- 1-based row within the sheet/file
    _loaded_at    TIMESTAMP
);

CREATE TABLE IF NOT EXISTS raw.load_log (
    source_file VARCHAR PRIMARY KEY,
    sha256      VARCHAR,
    row_count   INTEGER,
    loaded_at   TIMESTAMP
);
"""


# ------------------------------------------------------------------ files --


def find_raw_files(data_dir: Path) -> list[Path]:
    """All downloaded data files, oldest version first."""
    root = data_dir / "raw" / SOURCE
    files = [p for p in root.glob("*/*") if p.is_file() and p.suffix.lower() in DATA_EXTENSIONS]
    return sorted(files, key=lambda p: (p.parent.name, p.name))


def file_version(path: Path) -> date:
    """The dated folder a file sits in, e.g. raw/subway/2026-12-08/x.csv -> 2026-12-08."""
    return date.fromisoformat(path.parent.name)


def sha256_of(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


# ------------------------------------------------------------------- read --


def _to_raw_text(df: pd.DataFrame) -> pd.DataFrame:
    """Keep the 10 known columns, renamed, and turn every value into text.

    Excel dates arrive as datetimes: write them as YYYY-MM-DD so they look the
    same as the CSV's dates. Missing values stay NULL (not the string "nan").
    """
    missing = set(COLUMNS) - set(df.columns)
    if missing:
        raise ValueError(f"Missing expected columns: {sorted(missing)}")

    out = df[list(COLUMNS)].rename(columns=COLUMNS)
    if pd.api.types.is_datetime64_any_dtype(out["date"]):
        out["date"] = out["date"].dt.strftime("%Y-%m-%d")
    out = out.astype("object").where(out.notna(), None)
    return out.map(lambda v: None if v is None else str(v).strip())


def read_file(path: Path) -> pd.DataFrame:
    """Read a CSV or every sheet of an Excel file into one raw-text table."""
    if path.suffix.lower() == ".csv":
        # dtype=str: read exactly what's in the file, no type guessing.
        df = pd.read_csv(path, dtype=str, keep_default_na=False, na_values=[""])
        parts = [(None, df)]
    else:
        # Sheets are read by position, never by name: names vary by year
        # ("Jan18", "March '20", "Subway", ...).
        parts = list(pd.read_excel(path, sheet_name=None).items())

    frames = []
    for sheet, df in parts:
        raw = _to_raw_text(df)
        raw["_sheet"] = sheet
        raw["_row_number"] = range(1, len(raw) + 1)
        frames.append(raw)
    return pd.concat(frames, ignore_index=True)


# ------------------------------------------------------------------- load --


def load_file(con: duckdb.DuckDBPyConnection, path: Path, data_dir: Path, sha: str) -> int:
    rel = path.relative_to(data_dir).as_posix()
    df = read_file(path)
    df["_source_file"] = rel
    df["_source_name"] = path.name
    df["_file_version"] = file_version(path)

    con.execute("BEGIN TRANSACTION")
    try:
        # Clear anything left by an earlier failed attempt at this same file.
        con.execute("DELETE FROM raw.subway_delays WHERE _source_file = ?", [rel])
        con.register("incoming", df)
        con.execute(
            """
            INSERT INTO raw.subway_delays
            SELECT date, time, day, station, code, min_delay, min_gap, bound, line, vehicle,
                   _source_file, _source_name, _file_version, _sheet, _row_number,
                   current_timestamp
            FROM incoming
            """
        )
        con.unregister("incoming")
        con.execute(
            "INSERT OR REPLACE INTO raw.load_log VALUES (?, ?, ?, current_timestamp)",
            [rel, sha, len(df)],
        )
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    return len(df)


def run(data_dir: Path, db_path: Path) -> dict[str, int]:
    """Load every raw file not loaded yet. Returns {source_file: rows loaded}."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    loaded: dict[str, int] = {}
    with duckdb.connect(str(db_path)) as con:
        con.execute(DDL)
        already = dict(con.execute("SELECT source_file, sha256 FROM raw.load_log").fetchall())

        for path in find_raw_files(data_dir):
            rel = path.relative_to(data_dir).as_posix()
            sha = sha256_of(path)
            if already.get(rel) == sha:
                log.info("Skip (already loaded): %s", rel)
                continue
            rows = load_file(con, path, data_dir, sha)
            log.info("Loaded %s rows from %s", f"{rows:,}", rel)
            loaded[rel] = rows

        total = con.execute("SELECT count(*) FROM raw.subway_delays").fetchone()[0]
    log.info(
        "Done: %d files loaded this run; raw.subway_delays has %s rows", len(loaded), f"{total:,}"
    )
    return loaded


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Load raw TTC subway files into DuckDB.")
    parser.add_argument("--data-dir", type=Path, default=Path("data"), help="default: ./data")
    parser.add_argument(
        "--db",
        type=Path,
        default=Path("data/warehouse/ttc.duckdb"),
        help="default: ./data/warehouse/ttc.duckdb",
    )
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
