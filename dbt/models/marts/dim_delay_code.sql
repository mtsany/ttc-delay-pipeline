{#
  Every delay code that appears in the data or in the TTC lookup.
  About 4% of incidents use codes missing from the TTC's published list;
  they are kept and flagged rather than dropped.

  cause_group uses the code's first letter, the TTC's own category
  (E, P, S, T, M; the second letter is the line: U = subway, R = Line 3 SRT).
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
    c.delay_code is not null                                   as is_in_ttc_code_list,
    case substr(a.delay_code, 1, 1)
        when 'E' then 'Train equipment'
        when 'P' then 'Infrastructure'
        when 'S' then 'Security'
        when 'T' then 'Operations'
        when 'M' then 'Customers & other'
        else 'Unclassified'
    end                                                        as cause_group
from distinct_codes a
left join {{ ref('stg_delay_codes') }} c
    on c.delay_code = a.delay_code
