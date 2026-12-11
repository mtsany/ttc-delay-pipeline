{# Fails if a model has a different number of rows than compare_model
   (e.g. a join silently dropped or duplicated rows). #}
{% test row_count_matches(model, compare_model) %}
with a as (select count(*) as n from {{ model }}),
     b as (select count(*) as n from {{ compare_model }})
select a.n as model_rows, b.n as compare_rows
from a cross join b
where a.n <> b.n
{% endtest %}
