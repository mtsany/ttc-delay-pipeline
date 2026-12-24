{#
  Delays per subway station, month and cause group: the main table behind the
  station map. Only the 75 passenger stations (no yards, whole-line or
  between-station records). One row per station, month and cause group that
  had at least one incident.
#}

select
    s.station_name,
    cast({{ dbt.date_trunc('month', 'f.delay_date') }} as date)   as month_start,
    c.cause_group,
    count(*)                                                       as incidents,
    sum(case when f.is_zero_delay then 0 else 1 end)               as delay_incidents,
    sum(f.min_delay)                                               as delay_minutes
from {{ ref('fct_subway_delays') }} f
join {{ ref('dim_station') }} s
    on s.station_key = f.station_key
join {{ ref('dim_delay_code') }} c
    on c.delay_code = f.delay_code
where s.is_subway_station
  and f.location_type = 'station'
group by 1, 2, 3
