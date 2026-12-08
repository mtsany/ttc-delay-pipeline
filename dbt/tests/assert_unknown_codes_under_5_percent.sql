-- Warns if more than 5% of incidents use codes missing from the TTC lookup.
-- (About 4% today.) A jump usually means the TTC introduced new codes.
{{ config(severity = 'warn') }}

select
    avg(case when c.is_in_ttc_code_list then 0 else 1 end) as unknown_share
from {{ ref('fct_subway_delays') }} f
join {{ ref('dim_delay_code') }} c using (delay_code)
having avg(case when c.is_in_ttc_code_list then 0 else 1 end) > 0.05
