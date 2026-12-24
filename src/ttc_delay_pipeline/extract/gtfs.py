"""Download the TTC's schedule data (GTFS) from the City's open data portal.

    uv run ttc-extract-gtfs

GTFS is the standard format transit agencies publish their schedules in. We
only need two things from it: where each subway station is (stops.txt) and
the shape of each subway line (shapes.txt), for the station map. Station
locations rarely change, so this runs by hand, not daily.

Saved as data/raw/gtfs/<download date>/<file name>. Like the subway delays,
a file is only downloaded when the portal says it changed (data/raw/gtfs/_manifest.json).
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date
from pathlib import Path

import requests

from ttc_delay_pipeline.extract.ckan import filename_from_url, get_package, make_session
from ttc_delay_pipeline.extract.subway import download_file

log = logging.getLogger(__name__)

PACKAGE_ID = "ttc-routes-and-schedules"


def latest_zip(data_dir: Path) -> Path | None:
    """The most recently downloaded GTFS zip, if any."""
    zips = sorted((data_dir / "raw" / "gtfs").glob("*/*.zip"))
    return zips[-1] if zips else None


def run(data_dir: Path, session: requests.Session, run_date: date, force: bool = False) -> Path:
    folder = data_dir / "raw" / "gtfs"
    manifest_file = folder / "_manifest.json"
    manifest = json.loads(manifest_file.read_text()) if manifest_file.exists() else {}

    package = get_package(PACKAGE_ID, session)
    resource = next(r for r in package["resources"] if (r.get("format") or "").upper() == "ZIP")
    modified = resource.get("last_modified")
    existing = latest_zip(data_dir)
    if not force and existing and manifest.get("last_modified") == modified:
        log.info("Unchanged since %s, keeping %s", modified, existing)
        return existing

    dest = folder / run_date.isoformat() / filename_from_url(resource["url"])
    log.info("Downloading %s (about 50 MB)", dest.name)
    sha = download_file(resource["url"], dest, session, timeout=600)
    manifest = {"last_modified": modified, "file": str(dest.relative_to(folder)), "sha256": sha}
    manifest_file.write_text(json.dumps(manifest, indent=2))
    log.info("Saved %s", dest)
    return dest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Download the TTC GTFS schedule data.")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--force", action="store_true", help="download even if unchanged")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    run(args.data_dir, make_session(), date.today(), force=args.force)
    return 0


if __name__ == "__main__":
    sys.exit(main())
