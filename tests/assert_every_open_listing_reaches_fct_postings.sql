-- Collapsing duplicates may merge open listings, never drop one: every open listing's
-- fingerprint must be in fct_postings. (unique on fct_postings.fingerprint covers
-- "at most once".) Returns the fingerprints that went missing.

select listings.fingerprint
from {{ ref('stg_jobscout__jobs') }} as listings
left join {{ ref('fct_postings') }} as postings using (fingerprint)
where listings.is_active
  and postings.fingerprint is null
