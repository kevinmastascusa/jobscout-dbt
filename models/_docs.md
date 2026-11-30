{% docs __overview__ %}
# jobscout warehouse

A star schema over the job postings that jobscout, a job-board crawler, collects from
public job boards. It answers the questions jobscout's market report answers about roles
(how many open jobs, how many remote, what they pay) with tables that can be joined and
filtered, and it reproduces the report's role numbers so the model can be checked.

**Layers**

- `stg_jobscout__jobs`: one row per listing (a job on one source), renamed and typed.
- `int_postings_deduped`: listings with the same fingerprint collapse into one posting.
- `int_posting_roles`: each posting's role group, from jobscout's title patterns.
- `fct_postings`: one row per open posting, with keys to the three dimensions.
- `dim_company`, `dim_role`, `dim_date`: who is hiring, for what kind of role, and when.

**Words used here**

- A *listing* is one row in jobscout's `jobs` table: one job as one source shows it.
- A *posting* is one job after duplicates collapse: all open listings with the same
  fingerprint.

Open the lineage graph (bottom right) to see how the models connect.
{% enddocs %}

{% docs stg_jobscout__jobs %}
One row per listing: a job as jobscout stored it from one source, open or closed.
Columns are renamed, 0/1 flags become booleans and ISO text becomes UTC timestamps.
Nothing is filtered or merged here.
{% enddocs %}

{% docs fingerprint %}
jobscout's duplicate key: the normalized company name and the normalized title joined by
`|`. Normalizing lower-cases the text, drops the words Inc, LLC, Ltd, Corp and Co, and
turns punctuation into spaces. Listings with the same fingerprint are the same job.
{% enddocs %}

{% docs company_natural_key %}
The company half of the fingerprint (the normalized company name). It is the natural
key of `dim_company`: two listings belong to the same company exactly when this matches.
{% enddocs %}

{% docs fct_postings %}
One row per open job posting, after duplicate listings collapse. Joins to `dim_company`,
`dim_role` and `dim_date` (twice: posted date and first-seen date). Measures are the
salary range and midpoint, the remote flag and `listing_count`.

The grain matches the `count` that jobscout's `store.search()` returns with no filters,
so `count(*)` here is the report's "total" and counts by `dim_role` are its role table.
{% enddocs %}

{% docs int_postings_deduped %}
One row per open posting: open listings that share a fingerprint collapse into one row,
keeping the copy jobscout's `store.search()` keeps.

Tie-breaking order per fingerprint:
1. Lowest `source_priority` (company boards 0, Remotive 1, HN 2; unlisted sources rank 9).
2. Lowest `source_rowid` (the listing jobscout stored first, matching SQLite's table scan).

The surviving listing keeps all 19 staging columns, plus `source_priority` and
`listing_count` (how many open listings collapsed into this posting). Closed listings
(`is_active = false`) are filtered out before ranking.
{% enddocs %}

{% docs int_posting_roles %}
One row per open posting with the first matching role group from `role_patterns`
(ordered by `match_order`), or null when no pattern matches.

Implemented as a Python model because two patterns in jobscout's `market.json` use regex
lookarounds (`(?<!ai/)` in BI / Data Warehouse and a `(?!...)` guard in Cloud /
Infrastructure) that DuckDB's RE2 engine cannot run. Using Python's `re` module keeps
classifications identical to `jobscout.classify()`.
{% enddocs %}

{% docs dim_company %}
One row per company jobscout has ever stored a listing for, open or closed, keyed by
`company_natural_key` (the company half of the fingerprint).

The display `company_name` is the spelling used most often across that company's listings
(ties break alphabetically). `board_count` counts distinct company job boards crawled for
the company and is 0 when the company appears only on HN or Remotive.
{% enddocs %}

{% docs dim_role %}
One row per role group from the `role_patterns` seed (copied from jobscout's
`market.json`), plus one `Unclassified` catch-all row so every posting in `fct_postings`
resolves to a valid `role_key` and inner joins never drop postings.
{% enddocs %}

{% docs dim_date %}
One row per calendar day from the earliest `posted_at` or `first_seen_at` in
`stg_jobscout__jobs` through the latest `last_seen_at`, generated with no gaps.

Used as a role-playing dimension by `fct_postings`, which joins to `date_key` twice:
through `posted_date_key` (when the source says the job was posted or updated) and
`first_seen_date_key` (when jobscout first crawled the kept listing).
{% enddocs %}
