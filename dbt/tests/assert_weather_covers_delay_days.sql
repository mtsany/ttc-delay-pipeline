-- Every day with incidents should have weather, except the most recent few
-- days (the weather archive runs ~5 days behind the present).

with last_weather as (

    select max(weather_date) as day from {{ ref('stg_weather_daily') }}

)

select f.delay_date
from {{ ref('fct_subway_delays') }} f
cross join last_weather lw
left join {{ ref('stg_weather_daily') }} w on w.weather_date = f.delay_date
where w.weather_date is null
  and f.delay_date <= lw.day
group by f.delay_date
