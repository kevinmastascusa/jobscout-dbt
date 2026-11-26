{#- An integer yyyymmdd key for dim_date, from a date or timestamp column. -#}
{% macro date_key(column) -%}
    cast(strftime(cast({{ column }} as date), '%Y%m%d') as integer)
{%- endmacro %}
