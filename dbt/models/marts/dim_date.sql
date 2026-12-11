-- One row per calendar day from the start of the data to today.

with days as (

    {{ date_spine('2014-01-01') }}

)

select
    date_day,
    extract(year from date_day)                              as year,
    extract(quarter from date_day)                           as quarter,
    extract(month from date_day)                             as month,
    {{ format_date('date_day', '%B') }}                      as month_name,
    cast({{ dbt.date_trunc('month', 'date_day') }} as date)  as month_start,
    {{ iso_day_of_week('date_day') }}                        as day_of_week,  -- 1 = Monday
    {{ format_date('date_day', '%A') }}                      as day_name,
    {{ iso_day_of_week('date_day') }} in (6, 7)              as is_weekend
from days
