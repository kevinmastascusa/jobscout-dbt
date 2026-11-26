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
