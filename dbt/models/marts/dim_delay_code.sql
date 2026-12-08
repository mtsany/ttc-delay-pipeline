{#
  Every delay code that appears in the data or in the TTC lookup.
  About 4% of incidents use codes missing from the TTC's published list;
  they are kept and flagged rather than dropped.
#}

with used as (

    select distinct delay_code from {{ ref('stg_subway_delays') }}

),

all_codes as (

    select delay_code from {{ ref('stg_delay_codes') }}
    union
    select delay_code from used

)

select
    a.delay_code,
    coalesce(c.description, 'Unknown (not in TTC code list)') as description,
    c.delay_code is not null                                   as is_in_ttc_code_list
from all_codes a
left join {{ ref('stg_delay_codes') }} c using (delay_code)
