{#
  One row per day of Toronto weather.
  The current year is re-downloaded as new days arrive, so the same date can
  appear in several file versions: keep the newest.
#}

with source as (

    select * from {{ source('raw', 'weather_daily') }}

),

latest as (

    select *
    from source
    where true
    qualify row_number() over (partition by date order by _downloaded_on desc) = 1

)

select
    cast(date as date)                                     as weather_date,
    temperature_2m_max                                     as temp_max_c,
    temperature_2m_min                                     as temp_min_c,
    round((temperature_2m_max + temperature_2m_min) / 2, 1) as temp_mean_c,
    precipitation_sum                                      as precipitation_mm,
    rain_sum                                               as rain_mm,
    snowfall_sum                                           as snowfall_cm,
    wind_speed_10m_max                                     as wind_max_kmh,
    _downloaded_on
from latest
