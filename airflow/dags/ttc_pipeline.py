"""
### TTC delay pipeline

Every morning: download anything new (subway delays, weather), load it into
DuckDB, then rebuild and test the dbt models.

```
extract_subway ─┐
                ├─> load_subway ─> load_weather ─> dbt_build
extract_weather ┘
```

- Every step is idempotent (see the README), so running it daily is cheap:
  on most days the extract steps find nothing new and the loads skip.
- The two extract steps run in parallel. The loads run one after the other
  because DuckDB allows only one writer at a time.
- `dbt build` fails the run if any data test fails, so bad data never
  reaches the marts silently.
"""

from __future__ import annotations

from datetime import timedelta

import pendulum
from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG

PROJECT = "/opt/project"  # the repo, mounted into the container
PYTHON = "/opt/ttc-venv/bin/python"  # the pipeline's own environment (see Dockerfile)
DBT = "/opt/ttc-venv/bin/dbt"
ENV = {"PYTHONPATH": f"{PROJECT}/src"}


def step(task_id: str, module: str) -> BashOperator:
    return BashOperator(
        task_id=task_id,
        bash_command=f"{PYTHON} -m ttc_delay_pipeline.{module}",
        cwd=PROJECT,
        env=ENV,
        append_env=True,
    )


with DAG(
    dag_id="ttc_delay_pipeline",
    description="Extract → load → dbt build for TTC subway delays and Toronto weather",
    schedule="0 7 * * *",  # 7:00 every day, Toronto time
    start_date=pendulum.datetime(2026, 12, 1, tz="America/Toronto"),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 2, "retry_delay": timedelta(minutes=5)},
    tags=["ttc", "portfolio"],
    doc_md=__doc__,
) as dag:
    extract_subway = step("extract_subway", "extract.subway")
    extract_weather = step("extract_weather", "extract.weather")
    load_subway = step("load_subway", "load.subway")
    load_weather = step("load_weather", "load.weather")

    dbt_build = BashOperator(
        task_id="dbt_build",
        bash_command=f"{DBT} build",
        cwd=f"{PROJECT}/dbt",
        retries=0,  # a failed data test is not fixed by retrying
    )

    [extract_subway, extract_weather] >> load_subway >> load_weather >> dbt_build
