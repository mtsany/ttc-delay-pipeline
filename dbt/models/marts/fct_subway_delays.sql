-- Grain: one row per subway delay incident.

select
    d.delay_id,
    d.delay_date,
    d.delay_at,
    hour(d.delay_at)            as delay_hour,
    md5(d.station_name)         as station_key,
    d.line_code,
    d.delay_code,
    d.bound,
    d.vehicle_number,
    d.min_delay,
    d.min_gap,
    d.is_zero_delay,
    d._source_name,
    d._file_version
from {{ ref('stg_subway_delays') }} d
