{#
  Light clean-up of free-text station names:
  upper case, single spaces, and drop a trailing "STATION" / "STN".
  "Bloor Station " and "BLOOR  STN" both become "BLOOR".
  Full alias matching (e.g. "SCARB CTR" -> "SCARBOROUGH CENTRE") is future work.
#}
{% macro normalize_station(col) -%}
    nullif(
        regexp_replace(
            regexp_replace(upper(trim({{ col }})), '\s+', ' ', 'g'),
            '\s+(STATION|STATIO|STN|STA)\.?$', ''
        ),
        ''
    )
{%- endmacro %}
