-- The listings folded into postings add up to every open listing, no more and no less,
-- so no listing is counted twice. Returns a row only when the totals differ.

with open_listings as (

    select count(*) as listings
    from {{ ref('stg_jobscout__jobs') }}
    where is_active

),

folded as (

    select sum(listing_count) as listings
    from {{ ref('fct_postings') }}

)

select
    open_listings.listings  as open_listings,
    folded.listings         as listings_in_postings

from open_listings
cross join folded
where open_listings.listings <> folded.listings
