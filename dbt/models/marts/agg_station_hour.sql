{#
  Delays per subway station, year and hour of day, for the station map's
  "when do delays happen here" chart.
#}

select
    s.station_name,
    extract(year from f.delay_date)   as delay_year,
    f.delay_hour,
    count(*)                          as incidents,
    sum(f.min_delay)                  as delay_minutes
from {{ ref('fct_subway_delays') }} f
join {{ ref('dim_station') }} s
    on s.station_key = f.station_key
where s.is_subway_station
  and f.location_type = 'station'
  and f.delay_hour is not null
group by 1, 2, 3
