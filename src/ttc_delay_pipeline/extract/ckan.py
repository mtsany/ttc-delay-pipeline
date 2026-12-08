"""Small client for the City of Toronto's CKAN open data portal.

CKAN is the software behind open.toronto.ca. Every dataset ("package") has a
list of "resources" (the downloadable files). We ask the API for that list
instead of hard-coding download links, because the City changes the links
whenever it republishes a file.
"""

from __future__ import annotations

import logging
import re
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

log = logging.getLogger(__name__)

CKAN_BASE_URL = "https://ckan0.cf.opendata.inter.prod-toronto.ca"

# File formats we load. The portal offers the since-2025 data as CSV, JSON and
# XML; they hold the same rows, so we only take the CSV.
DATA_FORMATS = {"XLSX", "CSV"}

# Documentation files that sit next to the data in the same package.
NON_DATA_NAME = re.compile(r"readme|code", re.IGNORECASE)


def make_session(retries: int = 3) -> requests.Session:
    """HTTP session that retries temporary failures (timeouts, 5xx) with backoff."""
    retry = Retry(
        total=retries,
        backoff_factor=1.0,  # waits 1s, 2s, 4s between attempts
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET",),
    )
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=retry))
    session.headers["User-Agent"] = "ttc-delay-pipeline (portfolio project)"
    return session


def get_package(package_id: str, session: requests.Session, timeout: float = 30) -> dict[str, Any]:
    """Return the package metadata, including its list of resources."""
    url = f"{CKAN_BASE_URL}/api/3/action/package_show"
    response = session.get(url, params={"id": package_id}, timeout=timeout)
    response.raise_for_status()
    body = response.json()
    if not body.get("success"):
        raise RuntimeError(f"CKAN returned success=false for package {package_id!r}")
    return body["result"]


def is_data_resource(resource: dict[str, Any]) -> bool:
    """True for the delay data files; False for docs, duplicate formats and previews.

    Skipped:
    - the readme and the delay-code lookup (documentation, loaded separately)
    - JSON/XML copies of the CSV
    - "datastore dump" entries, which are generated on request and have no
      last_modified date, so we could never tell whether they changed
    """
    fmt = (resource.get("format") or "").upper()
    url = resource.get("url") or ""
    name = resource.get("name") or ""
    return fmt in DATA_FORMATS and "/datastore/dump/" not in url and not NON_DATA_NAME.search(name)


def select_data_resources(resources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    selected = [r for r in resources if is_data_resource(r)]
    log.info("Selected %d of %d resources as data files", len(selected), len(resources))
    return selected


def filename_from_url(url: str) -> str:
    """Use the last part of the download link as the file name.

    e.g. .../download/ttc-subway-delay-2024.xlsx -> ttc-subway-delay-2024.xlsx
    """
    name = url.rstrip("/").rsplit("/", 1)[-1].split("?", 1)[0]
    if not name:
        raise ValueError(f"Cannot get a file name from URL: {url}")
    return name
