"""Tests for the BigQuery publish step, using a fake BigQuery client (no network)."""

from pathlib import Path

import duckdb
import pytest
from google.api_core.exceptions import NotFound

from ttc_delay_pipeline.publish import bigquery as pub

PROJECT = "test-project"


class FakeJob:
    def __init__(self, rows: int):
        self.output_rows = rows

    def result(self):
        return self


class FakeTable:
    def __init__(self, description: str):
        self.description = description


class FakeClient:
    """Remembers what was 'uploaded' instead of calling BigQuery."""

    def __init__(self):
        self.datasets: list[str] = []
        self.tables: dict[str, FakeTable] = {}
        self.loads: list[tuple[str, int]] = []

    def create_dataset(self, dataset, exists_ok=False):
        self.datasets.append(dataset.dataset_id)

    def get_table(self, table_id):
        if table_id not in self.tables:
            raise NotFound(table_id)
        return self.tables[table_id]

    def load_table_from_file(self, f, table_id, job_config):
        parquet = Path(f.name).as_posix()
        with duckdb.connect() as con:
            rows = con.execute(f"SELECT count(*) FROM read_parquet('{parquet}')").fetchone()[0]
        assert job_config.write_disposition == "WRITE_TRUNCATE"
        self.tables[table_id] = FakeTable(job_config.destination_table_description)
        self.loads.append((table_id, rows))
        return FakeJob(rows)


def make_db(path: Path, subway_rows: int = 3) -> None:
    with duckdb.connect(str(path)) as con:
        con.execute("CREATE SCHEMA raw")
        con.execute("CREATE TABLE raw.subway_delays (date VARCHAR, _loaded_at TIMESTAMP)")
        con.execute("CREATE TABLE raw.weather_daily (date VARCHAR, _loaded_at TIMESTAMP)")
        for i in range(subway_rows):
            con.execute("INSERT INTO raw.subway_delays VALUES (?, now())", [f"2025-01-0{i + 1}"])
        con.execute("INSERT INTO raw.weather_daily VALUES ('2025-01-01', now())")


@pytest.fixture
def db(tmp_path: Path) -> Path:
    path = tmp_path / "ttc.duckdb"
    make_db(path)
    return path


def test_first_run_uploads_both_tables(db):
    client = FakeClient()
    summary = pub.run(db, client, PROJECT, "US")

    assert summary.uploaded == ["subway_delays", "weather_daily"]
    assert client.datasets == ["raw"]
    assert client.loads == [
        (f"{PROJECT}.raw.subway_delays", 3),
        (f"{PROJECT}.raw.weather_daily", 1),
    ]


def test_second_run_with_no_changes_uploads_nothing(db):
    client = FakeClient()
    pub.run(db, client, PROJECT, "US")
    summary = pub.run(db, client, PROJECT, "US")

    assert summary.uploaded == []
    assert summary.skipped == ["subway_delays", "weather_daily"]
    assert len(client.loads) == 2  # only the first run's uploads


def test_only_changed_table_is_uploaded_again(db):
    client = FakeClient()
    pub.run(db, client, PROJECT, "US")
    with duckdb.connect(str(db)) as con:
        con.execute("INSERT INTO raw.subway_delays VALUES ('2025-02-01', now())")

    summary = pub.run(db, client, PROJECT, "US")

    assert summary.uploaded == ["subway_delays"]
    assert client.loads[-1] == (f"{PROJECT}.raw.subway_delays", 4)


def test_force_uploads_everything(db):
    client = FakeClient()
    pub.run(db, client, PROJECT, "US")
    summary = pub.run(db, client, PROJECT, "US", force=True)

    assert summary.uploaded == ["subway_delays", "weather_daily"]


def test_column_names_bigquery_rejects_fail_early(tmp_path):
    path = tmp_path / "old.duckdb"
    with duckdb.connect(str(path)) as con:
        con.execute("CREATE SCHEMA raw")
        con.execute("CREATE TABLE raw.subway_delays (_file_version DATE, _loaded_at TIMESTAMP)")
        con.execute("CREATE TABLE raw.weather_daily (date VARCHAR, _loaded_at TIMESTAMP)")

    client = FakeClient()
    with pytest.raises(ValueError, match="_file_version"):
        pub.run(path, client, PROJECT, "US")
    assert client.loads == []
