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
