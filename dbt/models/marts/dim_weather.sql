{#
  Daily weather with simple, explainable categories for analysis.
  Thresholds:
    heavy snow >= 5 cm, snow > 0.5 cm, heavy rain >= 10 mm, rain >= 1 mm
    extreme cold: low <= -15 C, extreme heat: high >= 30 C
  snow_timing separates the storm day from the day after, because snow keeps
  causing delays once it has fallen (e.g. Jan 25-26, 2026).
#}

with weather as (

    select
        *,
        lag(snowfall_cm) over (order by weather_date) as snowfall_prev_day_cm
    from {{ ref('stg_weather_daily') }}

)

select
    weather_date                                   as date_day,
    temp_max_c,
    temp_min_c,
    temp_mean_c,
    precipitation_mm,
    rain_mm,
    snowfall_cm,
    snowfall_prev_day_cm,
    wind_max_kmh,
    case
        when snowfall_cm >= 5        then 'Heavy snow'
        when snowfall_cm > 0.5       then 'Snow'
        when precipitation_mm >= 10  then 'Heavy rain'
        when precipitation_mm >= 1   then 'Rain'
        when precipitation_mm is null then 'Unknown'
        else 'Dry'
    end                                            as weather_condition,
    case
        when snowfall_cm >= 5           then 'Heavy snow day'
        when snowfall_prev_day_cm >= 5  then 'Day after heavy snow'
        when snowfall_cm is null        then 'Unknown'
        else 'No heavy snow'
    end                                            as snow_timing,
    coalesce(temp_min_c <= -15, false)             as is_extreme_cold,
    coalesce(temp_max_c >= 30, false)              as is_extreme_heat
from weather
