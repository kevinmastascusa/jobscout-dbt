-- Staging turns jobscout's ISO text into UTC wall-clock times with no time zone attached
-- (TIMESTAMP, not TIMESTAMP WITH TIME ZONE), and the models pass them on unchanged. A
-- zoned timestamp would show and cast to a date in the reader's own time zone: DuckDB's
-- CLI and Python client default to the machine's zone, so 03:00 UTC on 21 November reads
-- as 20 November in New York. dbt itself runs in UTC (profiles.yml), which is why no other
-- test notices. Returns every *_at column of another type, or one row if no *_at column
-- was found at all, so the test cannot pass by looking in the wrong place.

{%- set models = [
    ref('stg_jobscout__jobs'),
    ref('int_postings_deduped'),
    ref('fct_postings'),
    ref('dim_company'),
] %}

with timestamp_columns as (

    select table_name, column_name, data_type
    from information_schema.columns
    where column_name like '%\_at' escape '\'
      and (
        {%- for model in models %}
        (table_catalog = '{{ model.database }}' and table_schema = '{{ model.schema }}' and table_name = '{{ model.identifier }}')
        {%- if not loop.last %} or{% endif %}
        {%- endfor %}
      )

)

select table_name, column_name, data_type
from timestamp_columns
where data_type <> 'TIMESTAMP'

union all

select 'no model', 'no *_at column found', null
where not exists (select 1 from timestamp_columns)
