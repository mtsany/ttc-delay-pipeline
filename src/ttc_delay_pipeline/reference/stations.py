"""Map the free-text Station column to real TTC subway stations.

The source has ~2,200 spellings for ~75 stations: platform tags ("ST GEORGE
YUS"), renamed stations ("DUNDAS" -> TMU), names cut off at 22 characters
("PIONEER VILLAGE STATIO"), plus rows that are not a station at all (yards,
whole lines, stretches between two stations).

This script reads every distinct spelling from DuckDB and writes the dbt seed
dbt/seeds/station_lookup.csv (station_raw -> station_name, location_type,
match_method). dbt joins on it in staging. Rerun it when the coverage test
warns that new spellings have appeared:

    uv run ttc-build-station-lookup

Deliberately rule-based, not fuzzy: fuzzy matching confuses near-twins like
Dundas / Dundas West or Lawrence / Lawrence West / Lawrence East.
"""

from __future__ import annotations

import argparse
import csv
import logging
import re
import sys
from pathlib import Path

import duckdb

log = logging.getLogger(__name__)

# Official name -> (lines, spellings seen in the data after clean-up).
# Platform tags are kept where they change the meaning ("YONGE SHP" is
# Sheppard-Yonge, "YONGE BD" is Bloor-Yonge).
STATIONS: dict[str, tuple[str, list[str]]] = {
    # Line 1 Yonge-University
    "Vaughan Metropolitan Centre": ("1", ["VAUGHAN METROPOLITAN CENTRE", "VAUGHAN MC", "VMC"]),
    "Highway 407": ("1", ["HIGHWAY 407"]),
    "Pioneer Village": ("1", ["PIONEER VILLAGE"]),
    "York University": ("1", ["YORK UNIVERSITY"]),
    "Finch West": ("1", ["FINCH WEST"]),
    "Downsview Park": ("1", ["DOWNSVIEW PARK"]),
    "Sheppard West": ("1", ["SHEPPARD WEST", "DOWNSVIEW"]),
    "Wilson": ("1", ["WILSON"]),
    "Yorkdale": ("1", ["YORKDALE"]),
    "Lawrence West": ("1", ["LAWRENCE WEST"]),
    "Glencairn": ("1", ["GLENCAIRN"]),
    "Cedarvale": ("1", ["CEDARVALE", "EGLINTON WEST"]),
    "St Clair West": ("1", ["ST CLAIR WEST"]),
    "Dupont": ("1", ["DUPONT"]),
    "Museum": ("1", ["MUSEUM"]),
    "Queen's Park": ("1", ["QUEEN'S PARK", "QUEENS PARK"]),
    "St Patrick": ("1", ["ST PATRICK"]),
    "Osgoode": ("1", ["OSGOODE"]),
    "St Andrew": ("1", ["ST ANDREW"]),
    "Union": ("1", ["UNION"]),
    "King": ("1", ["KING"]),
    "Queen": ("1", ["QUEEN"]),
    "TMU": ("1", ["TMU", "DUNDAS"]),
    "College": ("1", ["COLLEGE"]),
    "Wellesley": ("1", ["WELLESLEY"]),
    "Rosedale": ("1", ["ROSEDALE"]),
    "Summerhill": ("1", ["SUMMERHILL"]),
    "St Clair": ("1", ["ST CLAIR"]),
    "Davisville": ("1", ["DAVISVILLE"]),
    "Eglinton": ("1", ["EGLINTON"]),
    "Lawrence": ("1", ["LAWRENCE"]),
    "York Mills": ("1", ["YORK MILLS"]),
    "North York Centre": ("1", ["NORTH YORK CENTRE", "NORTH YORK CTR", "NORTH YORK CENTER"]),
    "Finch": ("1", ["FINCH"]),
    # Interchanges
    "Sheppard-Yonge": (
        "1/4",
        [
            "SHEPPARD YONGE",
            "SHEPPARD",
            "YONGE SHP",
            "YONGE SHEP",
            "SHEPPARD YU",
            "YONGE AND SHEPPARD",
        ],
    ),
    "Bloor-Yonge": (
        "1/2",
        ["BLOOR YONGE", "BLOOR", "YONGE BD", "YONGE", "YONGE AND BLOOR", "BLOOR AND YONGE"],
    ),
    "St George": ("1/2", ["ST GEORGE"]),
    "Spadina": ("1/2", ["SPADINA"]),
    "Kennedy": ("2/3", ["KENNEDY"]),
    # Line 2 Bloor-Danforth
    "Kipling": ("2", ["KIPLING"]),
    "Islington": ("2", ["ISLINGTON"]),
    "Royal York": ("2", ["ROYAL YORK"]),
    "Old Mill": ("2", ["OLD MILL"]),
    "Jane": ("2", ["JANE"]),
    "Runnymede": ("2", ["RUNNYMEDE"]),
    "High Park": ("2", ["HIGH PARK"]),
    "Keele": ("2", ["KEELE"]),
    "Dundas West": ("2", ["DUNDAS WEST"]),
    "Lansdowne": ("2", ["LANSDOWNE"]),
    "Dufferin": ("2", ["DUFFERIN"]),
    "Ossington": ("2", ["OSSINGTON"]),
    "Christie": ("2", ["CHRISTIE"]),
    "Bathurst": ("2", ["BATHURST"]),
    "Bay": ("2", ["BAY", "BAY LOWER"]),
    "Sherbourne": ("2", ["SHERBOURNE"]),
    "Castle Frank": ("2", ["CASTLE FRANK"]),
    "Broadview": ("2", ["BROADVIEW"]),
    "Chester": ("2", ["CHESTER"]),
    "Pape": ("2", ["PAPE"]),
    "Donlands": ("2", ["DONLANDS"]),
    "Greenwood": ("2", ["GREENWOOD"]),
    "Coxwell": ("2", ["COXWELL"]),
    "Woodbine": ("2", ["WOODBINE"]),
    "Main Street": ("2", ["MAIN STREET", "MAIN ST"]),
    "Victoria Park": ("2", ["VICTORIA PARK"]),
    "Warden": ("2", ["WARDEN"]),
    # Line 3 Scarborough (closed 2023)
    "Lawrence East": ("3", ["LAWRENCE EAST"]),
    "Ellesmere": ("3", ["ELLESMERE"]),
    "Midland": ("3", ["MIDLAND"]),
    "Scarborough Centre": (
        "3",
        [
            "SCARBOROUGH CENTRE",
            "SCARBOROUGH CTR",
            "SCARB CTR",
            "SCARBOROUGH CENTER",
            "SCARB CENTRE",
        ],
    ),
    "McCowan": ("3", ["MCCOWAN"]),
    # Line 4 Sheppard
    "Bayview": ("4", ["BAYVIEW"]),
    "Bessarion": ("4", ["BESSARION"]),
    "Leslie": ("4", ["LESLIE"]),
    "Don Mills": ("4", ["DON MILLS"]),
}

