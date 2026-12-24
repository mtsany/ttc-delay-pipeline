"""Tests for the BigQuery publish and plan steps, using a fake BigQuery client (no network)."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import duckdb
import pytest
from google.api_core.exceptions import NotFound

from ttc_delay_pipeline.publish import bigquery as pub
from ttc_delay_pipeline.publish import plan

PROJECT = "test-project"
NOW = datetime(2026, 12, 20, tzinfo=UTC)


class FakeJob:
    def __init__(self, rows: int):
        self.output_rows = rows

    def result(self):
        return self


class FakeTable:
    def __init__(self, table_id: str, description: str | None, expires: datetime | None):
        self.table_id = table_id.split(".")[-1]
        self.description = description
        self.expires = expires


class FakeClient:
    """Remembers what was 'uploaded' instead of calling BigQuery.

    New tables expire 60 days after `now`, like in the sandbox. Replacing a
    table's rows (WRITE_TRUNCATE) keeps its expiry; deleting it does not.
    """

    def __init__(self, now: datetime = NOW):
        self.now = now
        self.datasets: set[str] = set()
        self.tables: dict[str, FakeTable] = {}
        self.loads: list[tuple[str, int]] = []
        self.deleted: list[str] = []

    def create_dataset(self, dataset, exists_ok=False):
        self.datasets.add(dataset.dataset_id)

    def get_table(self, table_id):
        if table_id not in self.tables:
            raise NotFound(table_id)
        return self.tables[table_id]

    def delete_table(self, table_id, not_found_ok=False):
        self.tables.pop(table_id, None)
        self.deleted.append(table_id)

    def list_tables(self, dataset_id):
        name = dataset_id.split(".")[-1]
        if name not in self.datasets:
            raise NotFound(dataset_id)
        return [t for tid, t in self.tables.items() if tid.split(".")[1] == name]

    def add_table(self, table_id, expires=None):
        """A table made by someone else (e.g. dbt)."""
        self.datasets.add(table_id.split(".")[1])
        self.tables[table_id] = FakeTable(table_id, None, expires or self.now + timedelta(60))

    def load_table_from_file(self, f, table_id, job_config):
        parquet = Path(f.name).as_posix()
        with duckdb.connect() as con:
            rows = con.execute(f"SELECT count(*) FROM read_parquet('{parquet}')").fetchone()[0]
        assert job_config.write_disposition == "WRITE_TRUNCATE"
        old = self.tables.get(table_id)
        if old is not None:
            # Real BigQuery rejects a description on a load that replaces a table.
            assert job_config.destination_table_description is None
            old.description = None  # new data: the old fingerprint no longer applies
        else:
            self.tables[table_id] = FakeTable(table_id, None, self.now + timedelta(days=60))
        self.loads.append((table_id, rows))
        return FakeJob(rows)

    def update_table(self, table, fields):
        assert fields == ["description"]
        return table


def add_subway_row(con, source: str, downloaded_on: str, date: str) -> None:
    con.execute(
        "INSERT INTO raw.subway_delays VALUES (?, ?, ?, now())", [date, source, downloaded_on]
    )


def make_db(path: Path, subway_rows: int = 3) -> None:
    with duckdb.connect(str(path)) as con:
        con.execute("CREATE SCHEMA raw")
        con.execute(
            "CREATE TABLE raw.subway_delays (date VARCHAR, _source_name VARCHAR, "
            "_downloaded_on DATE, _loaded_at TIMESTAMP)"
        )
        con.execute("CREATE TABLE raw.weather_daily (date VARCHAR, _loaded_at TIMESTAMP)")
        for i in range(subway_rows):
            add_subway_row(con, "2025.xlsx", "2026-01-01", f"2025-01-0{i + 1}")
        con.execute("INSERT INTO raw.weather_daily VALUES ('2025-01-01', now())")


@pytest.fixture
def db(tmp_path: Path) -> Path:
    path = tmp_path / "ttc.duckdb"
    make_db(path)
    return path


def with_dbt_tables(client: FakeClient, expires=None) -> FakeClient:
    for name in ("marts.rpt_incidents", "marts.agg_daily_delays"):
        client.add_table(f"{PROJECT}.{name}", expires)
    return client


# --- publish ---------------------------------------------------------------


def test_first_run_uploads_both_tables(db):
    client = FakeClient()
    summary = pub.run(db, client, PROJECT, "US")

    assert summary.uploaded == ["subway_delays", "weather_daily"]
    assert client.datasets == {"raw"}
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
        add_subway_row(con, "2025.xlsx", "2026-01-01", "2025-02-01")

    summary = pub.run(db, client, PROJECT, "US")

    assert summary.uploaded == ["subway_delays"]
    assert client.loads[-1] == (f"{PROJECT}.raw.subway_delays", 4)


def test_only_the_newest_download_of_each_file_is_uploaded(db):
    with duckdb.connect(str(db)) as con:
        # A newer monthly version of the since-2025 file, with 2 rows...
        add_subway_row(con, "since2025.csv", "2026-11-01", "2025-01-01")
        add_subway_row(con, "since2025.csv", "2026-12-01", "2025-01-01")
        add_subway_row(con, "since2025.csv", "2026-12-01", "2025-01-02")

    client = FakeClient()
    pub.run(db, client, PROJECT, "US")

    # ...so: 3 rows from 2025.xlsx + 2 from the newest since2025.csv, not 6.
    assert client.loads[0] == (f"{PROJECT}.raw.subway_delays", 5)


def test_force_uploads_everything(db):
    client = FakeClient()
    pub.run(db, client, PROJECT, "US")
    summary = pub.run(db, client, PROJECT, "US", force=True)

    assert summary.uploaded == ["subway_delays", "weather_daily"]


def test_recreate_deletes_first_so_the_expiry_restarts(db):
    client = FakeClient()
    pub.run(db, client, PROJECT, "US")
    client.now = NOW + timedelta(days=50)

    pub.run(db, client, PROJECT, "US", force=True)  # replaces rows: expiry unchanged
    assert client.tables[f"{PROJECT}.raw.weather_daily"].expires == NOW + timedelta(days=60)

    pub.run(db, client, PROJECT, "US", recreate=True)
    assert f"{PROJECT}.raw.weather_daily" in client.deleted
    assert client.tables[f"{PROJECT}.raw.weather_daily"].expires == NOW + timedelta(days=110)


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


def test_expiring_tables_lists_soonest_first():
    client = FakeClient()
    client.add_table(f"{PROJECT}.marts.a", NOW + timedelta(days=10))
    client.add_table(f"{PROJECT}.seeds.b", NOW + timedelta(days=3))
    client.add_table(f"{PROJECT}.marts.c", NOW + timedelta(days=40))

    found = pub.expiring_tables(client, PROJECT, timedelta(days=14), NOW)

    assert [t for t, _ in found] == [f"{PROJECT}.seeds.b", f"{PROJECT}.marts.a"]


# --- plan ------------------------------------------------------------------


def test_plan_full_when_nothing_is_in_bigquery_yet(db):
    result = plan.decide(FakeClient(), db, PROJECT, now=NOW)

    assert result.action == "full"
    assert "missing: raw.subway_delays" in result.reasons


def test_plan_skip_when_nothing_changed(db):
    client = with_dbt_tables(FakeClient())
    pub.run(db, client, PROJECT, "US")

    assert plan.decide(client, db, PROJECT, now=NOW).action == "skip"


def test_plan_update_when_raw_data_changed(db):
    client = with_dbt_tables(FakeClient())
    pub.run(db, client, PROJECT, "US")
    with duckdb.connect(str(db)) as con:
        con.execute("INSERT INTO raw.weather_daily VALUES ('2025-01-02', now())")

    result = plan.decide(client, db, PROJECT, now=NOW)

    assert result.action == "update"
    assert result.reasons == ["changed: raw.weather_daily"]


def test_plan_full_when_a_table_expires_soon(db):
    client = with_dbt_tables(FakeClient(), expires=NOW + timedelta(days=5))
    pub.run(db, client, PROJECT, "US")

    result = plan.decide(client, db, PROJECT, now=NOW)

    assert result.action == "full"
    assert any("marts.rpt_incidents" in r for r in result.reasons)


def test_plan_main_exits_99_on_skip(db, monkeypatch, capsys):
    client = with_dbt_tables(FakeClient())
    pub.run(db, client, PROJECT, "US")
    monkeypatch.setattr(plan.bigquery, "Client", lambda **kwargs: client)

    code = plan.main(["--db", str(db), "--project", PROJECT])

    assert code == plan.SKIP_EXIT_CODE
    assert capsys.readouterr().out.strip().splitlines()[-1] == "skip"
