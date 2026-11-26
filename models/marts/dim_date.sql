-- One row per calendar day, from the earliest date in the listings to the latest crawl.
-- fct_postings joins here twice (posted date and first-seen date), which makes this a
-- role-playing dimension: one table, two meanings depending on the key used.

with bounds as (

    select
        cast(min(least(posted_at, first_seen_at)) as date)  as first_day,
        cast(max(last_seen_at) as date)                     as last_day

    from {{ ref('stg_jobscout__jobs') }}

),

days as (

    select cast(unnest(generate_series(first_day, last_day, interval 1 day)) as date) as date_day
    from bounds

)

select
    {{ date_key('date_day') }}  as date_key,
    date_day,
    year(date_day)              as year,
    quarter(date_day)           as quarter,
    month(date_day)             as month,
    monthname(date_day)         as month_name,
    isoyear(date_day)           as iso_year,
    weekofyear(date_day)        as iso_week,
    isodow(date_day)            as iso_day_of_week,
    dayname(date_day)           as day_name,
    isodow(date_day) >= 6       as is_weekend

from days
