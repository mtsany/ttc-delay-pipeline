"""Download daily Toronto weather from the Open-Meteo historical archive.

Run it from the project folder:

    uv run ttc-extract-weather

Design:
- One request per calendar year, saved unchanged as JSON to
  data/raw/weather/<run date>/toronto_<year>.json.
- data/raw/weather/_manifest.json records, per year, the last date we have.
  Finished years are fetched once; the current year is fetched again only
  when newer days are available. The archive runs about 5 days behind, so
  we only ask for dates up to LATENCY_DAYS ago.
- Mean temperature is not requested; dbt computes it from max and min.

Data: Open-Meteo (https://open-meteo.com), ERA5 reanalysis, CC BY 4.0.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import requests

from ttc_delay_pipeline.extract.ckan import make_session

log = logging.getLogger(__name__)

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
SOURCE = "weather"
MANIFEST_NAME = "_manifest.json"

# Downtown Toronto (near Union / City Hall). The subway is ~40 km end to end;
# one point is enough to answer "do bad-weather days have more delays?".
LATITUDE = 43.6532
LONGITUDE = -79.3832
TIMEZONE = "America/Toronto"

FIRST_DATE = date(2014, 1, 1)  # first day of the subway data
LATENCY_DAYS = 6  # archive is ~5 days behind; one day of margin
DAILY_VARIABLES = [
    "temperature_2m_max",
    "temperature_2m_min",
    "precipitation_sum",  # mm, rain + melted snow
    "rain_sum",  # mm
    "snowfall_sum",  # cm
    "wind_speed_10m_max",  # km/h
]
PAUSE_SECONDS = 1.0  # be polite to a free API


@dataclass
class RunSummary:
    fetched: list[int] = field(default_factory=list)
    skipped: list[int] = field(default_factory=list)


# ---------------------------------------------------------------- manifest --


def manifest_path(data_dir: Path) -> Path:
    return data_dir / "raw" / SOURCE / MANIFEST_NAME


def load_manifest(data_dir: Path) -> dict[str, Any]:
    path = manifest_path(data_dir)
    if not path.exists():
        return {"location": [LATITUDE, LONGITUDE], "years": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def save_manifest(data_dir: Path, manifest: dict[str, Any]) -> None:
    path = manifest_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


# ---------------------------------------------------------------- planning --


def latest_available(today: date) -> date:
    return today - timedelta(days=LATENCY_DAYS)


def years_to_fetch(manifest: dict[str, Any], today: date) -> list[tuple[int, date, date]]:
    """(year, start, end) for each year that is new or has newer days available."""
    last = latest_available(today)
    plan = []
    for year in range(FIRST_DATE.year, last.year + 1):
        start = max(FIRST_DATE, date(year, 1, 1))
        end = min(date(year, 12, 31), last)
        have = manifest["years"].get(str(year))
        if have and date.fromisoformat(have["end_date"]) >= end:
            continue
        plan.append((year, start, end))
    return plan


# ---------------------------------------------------------------- download --


def fetch(session: requests.Session, start: date, end: date, timeout: float = 60) -> dict:
    params = {
        "latitude": LATITUDE,
        "longitude": LONGITUDE,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "daily": ",".join(DAILY_VARIABLES),
        "timezone": TIMEZONE,
    }
    response = session.get(ARCHIVE_URL, params=params, timeout=timeout)
    if response.status_code == 400:
        # Open-Meteo explains bad requests in the body, e.g. an unknown variable.
        raise RuntimeError(f"Open-Meteo rejected the request: {response.json().get('reason')}")
    response.raise_for_status()
    body = response.json()
    days = body.get("daily", {}).get("time")
    if not days:
        raise RuntimeError(f"No daily data returned for {start}..{end}")
    log.debug("Got %d days for %s..%s", len(days), start, end)
    return body


def save_json(body: dict, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    tmp.write_text(json.dumps(body), encoding="utf-8")
    os.replace(tmp, dest)


# --------------------------------------------------------------------- run --


def run(
    data_dir: Path,
    session: requests.Session,
    today: date | None = None,
    pause: float = PAUSE_SECONDS,
) -> RunSummary:
    today = today or date.today()
    manifest = load_manifest(data_dir)
    summary = RunSummary()
    plan = years_to_fetch(manifest, today)
    summary.skipped = [
        y
        for y in range(FIRST_DATE.year, latest_available(today).year + 1)
        if y not in {p[0] for p in plan}
    ]

    for i, (year, start, end) in enumerate(plan):
        if i:
            time.sleep(pause)
        body = fetch(session, start, end)
        dest = data_dir / "raw" / SOURCE / today.isoformat() / f"toronto_{year}.json"
        save_json(body, dest)
        manifest["years"][str(year)] = {
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "days": len(body["daily"]["time"]),
            "path": dest.relative_to(data_dir).as_posix(),
            "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        save_manifest(data_dir, manifest)
        log.info("Saved %s (%s to %s)", dest.relative_to(data_dir).as_posix(), start, end)
        summary.fetched.append(year)

    log.info("Done: %d years fetched, %d up to date", len(summary.fetched), len(summary.skipped))
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Download daily Toronto weather.")
    parser.add_argument("--data-dir", type=Path, default=Path("data"), help="default: ./data")
    parser.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    try:
        run(args.data_dir, make_session())
    except (requests.RequestException, RuntimeError) as exc:
        log.error("Weather download failed: %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
