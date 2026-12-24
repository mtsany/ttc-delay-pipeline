{#
  Delays per subway station, year and delay code, for the station map's
  "top causes" list.
#}

select
    s.station_name,
    extract(year from f.delay_date)   as delay_year,
    f.delay_code,
    c.description                     as delay_cause,
    c.cause_group,
    count(*)                          as incidents,
    sum(f.min_delay)                  as delay_minutes
from {{ ref('fct_subway_delays') }} f
join {{ ref('dim_station') }} s
    on s.station_key = f.station_key
join {{ ref('dim_delay_code') }} c
    on c.delay_code = f.delay_code
where s.is_subway_station
  and f.location_type = 'station'
group by 1, 2, 3, 4, 5
