from datetime import date, timedelta

import duckdb
import pytest

from ttc_delay_pipeline.extract import weather as ex
from ttc_delay_pipeline.load import weather as ld

from .conftest import FakeResponse

TODAY = date(2026, 12, 8)  # latest available = Dec 2


class FakeWeatherApi:
    """Answers Open-Meteo archive requests with made-up but well-formed data."""

    def __init__(self, temp: float = 1.0):
        self.temp = temp
        self.requests: list[tuple[str, str]] = []

    def get(self, url, params=None, timeout=None, **_):
        start = date.fromisoformat(params["start_date"])
        end = date.fromisoformat(params["end_date"])
        self.requests.append((params["start_date"], params["end_date"]))
        days = [(start + timedelta(d)).isoformat() for d in range((end - start).days + 1)]
        daily = {"time": days, **{v: [self.temp] * len(days) for v in ex.DAILY_VARIABLES}}
        daily["snowfall_sum"][0] = None  # the API returns null for missing values
        return FakeResponse(json_body={"latitude": 43.65, "longitude": -79.38, "daily": daily})


def test_plan_fetches_every_year_up_to_latest_available():
    plan = ex.years_to_fetch({"years": {}}, TODAY)
    assert plan[0] == (2014, date(2014, 1, 1), date(2014, 12, 31))
    assert plan[-1] == (2026, date(2026, 1, 1), date(2026, 12, 2))
    assert len(plan) == 13


def test_second_run_same_day_fetches_nothing(tmp_path):
    ex.run(tmp_path, FakeWeatherApi(), today=TODAY, pause=0)
    api = FakeWeatherApi()
    summary = ex.run(tmp_path, api, today=TODAY, pause=0)

    assert summary.fetched == []
    assert api.requests == []


def test_only_current_year_refetched_when_new_days_exist(tmp_path):
    ex.run(tmp_path, FakeWeatherApi(), today=TODAY, pause=0)
    api = FakeWeatherApi()
    summary = ex.run(tmp_path, api, today=TODAY + timedelta(days=3), pause=0)

    assert summary.fetched == [2026]
    assert api.requests == [("2026-01-01", "2026-12-05")]
    # the first download is kept; the new one goes to a new dated folder
    assert (tmp_path / "raw/weather/2026-12-08/toronto_2026.json").exists()
    assert (tmp_path / "raw/weather/2026-12-11/toronto_2026.json").exists()


def test_bad_request_raises_with_api_reason(tmp_path):
    class Rejecting:
        def get(self, *a, **k):
            return FakeResponse(json_body={"error": True, "reason": "Unknown variable"}, status=400)

    with pytest.raises(RuntimeError, match="Unknown variable"):
        ex.run(tmp_path, Rejecting(), today=TODAY, pause=0)


def test_load_is_idempotent_and_keeps_nulls(tmp_path):
    ex.run(tmp_path, FakeWeatherApi(), today=TODAY, pause=0)
    db = tmp_path / "warehouse" / "ttc.duckdb"

    loaded = ld.run(tmp_path, db)
    assert len(loaded) == 13
    assert ld.run(tmp_path, db) == {}

    with duckdb.connect(str(db), read_only=True) as con:
        days, nulls = con.execute(
            "SELECT count(*), count(*) FILTER (WHERE snowfall_sum IS NULL) FROM raw.weather_daily"
        ).fetchone()
    assert days == (date(2026, 12, 2) - date(2014, 1, 1)).days + 1
    assert nulls == 13  # one null per yearly file, stored as NULL not 0
