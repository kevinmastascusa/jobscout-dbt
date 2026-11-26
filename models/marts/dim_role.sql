-- One row per role group in jobscout's market.json, plus an "Unclassified" member for
-- postings whose title matches no role pattern. Every posting points at a row here,
-- so joining fct_postings to dim_role never drops a posting.

with patterns as (

    select * from {{ ref('role_patterns') }}

),

role_groups as (

    select
        {{ dbt_utils.generate_surrogate_key(['role_name']) }}  as role_key,
        role_name,
        role_family,
        match_order,
        family_order,
        title_pattern

    from patterns

),

unclassified as (

    select
        {{ dbt_utils.generate_surrogate_key(["'Unclassified'"]) }}  as role_key,
        'Unclassified'                                            as role_name,
        'Unclassified'                                            as role_family,
        cast(null as integer)                                     as match_order,
        cast(null as integer)                                     as family_order,
        cast(null as varchar)                                     as title_pattern

)

select * from role_groups
union all
select * from unclassified
