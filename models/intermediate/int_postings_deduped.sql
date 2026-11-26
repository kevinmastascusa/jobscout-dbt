-- One row per open posting. Open listings with the same fingerprint are one job, and
-- this keeps the copy jobscout's store.search() keeps:
--   1. the most complete source (seed source_priority: company boards 0, Remotive 1,
--      HN 2; a source missing from the seed ranks 9, as in store.py), then
--   2. among equally good copies, the one jobscout stored first (lowest rowid). That is
--      the copy store.search() meets first, because SQLite scans a table in rowid order.

with open_listings as (

    select * from {{ ref('stg_jobscout__jobs') }}
    where is_active

),

priorities as (

    select * from {{ ref('source_priority') }}

),

ranked as (

    select
        open_listings.*,
        coalesce(priorities.priority, 9)                        as source_priority,
        count(*) over (partition by open_listings.fingerprint)  as listing_count

    from open_listings
    left join priorities using (source_system)

    qualify row_number() over (
        partition by open_listings.fingerprint
        order by coalesce(priorities.priority, 9), open_listings.source_rowid
    ) = 1

)

select * from ranked