ALIASES = {alias: name for name, (_, aliases) in STATIONS.items() for alias in aliases}

# Yards, buildings, work areas and track sections: real places, but not stations.
FACILITY = re.compile(
    r"\b(YARD|HOSTLER|CARHOUSE|CAR HOUSE|WYE|PORTAL|TRANSIT CONTROL|TORONTO TRANSIT COMMIS|"
    r"SHOPS?|BUILD ?UP|DIVISION|BUILDING|GARAGE|COMPLEX|CENTRE TRACK|POCKET|TAIL TRACK|"
    r"MIGRATION|BUS TERMINAL|TRACK LEVEL)\b"
)
# Incidents logged against a whole line or the whole system.
LINE_WIDE = re.compile(
    r"\b(LINE|SUBWAY|SYSTEM|SYSTEMWIDE|SYSTEM WIDE|VARIOUS|ALL STATIONS|UNIVERSITY AND|"
    r"YONGE UNIVERSITY|BLOOR DANFORTH|SRT|RAPID TRAN\w*)\b"
)
STATION_WORD = re.compile(r"\b(STATION|STATIO|STATI|STAT|STA|STN|PLATFORM|PLATFOR|PLAT|PL)\b.*$")
LINE_TAG = re.compile(r"\b(BD|YU|YUS|SHP|SRT|L1|L2|L4)\b")
SOURCE_WIDTH = 22  # the source truncates station names at 22 characters


