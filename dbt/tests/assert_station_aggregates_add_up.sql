-- The three station tables must count the same incidents as the fact table
-- (station-level records at the 75 stations). Returns a row if any differs.

with expected as (
    select count(*) as n
    from {{ ref('fct_subway_delays') }} f
    join {{ ref('dim_station') }} s on s.station_key = f.station_key
    where s.is_subway_station and f.location_type = 'station'
),

totals as (
    select 'agg_station_month' as model, sum(incidents) as n from {{ ref('agg_station_month') }}
    union all
    select 'agg_station_cause', sum(incidents) from {{ ref('agg_station_cause') }}
)

select t.model, t.n as actual, e.n as expected
from totals t
cross join expected e
where t.n <> e.n
