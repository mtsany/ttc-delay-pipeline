"""Export the station tables from DuckDB as small JSON files for the station map.

    uv run ttc-export-web          # after `dbt build`

Writes to web/data/ (committed, so GitHub Pages can serve it):

- stations.geojson   one point per station: name, lines, location
- station_stats.json  everything the map's charts need, in compact arrays:

    months  ["2014-01", ...]          years   [2014, ...]
    groups  ["Customers & other", ...] causes [["MUIS", "INJURED/ILL ...", group index], ...]
    stations: {
      "Kennedy": {
        "minutes":   [[per month] per group],   delay minutes
        "incidents": [[per month] per group],   all incidents
        "delayed":   [[per month] per group],   incidents that caused a delay
        "hours":     [[24 values: minutes] per year],
        "causes":    [[[cause index, incidents, minutes], ...] per year]
      }, ...
    }

Arrays line up with `months`, `groups` and `years`, so the browser can add up
any date range, line or cause group without another download. About 1 MB,
or ~150 KB gzipped (GitHub Pages compresses it).
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import UTC, datetime
from pathlib import Path

import duckdb

log = logging.getLogger(__name__)

GROUP_ORDER = [
    "Customers & other",
    "Security",
    "Infrastructure",
    "Train equipment",
    "Operations",
    "Unclassified",
]


def month_keys(con: duckdb.DuckDBPyConnection) -> list[str]:
    first, last = con.execute(
        "SELECT min(month_start), max(month_start) FROM marts.agg_station_month"
    ).fetchone()
    keys, y, m = [], first.year, first.month
    while (y, m) <= (last.year, last.month):
        keys.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return keys


def build_stats(con: duckdb.DuckDBPyConnection) -> dict:
    months = month_keys(con)
    month_ix = {k: i for i, k in enumerate(months)}
    years = list(range(int(months[0][:4]), int(months[-1][:4]) + 1))
    year_ix = {y: i for i, y in enumerate(years)}
    group_ix = {g: i for i, g in enumerate(GROUP_ORDER)}
    names = [r[0] for r in con.execute("SELECT station_name FROM seeds.subway_stations").fetchall()]

    def empty_station() -> dict:
        grid = lambda: [[0] * len(months) for _ in GROUP_ORDER]  # noqa: E731
        return {
            "minutes": grid(),
            "incidents": grid(),
            "delayed": grid(),
            "hours": [[0] * 24 for _ in years],
            "causes": [[] for _ in years],
        }

    stations = {name: empty_station() for name in sorted(names)}

    for name, month, group, incidents, delayed, minutes in con.execute(
        "SELECT station_name, strftime(month_start, '%Y-%m'), cause_group,"
        " incidents, delay_incidents, delay_minutes FROM marts.agg_station_month"
    ).fetchall():
        s, g, m = stations[name], group_ix[group], month_ix[month]
        s["minutes"][g][m] = int(minutes)
        s["incidents"][g][m] = int(incidents)
        s["delayed"][g][m] = int(delayed)

    for name, year, hour, minutes in con.execute(
        "SELECT station_name, delay_year, delay_hour, delay_minutes FROM marts.agg_station_hour"
    ).fetchall():
        stations[name]["hours"][year_ix[int(year)]][int(hour)] = int(minutes)

    causes, cause_ix = [], {}
    for name, year, code, cause, group, incidents, minutes in con.execute(
        "SELECT station_name, delay_year, delay_code, delay_cause, cause_group, incidents,"
        " delay_minutes FROM marts.agg_station_cause ORDER BY delay_code"
    ).fetchall():
        if code not in cause_ix:
            cause_ix[code] = len(causes)
            causes.append([code, cause, group_ix[group]])
        stations[name]["causes"][year_ix[int(year)]].append(
            [cause_ix[code], int(incidents), int(minutes)]
        )

    return {
        "generated": datetime.now(UTC).strftime("%Y-%m-%dT%H:%MZ"),
        "months": months,
        "years": years,
        "groups": GROUP_ORDER,
        "causes": causes,
        "stations": stations,
    }


def build_geojson(con: duckdb.DuckDBPyConnection) -> dict:
    features = []
    for name, lines, lat, lon in con.execute(
        "SELECT station_name, lines, latitude, longitude FROM marts.dim_station"
        " WHERE is_subway_station AND latitude IS NOT NULL ORDER BY station_name"
    ).fetchall():
        features.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [round(float(lon), 6), round(float(lat), 6)],
                },
                "properties": {"name": name, "lines": str(lines).split("/")},
            }
        )
    return {"type": "FeatureCollection", "features": features}


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    log.info("Wrote %s (%s KB)", path, f"{path.stat().st_size / 1024:,.0f}")


def run(db_path: Path, out_dir: Path) -> None:
    with duckdb.connect(str(db_path), read_only=True) as con:
        stats = build_stats(con)
        geo = build_geojson(con)
    missing = sorted(set(stats["stations"]) - {f["properties"]["name"] for f in geo["features"]})
    if missing:
        log.warning("No location for %d stations (left off the map): %s", len(missing), missing)
    write_json(out_dir / "station_stats.json", stats)
    write_json(out_dir / "stations.geojson", geo)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export station data for the web map.")
    parser.add_argument("--db", type=Path, default=Path("data/warehouse/ttc.duckdb"))
    parser.add_argument("--out", type=Path, default=Path("web/data"))
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    run(args.db, args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
