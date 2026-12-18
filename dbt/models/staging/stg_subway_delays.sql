{#
  One clean, typed row per subway delay incident.

  Steps:
  1. latest   - keep only the newest download of each file. The since-2025 file
                is republished monthly; older versions stay in raw for audit.
  2. deduped  - drop exact duplicate rows (269 in the full history).
  3. final    - cast types and standardize free-text fields. Station names
                come from the station_lookup seed (built by ttc-build-station-lookup);
                spellings not in it fall back to light clean-up and 'unknown'.
#}

with source as (

    select * from {{ source('raw', 'subway_delays') }}

),

latest as (

    select *
    from source
    where true  -- BigQuery wants a WHERE next to QUALIFY
    qualify _downloaded_on = max(_downloaded_on) over (partition by _source_name)

),

deduped as (

    select *
    from latest
    where true
    qualify row_number() over (
        partition by date, time, day, station, code, min_delay, min_gap, bound, line, vehicle
        order by _source_name, _sheet, _row_number
    ) = 1

),

final as (

    select
        -- Rows are unique on all source columns after dedup, so hash them as the key.
        {{ row_hash(['date', 'time', 'day', 'station', 'code', 'min_delay', 'min_gap',
                     'bound', 'line', 'vehicle']) }}                  as delay_id,

        cast(date as date)                                            as delay_date,
        {{ parse_local_datetime('date', 'time') }}                    as delay_at,
        upper(trim(day))                                              as reported_day,

        d.station                                                     as station_raw,
        coalesce(nullif(sl.station_name, ''),
                 {{ normalize_station('d.station') }})                as station_name,
        coalesce(sl.location_type, 'unknown')                         as location_type,

        -- One 2017 row has no code; keep it under an explicit placeholder.
        coalesce(nullif(upper(trim(code)), ''), 'NO CODE')            as delay_code,

        cast(min_delay as integer)                                    as min_delay,
        cast(min_gap as integer)                                      as min_gap,
        cast(min_delay as integer) = 0                                as is_zero_delay,

        -- N/S/E/W only; anything else (B, Y, 0, ...) is a data entry error.
        case when upper(trim(bound)) in ('N', 'S', 'E', 'W')
             then upper(trim(bound)) end                              as bound,

        line                                                          as line_raw,
        {{ line_code('line') }}                                       as line_code,

        -- 0 means no train was involved / not recorded.
        nullif(cast(vehicle as integer), 0)                           as vehicle_number,

        _source_name,
        _downloaded_on,
        _sheet,
        _row_number

    from deduped d
    left join {{ ref('station_lookup') }} sl
        on sl.station_raw = d.station

)

select * from final
