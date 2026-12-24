"""Build station locations and subway line shapes from the TTC's GTFS feed.

    uv run ttc-extract-gtfs                 # download the feed (about 50 MB, by hand)
    uv run ttc-build-station-locations      # this script

Writes:
- dbt/seeds/subway_station_locations.csv   station_name, latitude, longitude
  (joined into dim_station; committed, like the other seeds)
- web/data/subway_lines.geojson            one line shape per subway line, for the map

How: subway trips are the GTFS routes with route_type 1. The stops those
trips serve are platforms; each platform's parent station (or, if it has
none, the average of its platforms) gives the station's location. GTFS names
("Bloor-Yonge Station - Northbound Platform") are matched to our 75 official
names with the same alias table as the delay data (reference/stations.py).

Line 3 (Scarborough RT) closed in July 2023 and is no longer in the feed, so
its five stations get fixed locations from FALLBACK below: the bus stops that
still carry the station's name in the Dec 2026 feed, and Wikipedia's
coordinates for Ellesmere, which has no such stop.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import logging
import re
import sys
import zipfile
from collections import defaultdict
from pathlib import Path

from ttc_delay_pipeline.extract.gtfs import latest_zip
from ttc_delay_pipeline.reference.stations import STATIONS, clean, match_station

log = logging.getLogger(__name__)

SUBWAY_ROUTE_TYPE = "1"
FALLBACK: dict[str, tuple[float, float]] = {
    "Lawrence East": (43.750534, -79.270435),  # GTFS: "Lawrence East Station"
    "Ellesmere": (43.76694, -79.27639),  # Wikipedia, Ellesmere station
    "Midland": (43.770503, -79.271864),  # GTFS: "Midland Ave at Midland Station"
    "Scarborough Centre": (43.774257, -79.258185),  # GTFS: "Scarborough Centre Station"
    "McCowan": (43.774745, -79.251924),  # GTFS: "Bushby Dr at McCowan Rd - McCowan Rt Station"
}


def read_csv(z: zipfile.ZipFile, name: str):
    with z.open(name) as f:
        yield from csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig"))


def official_name(gtfs_name: str) -> str | None:
    base = re.split(r"\s+-\s+", gtfs_name)[0]  # drop " - Northbound Platform" etc.
    name, _ = match_station(clean(base), truncated=False)
    return name


def build(zip_path: Path) -> tuple[dict[str, tuple[float, float]], dict, list[str]]:
    with zipfile.ZipFile(zip_path) as z:
        routes = {
            r["route_id"]: (r["route_short_name"] or r["route_id"]).strip()
            for r in read_csv(z, "routes.txt")
            if r["route_type"].strip() == SUBWAY_ROUTE_TYPE
        }
        trip_route, shape_route = {}, {}
        for t in read_csv(z, "trips.txt"):
            if t["route_id"] in routes:
                trip_route[t["trip_id"]] = routes[t["route_id"]]
                if t.get("shape_id"):
                    shape_route[t["shape_id"]] = routes[t["route_id"]]
        log.info(
            "Subway routes %s: %d trips, %d shapes",
            sorted(set(routes.values())),
            len(trip_route),
            len(shape_route),
        )

        served: set[str] = set()
        for st in read_csv(z, "stop_times.txt"):
            if st["trip_id"] in trip_route:
                served.add(st["stop_id"])

        stops = {s["stop_id"]: s for s in read_csv(z, "stops.txt")}
        points: dict[str, list[tuple[float, float]]] = defaultdict(list)
        unmatched = set()
        for stop_id in served:
            stop = stops[stop_id]
            parent = stops.get(stop.get("parent_station") or "")
            source = parent or stop
            name = official_name(source["stop_name"])
            if name is None:
                unmatched.add(source["stop_name"])
                continue
            points[name].append((float(source["stop_lat"]), float(source["stop_lon"])))

        shapes: dict[str, list[tuple[int, float, float]]] = defaultdict(list)
        for p in read_csv(z, "shapes.txt"):
            if p["shape_id"] in shape_route:
                shapes[p["shape_id"]].append(
                    (
                        int(p["shape_pt_sequence"]),
                        float(p["shape_pt_lon"]),
                        float(p["shape_pt_lat"]),
                    )
                )

    locations = {
        name: (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
        for name, pts in points.items()
    }
    # One shape per line: the one with the most points (the full end-to-end run).
    best: dict[str, str] = {}
    for shape_id, pts in shapes.items():
        line = shape_route[shape_id]
        if line not in best or len(pts) > len(shapes[best[line]]):
            best[line] = shape_id
    lines = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"line": line},
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[round(x, 6), round(y, 6)] for _, x, y in sorted(shapes[sid])],
                },
            }
            for line, sid in sorted(best.items())
        ],
    }
    return locations, lines, sorted(unmatched)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Station locations and line shapes from GTFS.")
    parser.add_argument("--gtfs", type=Path, help="GTFS zip (default: latest download)")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--seeds", type=Path, default=Path("dbt/seeds"))
    parser.add_argument("--web", type=Path, default=Path("web/data"))
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")

    zip_path = args.gtfs or latest_zip(args.data_dir)
    if zip_path is None:
        log.error("No GTFS download found. Run `uv run ttc-extract-gtfs` first.")
        return 1
    locations, lines, unmatched = build(zip_path)
    for name, latlon in FALLBACK.items():
        locations.setdefault(name, latlon)
    if unmatched:
        log.info("GTFS stops not matched to a station (fine if not subway): %s", unmatched)
    missing = sorted(set(STATIONS) - set(locations))
    if missing:
        log.warning("No location for: %s", missing)

    seed = args.seeds / "subway_station_locations.csv"
    with seed.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["station_name", "latitude", "longitude"])
        for name in sorted(locations):
            lat, lon = locations[name]
            w.writerow([name, f"{lat:.6f}", f"{lon:.6f}"])
    args.web.mkdir(parents=True, exist_ok=True)
    (args.web / "subway_lines.geojson").write_text(json.dumps(lines, separators=(",", ":")))
    log.info(
        "Wrote %s (%d stations) and %d line shapes", seed, len(locations), len(lines["features"])
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
