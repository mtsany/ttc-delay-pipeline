-- Warns when the source's "Day" column disagrees with the actual weekday of
-- the date. A few mismatches are expected data-entry errors.
{{ config(severity = 'warn', warn_if = '>100', error_if = '>1000') }}

select delay_id, delay_date, reported_day
from {{ ref('stg_subway_delays') }}
where reported_day <> upper({{ format_date('delay_date', '%A') }})
