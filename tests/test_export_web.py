"""Tests for the station map export (web/data JSON), on a tiny fake warehouse."""

import json
from pathlib import Path

import duckdb

from ttc_delay_pipeline.export import web


def make_warehouse(path: Path) -> None:
    with duckdb.connect(str(path)) as con:
        con.execute("CREATE SCHEMA seeds; CREATE SCHEMA marts")
        con.execute(
            "CREATE TABLE seeds.subway_stations AS SELECT * FROM (VALUES "
            "('Kennedy', '2/3'), ('Union', '1')) t(station_name, lines)"
        )
        con.execute(
            "CREATE TABLE marts.dim_station AS SELECT * FROM (VALUES "
            "('Kennedy', '2/3', true, 43.73, -79.26), ('Union', '1', true, 43.65, -79.38),"
            "('Davisville Yard', NULL, false, NULL, NULL))"
            " t(station_name, lines, is_subway_station, latitude, longitude)"
        )
        con.execute(
            "CREATE TABLE marts.agg_station_month AS SELECT * FROM (VALUES "
            "('Kennedy', DATE '2025-01-01', 'Security', 3, 2, 10),"
            "('Kennedy', DATE '2025-03-01', 'Operations', 1, 1, 4),"
            "('Union', DATE '2025-02-01', 'Security', 2, 0, 0))"
            " t(station_name, month_start, cause_group, incidents, delay_incidents,"
            " delay_minutes)"
        )
        con.execute(
            "CREATE TABLE marts.agg_station_hour AS SELECT * FROM (VALUES "
            "('Kennedy', 2025, 8, 3, 14)) t(station_name, delay_year, delay_hour,"
            " incidents, delay_minutes)"
        )
        con.execute(
            "CREATE TABLE marts.agg_station_cause AS SELECT * FROM (VALUES "
            "('Kennedy', 2025, 'SUDP', 'DISORDERLY PATRON', 'Security', 3, 10),"
            "('Union', 2025, 'SUDP', 'DISORDERLY PATRON', 'Security', 2, 0))"
            " t(station_name, delay_year, delay_code, delay_cause, cause_group,"
            " incidents, delay_minutes)"
        )


def test_export_writes_aligned_arrays(tmp_path):
    db = tmp_path / "w.duckdb"
    make_warehouse(db)
    web.run(db, tmp_path / "out")

    stats = json.loads((tmp_path / "out" / "station_stats.json").read_text())
    assert stats["months"] == ["2025-01", "2025-02", "2025-03"]  # gap-free, first to last
    assert stats["years"] == [2025]
    sec, ops = stats["groups"].index("Security"), stats["groups"].index("Operations")

    k = stats["stations"]["Kennedy"]
    assert k["minutes"][sec] == [10, 0, 0]
    assert k["minutes"][ops] == [0, 0, 4]
    assert k["delayed"][sec] == [2, 0, 0]
    assert k["hours"][0][8] == 14
    assert stats["causes"] == [["SUDP", "DISORDERLY PATRON", sec]]  # listed once, shared
    assert k["causes"][0] == [[0, 3, 10]]


def test_geojson_has_only_subway_stations_with_lines_split(tmp_path):
    db = tmp_path / "w.duckdb"
    make_warehouse(db)
    web.run(db, tmp_path / "out")

    geo = json.loads((tmp_path / "out" / "stations.geojson").read_text())
    props = {f["properties"]["name"]: f["properties"] for f in geo["features"]}
    assert set(props) == {"Kennedy", "Union"}  # the yard is left out
    assert props["Kennedy"]["lines"] == ["2", "3"]
    kennedy = next(f for f in geo["features"] if f["properties"]["name"] == "Kennedy")
    assert kennedy["geometry"]["coordinates"] == [-79.26, 43.73]  # GeoJSON is lon, lat
