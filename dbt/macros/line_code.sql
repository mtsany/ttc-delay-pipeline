{#
  Map the free-text Line column (~120 spellings) to one standard code:
  1, 2, 3, 4, MULTI (more than one line), OTHER (bus routes, typos), UNKNOWN (blank).
  e.g. "YU" -> 1, "B/D" -> 2, "YU / BD" -> MULTI, "29 DUFFERIN" -> OTHER.
#}
{% macro line_code(col) -%}
    {%- set l = "upper(trim(" ~ col ~ "))" -%}
    {%- set yu = "cast(" ~ regex_contains(l, '(^|[^A-Z])YUS?([^A-Z]|$)|YONGE|LINE ?1|^Y/') ~ " as int)" -%}
    {%- set bd = "cast(" ~ regex_contains(l, 'BD|B/D|/DB|BLOOR|DANFORT|LINE ?2') ~ " as int)" -%}
    {%- set shp = "cast(" ~ regex_contains(l, 'SHP|SHEP') ~ " as int)" -%}
    case
        when {{ col }} is null or trim({{ col }}) = '' then 'UNKNOWN'
        when {{ regex_contains(l, '^[0-9]') }} then 'OTHER'
        when {{ yu }} + {{ bd }} + {{ shp }} > 1 then 'MULTI'
        when {{ yu }} = 1 then '1'
        when {{ bd }} = 1 then '2'
        when {{ shp }} = 1 then '4'
        when {{ l }} in ('SRT', 'RT') then '3'
        else 'OTHER'
    end
{%- endmacro %}
