{#
  Every delay code that appears in the data or in the TTC lookup.
  About 4% of incidents use codes missing from the TTC's published list;
  they are kept and flagged rather than dropped.
#}

with all_codes as (

    select delay_code from {{ ref('stg_delay_codes') }}
    union all
    select delay_code from {{ ref('stg_subway_delays') }}

),

distinct_codes as (

    select distinct delay_code from all_codes

)

select
    a.delay_code,
    coalesce(c.description, 'Unknown (not in TTC code list)') as description,
    c.delay_code is not null                                   as is_in_ttc_code_list
from distinct_codes a
left join {{ ref('stg_delay_codes') }} c
    on c.delay_code = a.delay_code
