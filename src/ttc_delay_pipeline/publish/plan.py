"""Decide what the weekly BigQuery job needs to do, and print the answer.

    uv run ttc-plan-bigquery

Prints one word as the last line of output:

- full    a table is missing, or one expires within the margin (default 14 days).
          Publish with --recreate and run dbt with --full-refresh, so every
          table is created again and gets a fresh 60-day sandbox expiry.
- update  the raw data changed since the last upload. Publish, then dbt build.
- skip    nothing changed and nothing is close to expiring. Exits with code 99,
          which Airflow's BashOperator treats as "skipped", so the rest of the
          weekly run is skipped too.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import duckdb
from google.api_core.exceptions import NotFound
from google.cloud import bigquery

from ttc_delay_pipeline.publish import bigquery as pub

log = logging.getLogger(__name__)

SKIP_EXIT_CODE = 99  # Airflow's BashOperator marks the task "skipped" on this code
# Tables that must exist for the dashboard to work.
REQUIRED = [
    "raw.subway_delays",
    "raw.weather_daily",
    "marts.rpt_incidents",
    "marts.agg_daily_delays",
]


@dataclass
class Plan:
    action: str  # "full", "update" or "skip"
    reasons: list[str] = field(default_factory=list)


def decide(
    client: bigquery.Client,
    db_path: Path,
    project: str,
    margin: timedelta = timedelta(days=14),
    now: datetime | None = None,
) -> Plan:
    reasons = []
    for name in REQUIRED:
        try:
            client.get_table(f"{project}.{name}")
        except NotFound:
            reasons.append(f"missing: {name}")
    for table_id, expires in pub.expiring_tables(client, project, margin, now):
        reasons.append(f"expires {expires:%Y-%m-%d}: {table_id}")
    if reasons:
        return Plan("full", reasons)

    with duckdb.connect(str(db_path), read_only=True) as con:
        for table in pub.TABLES:
            table_id = f"{project}.{pub.RAW_DATASET}.{table}"
            if pub.current_fingerprint(client, table_id) != pub.fingerprint(con, table):
                reasons.append(f"changed: raw.{table}")
    if reasons:
        return Plan("update", reasons)
    return Plan("skip", ["no new data, and nothing expires soon"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Decide what the weekly BigQuery run does.")
    parser.add_argument("--db", type=Path, default=Path("data/warehouse/ttc.duckdb"))
    parser.add_argument("--project", default=os.environ.get("TTC_GCP_PROJECT", pub.DEFAULT_PROJECT))
    parser.add_argument(
        "--location", default=os.environ.get("TTC_BQ_LOCATION", pub.DEFAULT_LOCATION)
    )
    parser.add_argument(
        "--margin-days",
        type=int,
        default=14,
        help="rebuild everything when a table expires within this many days",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    client = bigquery.Client(project=args.project, location=args.location)
    plan = decide(client, args.db, args.project, timedelta(days=args.margin_days))
    for reason in plan.reasons:
        log.info("%s", reason)
    print(plan.action)  # last line of stdout: Airflow passes it to the next tasks
    return SKIP_EXIT_CODE if plan.action == "skip" else 0


if __name__ == "__main__":
    sys.exit(main())