def clean(raw: str) -> str:
    s = raw.upper().replace("-", " ").replace("/", " ").replace(".", " ")
    s = re.sub(r"\(.*?\)", " ", s)  # "(IN TUNNEL)"
    s = re.sub(r"[^A-Z0-9' ]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def match_station(text: str, truncated: bool) -> tuple[str | None, str]:
    """Return (station name, method) for one cleaned name, or (None, '')."""
    base = STATION_WORD.sub("", text).strip()
    for key, method in ((base, "exact"), (LINE_TAG.sub("", base).strip(), "exact_no_line_tag")):
        key = re.sub(r"\s+", " ", key)
        if key in ALIASES:
            return ALIASES[key], method
    if truncated:
        # "PIONEER VILLAGE STATIO": accept a prefix only if it fits exactly one station.
        stem = re.sub(r"\s+", " ", LINE_TAG.sub("", base)).strip()
        hits = {
            name for alias, name in ALIASES.items() if alias.startswith(stem) and len(stem) >= 4
        }
        if len(hits) == 1:
            return hits.pop(), "truncated_prefix"
    return None, ""


def classify(raw: str) -> tuple[str | None, str, str]:
    """(station_name or None, location_type, match_method) for one raw spelling."""
    text = clean(raw)
    truncated = len(raw) >= SOURCE_WIDTH

    if FACILITY.search(text):
        return None, "facility", "facility_keyword"

    # "UNION STATION TO KING", "MCCOWAN STATION TO KEN": credit the first station.
    if re.search(r"\bTO\b", text):
        first = re.split(r"\bTO\b", text, maxsplit=1)[0].strip()
        name, _ = match_station(first, truncated=False)
        if name:
            return name, "between_stations", "segment_first_station"

    name, method = match_station(text, truncated)
    if name:
        return name, "station", method

    if LINE_WIDE.search(text):
        return None, "line_wide", "line_keyword"
    return None, "unknown", "unmatched"


def build(db_path: Path, out_path: Path) -> dict[str, float]:
    with duckdb.connect(str(db_path), read_only=True) as con:
        rows = con.execute(
            "SELECT station, count(*) FROM raw.subway_delays "
            "WHERE station IS NOT NULL GROUP BY station ORDER BY 2 DESC"
        ).fetchall()

    out_path.parent.mkdir(parents=True, exist_ok=True)
    totals: dict[str, int] = {}
    with out_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["station_raw", "station_name", "location_type", "match_method"])
        for raw, n in rows:
            name, loc, method = classify(raw)
            w.writerow([raw, name or "", loc, method])
            totals[loc] = totals.get(loc, 0) + n

    total = sum(totals.values())
    share = {k: round(v / total * 100, 2) for k, v in sorted(totals.items())}
    log.info("Wrote %d spellings to %s", len(rows), out_path)
    log.info("Share of incidents by location type (%%): %s", share)
    return share


def write_stations_seed(out_path: Path) -> None:
    with out_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["station_name", "lines"])
        for name, (lines, _) in sorted(STATIONS.items()):
            w.writerow([name, lines])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Rebuild the station lookup seed for dbt.")
    parser.add_argument("--db", type=Path, default=Path("data/warehouse/ttc.duckdb"))
    parser.add_argument("--seeds", type=Path, default=Path("dbt/seeds"))
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    write_stations_seed(args.seeds / "subway_stations.csv")
    build(args.db, args.seeds / "station_lookup.csv")
    return 0


if __name__ == "__main__":
    sys.exit(main())
