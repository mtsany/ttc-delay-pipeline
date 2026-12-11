-- Fails if any calendar month between the first and last incident has no rows,
-- which would mean a file was skipped or failed to load.

with months as (

    select distinct cast({{ dbt.date_trunc('month', 'delay_date') }} as date) as month_start
    from {{ ref('fct_subway_delays') }}

),

summary as (

    select
        count(*)                                                           as months_with_data,
        {{ dbt.datediff('min(month_start)', 'max(month_start)', 'month') }} + 1 as months_expected
    from months

)

select *
from summary
where months_with_data <> months_expected
