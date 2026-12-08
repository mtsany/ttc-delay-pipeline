-- Fails if any calendar month between the first and last incident has no rows,
-- which would mean a file was skipped or failed to load.

with months as (

    select distinct date_trunc('month', delay_date) as month
    from {{ ref('fct_subway_delays') }}

),

expected as (

    select unnest(range(min(month), max(month) + interval 1 month, interval 1 month)) as month
    from months

)

select e.month
from expected e
left join months m using (month)
where m.month is null
