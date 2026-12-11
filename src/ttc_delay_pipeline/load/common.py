"""Helpers shared by the loaders."""

from __future__ import annotations

import hashlib
from pathlib import Path

import duckdb

LOAD_LOG_DDL = """
CREATE SCHEMA IF NOT EXISTS raw;

CREATE TABLE IF NOT EXISTS raw.load_log (
    source_file VARCHAR PRIMARY KEY,
    sha256      VARCHAR,
    row_count   INTEGER,
    loaded_at   TIMESTAMP
);
"""


def sha256_of(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def loaded_hashes(con: duckdb.DuckDBPyConnection) -> dict[str, str]:
    """{source_file: sha256} for every file loaded so far."""
    return dict(con.execute("SELECT source_file, sha256 FROM raw.load_log").fetchall())


def record_load(con: duckdb.DuckDBPyConnection, rel: str, sha: str, rows: int) -> None:
    con.execute(
        "INSERT OR REPLACE INTO raw.load_log VALUES (?, ?, ?, current_timestamp)",
        [rel, sha, rows],
    )


def rename_legacy_columns(con: duckdb.DuckDBPyConnection, table: str) -> None:
    """One-time migration for databases created before the column rename.

    `_file_version` became `_downloaded_on` because BigQuery rejects column
    names that start with `_FILE_`. Does nothing if already renamed.
    """
    schema, name = table.split(".")
    old = con.execute(
        "SELECT count(*) FROM information_schema.columns "
        "WHERE table_schema = ? AND table_name = ? AND column_name = '_file_version'",
        [schema, name],
    ).fetchone()[0]
    if old:
        con.execute(f"ALTER TABLE {table} RENAME COLUMN _file_version TO _downloaded_on")
