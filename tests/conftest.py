"""Shared test helpers.

Tests never touch the internet. FakeSession stands in for requests.Session and
serves the saved API response in tests/fixtures/ plus fake file contents.
The fixture is a trimmed copy of the real package_show response (resource ids,
names, formats, dates and URLs as listed on the portal in Nov 2026).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


class FakeResponse:
    def __init__(self, body: bytes = b"", json_body: dict | None = None, status: int = 200):
        self._body = body
        self._json = json_body
        self.status_code = status

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            import requests

            raise requests.HTTPError(f"HTTP {self.status_code}")

    def json(self) -> dict:
        return self._json

    def iter_content(self, chunk_size: int):
        for i in range(0, len(self._body), chunk_size):
            yield self._body[i : i + chunk_size]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeSession:
    """Serves package_show from a dict and file downloads from url -> bytes."""

    def __init__(self, package: dict, files: dict[str, bytes]):
        self.package = package
        self.files = files
        self.downloaded: list[str] = []

    def get(self, url, params=None, stream=False, timeout=None):
        if url.endswith("/api/3/action/package_show"):
            return FakeResponse(json_body=self.package)
        self.downloaded.append(url)
        if url not in self.files:
            return FakeResponse(status=404)
        return FakeResponse(body=self.files[url])


@pytest.fixture
def package_response() -> dict:
    return json.loads((FIXTURES / "package_show_subway.json").read_text(encoding="utf-8"))


@pytest.fixture
def make_fake_session(package_response):
    """Factory: build a FakeSession where every data URL returns some bytes."""

    def _make(package: dict | None = None, content: bytes = b"v1") -> FakeSession:
        package = copy.deepcopy(package or package_response)
        files = {r["url"]: content + r["id"].encode() for r in package["result"]["resources"]}
        return FakeSession(package, files)

    return _make
