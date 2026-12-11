-- One row per (cleaned) station name seen in the data.

select
    {{ dbt.hash('station_name') }}                            as station_key,
    station_name,
    -- Yards, wyes and control centres are logged like stations but carry no passengers.
    {{ regex_contains('station_name', 'YARD|HOSTLER|WYE|TRANSIT CONTROL|TORONTO TRANSIT COMMIS') }}
                                                              as is_non_passenger_location,
    min(delay_date)                                           as first_seen_date,
    max(delay_date)                                           as last_seen_date
from {{ ref('stg_subway_delays') }}
group by station_name
