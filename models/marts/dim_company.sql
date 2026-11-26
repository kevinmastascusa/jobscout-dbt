-- One row per company jobscout has ever stored a listing for, open or closed.
-- A company is identified by the company half of the fingerprint (its natural key), so
-- companies line up with the way jobscout de-duplicates postings.

with listings as (

    select * from {{ ref('stg_jobscout__jobs') }}

),

display_names as (

    -- the display name a company's listings use most often (ties: alphabetical)
    select
        company_natural_key,
        company_name

    from listings
    group by company_natural_key, company_name

    qualify row_number() over (
        partition by company_natural_key
        order by count(*) desc, company_name
    ) = 1

),

companies as (

    select
        company_natural_key,
        string_agg(distinct source_system, ', ' order by source_system)  as source_systems,
        count(distinct board_id)                                         as board_count,
        min(first_seen_at)                                               as first_seen_at,
        max(last_seen_at)                                                as last_seen_at

    from listings
    group by company_natural_key

)

select
    {{ dbt_utils.generate_surrogate_key(['companies.company_natural_key']) }}  as company_key,
    display_names.company_name,
    companies.company_natural_key,
    companies.source_systems,
    companies.board_count,
    companies.first_seen_at,
    companies.last_seen_at

from companies
inner join display_names using (company_natural_key)
