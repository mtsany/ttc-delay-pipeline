{#
  One row per day: delay totals next to that day's weather.
  Days with no incidents are kept with zeros, so averages per day are fair.
  Ready-made for the dashboard and for "do bad-weather days have more delays?".
#}

with bounds as (

    select min(delay_date) as first_day, max(delay_date) as last_day
    from {{ ref('fct_subway_delays') }}

),

daily as (

    select
        delay_date                                   as date_day,
        count(*)                                     as incidents,
        sum(case when is_zero_delay then 0 else 1 end) as incidents_with_delay,
        sum(min_delay)                               as delay_minutes
    from {{ ref('fct_subway_delays') }}
    group by delay_date

)

select
    d.date_day,
    d.year,
    d.month,
    d.day_name,
    d.is_weekend,
    coalesce(x.incidents, 0)               as incidents,
    coalesce(x.incidents_with_delay, 0)    as incidents_with_delay,
    coalesce(x.delay_minutes, 0)           as delay_minutes,
    w.weather_condition,
    w.temp_mean_c,
    w.precipitation_mm,
    w.snowfall_cm,
    w.snowfall_prev_day_cm,
    w.snow_timing,
    w.is_extreme_cold,
    w.is_extreme_heat
from {{ ref('dim_date') }} d
cross join bounds b
left join daily x on x.date_day = d.date_day
left join {{ ref('dim_weather') }} w on w.date_day = d.date_day
where d.date_day between b.first_day and b.last_day
