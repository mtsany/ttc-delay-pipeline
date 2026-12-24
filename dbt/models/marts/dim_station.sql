-- One row per station name: the 75 subway stations, plus yards, whole lines and
-- other locations, which keep their cleaned source name.

with seen as (

    select
        station_name,
        min(delay_date) as first_seen_date,
        max(delay_date) as last_seen_date
    from {{ ref('stg_subway_delays') }}
    group by station_name

)

select
    {{ dbt.hash('s.station_name') }}       as station_key,
    s.station_name,
    st.station_name is not null            as is_subway_station,
    st.lines,
    loc.latitude,
    loc.longitude,
    -- Kept for the dashboard filter: true for yards, whole lines and unmatched names.
    st.station_name is null                as is_non_passenger_location,
    s.first_seen_date,
    s.last_seen_date
from seen s
left join {{ ref('subway_stations') }} st
    on st.station_name = s.station_name
left join {{ ref('subway_station_locations') }} loc
    on loc.station_name = s.station_name
