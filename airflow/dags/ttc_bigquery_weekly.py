"""
### TTC → BigQuery (weekly)

Every Sunday morning: copy the raw tables to BigQuery and rebuild the dbt
models there, which the Looker Studio dashboard reads.

```
plan ─> publish ─> dbt_build_bigquery
```

- `plan` decides what is needed and prints one word:
  - **skip**: nothing changed and nothing expires soon. The task ends as
    "skipped" (exit code 99) and so do the other two. This costs nothing.
  - **update**: new raw data. Upload the changed tables, then `dbt build`.
  - **full**: a table is missing or expires within 14 days (the free sandbox
    deletes tables 60 days after they are created). Every table is deleted
    and created again (`--recreate`, `--full-refresh`), which restarts the
    60-day clock.
- Runs at 8:00, an hour after the daily DAG, so it publishes that day's data
  and never reads DuckDB while the daily loads are writing to it.
- Needs your Google login inside the containers: see "Weekly BigQuery job"
  in the README.
"""

from __future__ import annotations

from datetime import timedelta

import pendulum
from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG

PROJECT = "/opt/project"
PYTHON = "/opt/ttc-venv/bin/python"
DBT = "/opt/ttc-venv/bin/dbt"
ENV = {"PYTHONPATH": f"{PROJECT}/src"}
IS_FULL = "ti.xcom_pull(task_ids='plan') == 'full'"

with DAG(
    dag_id="ttc_bigquery_weekly",
    description="Publish raw tables to BigQuery and rebuild the dbt models there",
    schedule="0 8 * * 0",  # Sundays at 8:00, Toronto time
    start_date=pendulum.datetime(2026, 12, 1, tz="America/Toronto"),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 1, "retry_delay": timedelta(minutes=10)},
    tags=["ttc", "portfolio", "bigquery"],
    doc_md=__doc__,
) as dag:
    plan = BashOperator(
        task_id="plan",
        bash_command=f"{PYTHON} -m ttc_delay_pipeline.publish.plan",
        cwd=PROJECT,
        env=ENV,
        append_env=True,
        do_xcom_push=True,  # the last line printed ("full" / "update") goes to XCom
    )

    publish = BashOperator(
        task_id="publish",
        bash_command=(
            f"{PYTHON} -m ttc_delay_pipeline.publish.bigquery"
            " {{ '--recreate' if " + IS_FULL + " else '' }}"
        ),
        cwd=PROJECT,
        env=ENV,
        append_env=True,
    )

    dbt_build_bigquery = BashOperator(
        task_id="dbt_build_bigquery",
        bash_command=(
            f"{DBT} build --target bigquery"
            " --target-path target_bigquery --log-path logs_bigquery"
            " {{ '--full-refresh' if " + IS_FULL + " else '' }}"
        ),
        cwd=f"{PROJECT}/dbt",
        retries=0,  # a failed data test is not fixed by retrying
    )

    plan >> publish >> dbt_build_bigquery
