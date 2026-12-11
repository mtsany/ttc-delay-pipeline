from datetime import datetime
from pathlib import Path

import duckdb
import pandas as pd
import pytest

from ttc_delay_pipeline.load.subway import DDL, find_raw_files, read_file, run

HEADER = [
    "Date",
    "Time",
    "Day",
    "Station",
    "Code",
    "Min Delay",
    "Min Gap",
    "Bound",
    "Line",
    "Vehicle",
]


def _rows(n: int, day: str) -> list[list]:
    return [
        [day, f"0{i}:15", "Monday", "KIPLING STATION", "MUSAN", 5, 9, "E", "BD", 5000 + i]
        for i in range(n)
    ]


def write_csv(path: Path, rows: list[list]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows, columns=HEADER).to_csv(path, index=False)


def write_xlsx(path: Path, sheets: dict[str, list[list]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(path) as writer:
        for name, rows in sheets.items():
            df = pd.DataFrame(rows, columns=HEADER)
            df["Date"] = pd.to_datetime(df["Date"])  # Excel files store real dates
            df.to_excel(writer, sheet_name=name, index=False)


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    day1 = tmp_path / "raw" / "subway" / "2026-12-01"
    write_xlsx(
        day1 / "ttc-subway-delay-2019.xlsx",
        {"Jan 19": _rows(3, "2019-01-07"), "Feb 19": _rows(2, "2019-02-04")},
    )
    write_csv(day1 / "ttc-subway-delay-data-since-2025.csv", _rows(4, "2025-01-06"))
    (day1 / "half-done.csv.part").write_text("ignore me")
    return tmp_path


def count(db: Path, sql: str):
    with duckdb.connect(str(db), read_only=True) as con:
        return con.execute(sql).fetchall()


def test_reads_every_excel_sheet_as_text_with_iso_dates(data_dir):
    path = data_dir / "raw/subway/2026-12-01/ttc-subway-delay-2019.xlsx"
    df = read_file(path)

    assert len(df) == 5
    assert df["_sheet"].tolist() == ["Jan 19"] * 3 + ["Feb 19"] * 2
    assert df["date"].iloc[0] == "2019-01-07"  # not "2019-01-07 00:00:00"
    assert df["vehicle"].iloc[0] == "5000"  # numbers kept as text in the raw layer


def test_ignores_partial_downloads(data_dir):
    names = [p.name for p in find_raw_files(data_dir)]
    assert names == ["ttc-subway-delay-2019.xlsx", "ttc-subway-delay-data-since-2025.csv"]


def test_loads_all_rows_with_metadata(data_dir):
    db = data_dir / "warehouse" / "ttc.duckdb"
    loaded = run(data_dir, db)

    assert sum(loaded.values()) == 9
    rows = count(
        db,
        "SELECT _source_name, _downloaded_on, count(*) FROM raw.subway_delays "
        "GROUP BY ALL ORDER BY 1",
    )
    assert rows == [
        ("ttc-subway-delay-2019.xlsx", datetime(2026, 12, 1).date(), 5),
        ("ttc-subway-delay-data-since-2025.csv", datetime(2026, 12, 1).date(), 4),
    ]


def test_second_run_loads_nothing(data_dir):
    db = data_dir / "warehouse" / "ttc.duckdb"
    run(data_dir, db)
    assert run(data_dir, db) == {}
    assert count(db, "SELECT count(*) FROM raw.subway_delays") == [(9,)]


def test_new_file_version_is_added_alongside_the_old_one(data_dir):
    db = data_dir / "warehouse" / "ttc.duckdb"
    run(data_dir, db)

    # Next month the City republishes since-2025 with one more row.
    day2 = data_dir / "raw" / "subway" / "2027-01-02"
    write_csv(day2 / "ttc-subway-delay-data-since-2025.csv", _rows(5, "2025-01-06"))
    loaded = run(data_dir, db)

    assert loaded == {"raw/subway/2027-01-02/ttc-subway-delay-data-since-2025.csv": 5}
    versions = count(
        db,
        "SELECT _downloaded_on, count(*) FROM raw.subway_delays "
        "WHERE _source_name LIKE '%since-2025%' GROUP BY 1 ORDER BY 1",
    )
    assert [n for _, n in versions] == [4, 5]  # both versions kept; staging picks the latest


def test_failed_file_leaves_no_rows_behind(data_dir):
    db = data_dir / "warehouse" / "ttc.duckdb"
    bad = data_dir / "raw/subway/2026-12-01/broken.csv"
    pd.DataFrame({"Date": ["2025-01-01"], "Oops": ["x"]}).to_csv(bad, index=False)

    with pytest.raises(ValueError, match="Missing expected columns"):
        run(data_dir, db)
    assert count(
        db, "SELECT count(*) FROM raw.subway_delays WHERE _source_name = 'broken.csv'"
    ) == [(0,)]


def test_old_column_name_is_migrated(data_dir):
    """Databases created before the rename get _file_version -> _downloaded_on."""
    db = data_dir / "warehouse" / "ttc.duckdb"
    db.parent.mkdir(parents=True)
    with duckdb.connect(str(db)) as con:
        con.execute(DDL.replace("_downloaded_on", "_file_version"))  # the old schema

    run(data_dir, db)  # the loader migrates before loading

    cols = [r[0] for r in count(db, "DESCRIBE raw.subway_delays")]
    assert "_downloaded_on" in cols and "_file_version" not in cols
