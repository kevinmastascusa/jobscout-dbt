-- One row per listing: a job as jobscout stored it from one source, open or closed.
-- Renames columns, turns 0/1 flags into booleans and ISO text into UTC timestamps.
-- Nothing is filtered or merged here; that happens in int_postings_deduped.

with source as (

    -- rowid is the order jobscout stored listings in; the dedup tie-break needs it
    select rowid as source_rowid, * from {{ source('jobscout', 'jobs') }}

),

renamed as (

    select
        id                                                  as job_id,
        source_rowid,
        source                                              as source_system,
        -- company board ids look like greenhouse:<board>:<job>; HN and Remotive have no board
        case
            when source in ('greenhouse', 'lever', 'ashby', 'workable')
                then split_part(id, ':', 1) || ':' || split_part(id, ':', 2)
        end                                                 as board_id,
        company                                             as company_name,
        split_part(fingerprint, '|', 1)                     as company_natural_key,
        title,
        location,
        remote = 1                                          as is_remote,
        description,
        url,
        salary_min                                          as salary_min_usd,
        salary_max                                          as salary_max_usd,
        salary_source,
        fingerprint,
        cast(posted as timestamptz) at time zone 'UTC'      as posted_at,
        cast(first_seen as timestamptz) at time zone 'UTC'  as first_seen_at,
        cast(last_seen as timestamptz) at time zone 'UTC'   as last_seen_at,
        active = 1                                          as is_active

    from source

)

select * from renamed
