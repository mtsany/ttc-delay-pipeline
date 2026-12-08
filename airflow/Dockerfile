# Airflow image + the TTC pipeline's own Python environment.
#
# The pipeline (pandas, duckdb, dbt) goes into a separate virtual environment
# at /opt/ttc-venv, installed exactly from uv.lock. Airflow keeps its own
# packages, so dbt's and Airflow's dependency pins can never clash.

FROM apache/airflow:3.4.0-python3.12

USER root
COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /usr/local/bin/uv
RUN mkdir -p /opt/ttc-venv /opt/ttc-build && chown airflow:root /opt/ttc-venv /opt/ttc-build

USER airflow
ENV UV_PROJECT_ENVIRONMENT=/opt/ttc-venv \
    UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy

WORKDIR /opt/ttc-build
COPY --chown=airflow:root pyproject.toml uv.lock ./
# Dependencies only; the project code is mounted at /opt/project at runtime,
# so code changes don't need an image rebuild.
RUN uv sync --frozen --no-dev --no-install-project --python /usr/local/bin/python

WORKDIR /opt/airflow
