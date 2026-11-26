-- Grain: one row per open job posting, after duplicate listings collapse
-- (see int_postings_deduped). Foreign keys point at dim_company, dim_role and dim_date.
-- Title, location and url stay here as degenerate dimensions: they describe only this
-- posting, so a dimension table for them would hold one row per fact.

with postings as (

    select * from {{ ref('int_postings_deduped') }}

),

roles as (

    select * from {{ ref('int_posting_roles') }}

),

final as (

    select
        {{ dbt_utils.generate_surrogate_key(['postings.fingerprint']) }}          as posting_key,
        postings.fingerprint,
        postings.job_id                                                          as listing_id,

        -- foreign keys: the same hash the dimension computes from its natural key
        {{ dbt_utils.generate_surrogate_key(['postings.company_natural_key']) }}  as company_key,
        {{ dbt_utils.generate_surrogate_key(["coalesce(roles.role_name, 'Unclassified')"]) }}  as role_key,
        {{ date_key('postings.posted_at') }}                                     as posted_date_key,
        {{ date_key('postings.first_seen_at') }}                                 as first_seen_date_key,

        -- degenerate dimensions
        postings.source_system,
        postings.board_id,
        postings.title,
        postings.location,
        postings.url,

        -- flags and measures
        postings.is_remote,
        postings.salary_source,
        postings.salary_min_usd,
        postings.salary_max_usd,
        -- midpoint only when both ends are given; jobscout skips a missing or zero end
        case
            when postings.salary_min_usd <> 0 and postings.salary_max_usd <> 0
                then (postings.salary_min_usd + postings.salary_max_usd) / 2
        end                                                                      as salary_mid_usd,
        postings.listing_count,

        postings.posted_at,
        postings.first_seen_at,
        postings.last_seen_at

    from postings
    left join roles using (job_id)

)

select * from final
