{#
  One row per incident with every label a dashboard needs, already joined:
  station, line, cause description, calendar fields and that day's weather.
  A view, not a table: it stores nothing (good for the BigQuery sandbox's
  storage cap) and always reflects the latest build.
#}
{{ config(materialized = 'view') }}

select
    f.delay_id,
    f.delay_date,
    f.delay_at,
    f.delay_hour,
    d.year,
    d.month_start,
    d.day_name,
    d.day_of_week,
    d.is_weekend,
    s.station_name,
    s.is_non_passenger_location,
    s.is_subway_station,
    s.lines                  as station_lines,
    f.location_type,
    f.line_code,
    l.line_name,
    f.delay_code,
    c.description            as delay_cause,
    c.is_in_ttc_code_list,
    f.bound,
    f.min_delay,
    f.min_gap,
    f.is_zero_delay,
    w.weather_condition,
    w.temp_mean_c,
    w.snowfall_cm,
    w.precipitation_mm
from {{ ref('fct_subway_delays') }} f
join {{ ref('dim_date') }} d on d.date_day = f.delay_date
join {{ ref('dim_station') }} s on s.station_key = f.station_key
join {{ ref('dim_line') }} l on l.line_code = f.line_code
join {{ ref('dim_delay_code') }} c on c.delay_code = f.delay_code
left join {{ ref('dim_weather') }} w on w.date_day = f.delay_date
