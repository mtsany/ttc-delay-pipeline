-- Warns if more than 1% of incidents have a station spelling the lookup can't place
-- (0.3% today). Fix: run `uv run ttc-build-station-lookup`, then add any new
-- aliases to src/ttc_delay_pipeline/reference/stations.py.
{{ config(severity = 'warn') }}

with share as (

    select avg(case when location_type = 'unknown' then 1.0 else 0.0 end) as unknown_share
    from {{ ref('stg_subway_delays') }}

)

select unknown_share
from share
where unknown_share > 0.01
