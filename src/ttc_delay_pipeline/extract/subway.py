"""Download the TTC subway delay files from the City of Toronto portal.

Run it from the project folder:

    uv run python -m ttc_delay_pipeline.extract.subway
    uv run ttc-extract-subway            # same thing, via the script entry point

Design:
- Raw files are never overwritten. Each run that finds something new writes to
  data/raw/subway/<run date>/, so every version the City published is kept.
- data/raw/subway/_manifest.json records what we already have (per resource:
  last_modified, file hash, local path). A second run with no changes on the
  portal downloads nothing.
- Change detection has two layers: first the portal's last_modified date
  (cheap, no download), then a SHA-256 hash of the file (catches cases where
  the date changed but the content didn't).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import sys
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import requests

from ttc_delay_pipeline.extract.ckan import (
    filename_from_url,
    get_package,
    make_session,
    select_data_resources,
)

log = logging.getLogger(__name__)

PACKAGE_ID = "ttc-subway-delay-data"
SOURCE = "subway"
MANIFEST_NAME = "_manifest.json"
CHUNK_SIZE = 1024 * 1024  # 1 MB


@dataclass
class RunSummary:
    downloaded: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)  # last_modified unchanged
    unchanged_content: list[str] = field(default_factory=list)  # new date, same bytes


# ---------------------------------------------------------------- manifest --


def manifest_path(data_dir: Path) -> Path:
    return data_dir / "raw" / SOURCE / MANIFEST_NAME


def load_manifest(data_dir: Path) -> dict[str, Any]:
    path = manifest_path(data_dir)
    if not path.exists():
        return {"package_id": PACKAGE_ID, "resources": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def save_manifest(data_dir: Path, manifest: dict[str, Any]) -> None:
    """Write to a temp file, then swap it in, so a crash can't leave half a manifest."""
    path = manifest_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


# ---------------------------------------------------------------- download --


def run_folder(data_dir: Path, run_date: date) -> Path:
    return data_dir / "raw" / SOURCE / run_date.isoformat()


def download_file(url: str, dest: Path, session: requests.Session, timeout: float = 120) -> str:
    """Stream url to dest and return its SHA-256.

    Writes to dest + ".part" first and renames at the end, so an interrupted
    download never looks like a finished file.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    sha = hashlib.sha256()
    with session.get(url, stream=True, timeout=timeout) as response:
        response.raise_for_status()
        with part.open("wb") as f:
            for chunk in response.iter_content(CHUNK_SIZE):
                f.write(chunk)
                sha.update(chunk)
    os.replace(part, dest)
    return sha.hexdigest()


def needs_download(resource: dict[str, Any], previous: dict[str, Any] | None) -> bool:
    if previous is None:
        return True
    current = resource.get("last_modified")
    # No date from the portal: we can't tell, so download and compare hashes.
    return current is None or current != previous.get("last_modified")


# --------------------------------------------------------------------- run --


def run(
    data_dir: Path,
    session: requests.Session,
    run_date: date | None = None,
    force: bool = False,
) -> RunSummary:
    run_date = run_date or date.today()
    manifest = load_manifest(data_dir)
    known: dict[str, Any] = manifest["resources"]
    summary = RunSummary()

    package = get_package(PACKAGE_ID, session)
    for resource in select_data_resources(package["resources"]):
        rid, name = resource["id"], resource["name"]
        previous = known.get(rid)

        if not force and not needs_download(resource, previous):
            log.info("Skip (unchanged on portal): %s", name)
            summary.skipped.append(name)
            continue

        dest = run_folder(data_dir, run_date) / filename_from_url(resource["url"])
        log.info("Downloading: %s -> %s", name, dest.relative_to(data_dir).as_posix())
        sha = download_file(resource["url"], dest, session)

        if previous is not None and previous.get("sha256") == sha:
            # Portal date moved but the bytes are identical: keep the old copy.
            dest.unlink()
            previous["last_modified"] = resource.get("last_modified")
            log.info("Same content as %s, discarded new copy", previous["path"])
            summary.unchanged_content.append(name)
        else:
            known[rid] = {
                "name": name,
                "format": resource.get("format"),
                "url": resource["url"],
                "last_modified": resource.get("last_modified"),
                "sha256": sha,
                "bytes": dest.stat().st_size,
                "path": dest.relative_to(data_dir).as_posix(),
                "downloaded_at": datetime.now(UTC).isoformat(timespec="seconds"),
            }
            summary.downloaded.append(name)

        save_manifest(data_dir, manifest)  # after every file, so progress survives a crash

    folder = run_folder(data_dir, run_date)
    if folder.exists() and not any(folder.iterdir()):
        folder.rmdir()  # nothing new today: don't leave an empty dated folder

    log.info(
        "Done: %d downloaded, %d skipped, %d same content",
        len(summary.downloaded),
        len(summary.skipped),
        len(summary.unchanged_content),
    )
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Download TTC subway delay files.")
    parser.add_argument("--data-dir", type=Path, default=Path("data"), help="default: ./data")
    parser.add_argument("--force", action="store_true", help="re-download everything")
    parser.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    try:
        run(args.data_dir, make_session(), force=args.force)
    except requests.RequestException as exc:
        log.error("Network error talking to the portal: %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
