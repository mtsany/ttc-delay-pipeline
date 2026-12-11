{#
  Small helpers so the same models run on DuckDB (local) and BigQuery (cloud).
  Each one writes the right SQL for the current target. dbt's own cross-database
  macros (dbt.hash, dbt.date_trunc, dbt.datediff, dbt.type_string) cover the rest.
#}

{# Regex pattern literal. BigQuery needs a raw string (r'...') so \s stays \s. #}
{% macro re(pattern) -%}
    {%- if target.type == 'bigquery' -%} r'{{ pattern }}' {%- else -%} '{{ pattern }}' {%- endif -%}
{%- endmacro %}

{% macro regex_contains(col, pattern) -%}
    {%- if target.type == 'bigquery' -%} regexp_contains({{ col }}, {{ re(pattern) }})
    {%- else -%} regexp_matches({{ col }}, {{ re(pattern) }})
    {%- endif -%}
{%- endmacro %}

{# Replace every match (DuckDB needs the 'g' flag; BigQuery always replaces all). #}
{% macro regex_replace_all(col, pattern, replacement) -%}
    {%- if target.type == 'bigquery' -%} regexp_replace({{ col }}, {{ re(pattern) }}, '{{ replacement }}')
    {%- else -%} regexp_replace({{ col }}, {{ re(pattern) }}, '{{ replacement }}', 'g')
    {%- endif -%}
{%- endmacro %}

{# 'YYYY-MM-DD' + 'H:MM' text columns -> a local date-time (no time zone). #}
{% macro parse_local_datetime(date_col, time_col) -%}
    {%- set s = date_col ~ " || ' ' || lpad(" ~ time_col ~ ", 5, '0')" -%}
    {%- if target.type == 'bigquery' -%} parse_datetime('%Y-%m-%d %H:%M', {{ s }})
    {%- else -%} strptime({{ s }}, '%Y-%m-%d %H:%M')
    {%- endif -%}
{%- endmacro %}

{% macro format_date(col, fmt) -%}
    {%- if target.type == 'bigquery' -%} format_date('{{ fmt }}', {{ col }})
    {%- else -%} strftime({{ col }}, '{{ fmt }}')
    {%- endif -%}
{%- endmacro %}

{# ISO day of week: 1 = Monday ... 7 = Sunday. BigQuery's DAYOFWEEK starts at Sunday = 1. #}
{% macro iso_day_of_week(col) -%}
    {%- if target.type == 'bigquery' -%} mod(extract(dayofweek from {{ col }}) + 5, 7) + 1
    {%- else -%} isodow({{ col }})
    {%- endif -%}
{%- endmacro %}

{# One row per day, column date_day, from start_date to today (Toronto time). #}
{% macro date_spine(start_date) -%}
    {%- if target.type == 'bigquery' -%}
    select date_day
    from unnest(generate_date_array(date '{{ start_date }}', current_date('America/Toronto'))) as date_day
    {%- else -%}
    select cast(unnest(range(date '{{ start_date }}', current_date + 1, interval 1 day)) as date) as date_day
    {%- endif -%}
{%- endmacro %}

{# Stable hash of several columns. NULLs become '' so the result is never NULL. #}
{% macro row_hash(cols) -%}
    {%- set parts = [] -%}
    {%- for c in cols -%}
        {%- do parts.append("coalesce(cast(" ~ c ~ " as " ~ dbt.type_string() ~ "), '')") -%}
    {%- endfor -%}
    {{ dbt.hash("concat(" ~ parts | join(", '|', ") ~ ")") }}
{%- endmacro %}
