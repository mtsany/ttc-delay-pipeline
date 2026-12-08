-- One row per calendar day from the start of the data to today.

with days as (

    select cast(unnest(range(date '2014-01-01', current_date + 1, interval 1 day)) as date)
        as date_day

)

select
    date_day,
    year(date_day)                          as year,
    quarter(date_day)                       as quarter,
    month(date_day)                         as month,
    strftime(date_day, '%B')                as month_name,
    cast(date_trunc('month', date_day) as date) as month_start,
    isodow(date_day)                        as day_of_week,      -- 1 = Monday
    strftime(date_day, '%A')                as day_name,
    isodow(date_day) in (6, 7)              as is_weekend
from days
