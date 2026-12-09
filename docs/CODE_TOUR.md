<!-- showcase:managed -->
# Code tour

Follow the data from jobscout's SQLite file through staging, de-duplication and the star schema, then see how the tests and checks prove nothing was lost. Fourteen stops; links open the exact lines.

## 1. Where the data comes from: [`profiles.yml`](../profiles.yml#L13-L17)

DuckDB attaches jobscout's database through its sqlite extension, read-only, under the name `jobscout`. The path comes from `JOBSCOUT_DB`, or defaults to jobscout's folder next to this one.

From [lines 13 to 17](../profiles.yml#L13-L17):

```yaml
        TimeZone: UTC # Remotive dates carry no UTC offset; read them as UTC on every machine
      attach:
        - path: "{{ env_var('JOBSCOUT_DB', '../jobscout/data/jobs.db') }}"
          type: sqlite
          alias: jobscout
```

## 2. The source and its freshness: [`_jobscout__sources.yml`](../models/staging/_jobscout__sources.yml)

The source points at that attached table, and `dbt source freshness` reads `last_seen` to warn when the latest crawl is getting old.

From [lines 16 to 20](../models/staging/_jobscout__sources.yml#L16-L20):

```yaml
        config:
          loaded_at_field: "cast(last_seen as timestamptz)"
          freshness:
            warn_after: { count: 3, period: day }
            error_after: { count: 14, period: day }
```

## 3. Staging: [`stg_jobscout__jobs.sql`](../models/staging/stg_jobscout__jobs.sql)

Staging renames columns, turns 0/1 flags into booleans and ISO text into UTC timestamps, and derives a board id and the company half of the fingerprint. It filters nothing. It also keeps SQLite's rowid, which the next stop needs.

From [lines 5 to 10](../models/staging/stg_jobscout__jobs.sql#L5-L10):

```sql
with source as (

    -- rowid is the order jobscout stored listings in; the dedup tie-break needs it
    select rowid as source_rowid, * from {{ source('jobscout', 'jobs') }}

),
```

## 4. One posting per job: [`int_postings_deduped.sql`](../models/intermediate/int_postings_deduped.sql)

Open listings with the same fingerprint are one job. `qualify` keeps the first row of each fingerprint by source priority, then by rowid, the same copy jobscout's own search keeps, and a window count records how many listings collapsed into it.

From [lines 23 to 34](../models/intermediate/int_postings_deduped.sql#L23-L34):

```sql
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
```

## 5. A unit test that pins the rule: [`dedup_keeps_best_source_then_first_stored`](../models/intermediate/_int__models.yml#L76-L100)

Six mock listings cover the cases: an HN copy loses to board copies, the earlier-stored board copy wins, a closed listing is ignored, and a source missing from the priority seed ranks below HN.

From [lines 87 to 100](../models/intermediate/_int__models.yml#L87-L100):

```yaml
          - { job_id: "hn:1", source_rowid: 1, source_system: hn, fingerprint: "acme|data engineer", is_active: true }
          - { job_id: "greenhouse:acme:2", source_rowid: 2, source_system: greenhouse, fingerprint: "acme|data engineer", is_active: true }
          - { job_id: "greenhouse:acme:3", source_rowid: 3, source_system: greenhouse, fingerprint: "acme|data engineer", is_active: true }
          - { job_id: "greenhouse:acme:4", source_rowid: 4, source_system: greenhouse, fingerprint: "acme|analytics engineer", is_active: false }
          - { job_id: "newboard:globex:5", source_rowid: 5, source_system: newboard, fingerprint: "globex|data analyst", is_active: true }
          - { job_id: "hn:6", source_rowid: 6, source_system: hn, fingerprint: "globex|data analyst", is_active: true }
      - input: ref('source_priority')
        rows:
          - { source_system: greenhouse, priority: 0 }
          - { source_system: hn, priority: 2 }
    expect:
      rows:
        - { job_id: "greenhouse:acme:2", source_priority: 0, listing_count: 3 }
        - { job_id: "hn:6", source_priority: 2, listing_count: 2 }
```

## 6. Role groups in Python: [`model()`](../models/intermediate/int_posting_roles.py#L18-L31)

jobscout's title patterns use regex lookarounds that DuckDB's engine can't run, so this model reads the patterns from the seed, compiles them with Python's `re`, and gives each posting the first role that matches.

From [`model()`](../models/intermediate/int_posting_roles.py#L18-L31):

```python
def model(dbt, session):
    dbt.config(materialized="table")

    patterns = dbt.ref("role_patterns").order("match_order").project("role_name, title_pattern").fetchall()
    compiled = [(role, re.compile(pattern, re.IGNORECASE)) for role, pattern in patterns]

    def classify(title):
        return next((role for role, regex in compiled if regex.search(title or "")), None)

    postings = dbt.ref("int_postings_deduped").project("job_id, title").fetchall()
    return pd.DataFrame(
        [(job_id, classify(title)) for job_id, title in postings],
        columns=["job_id", "role_name"],
    )
```

## 7. The role dimension: [`dim_role.sql`](../models/marts/dim_role.sql)

One row per role group from the seed, plus an Unclassified member, so a posting whose title matches no pattern still has a role key.

From [lines 25 to 39](../models/marts/dim_role.sql#L25-L39):

```sql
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
```

## 8. The company dimension: [`dim_company.sql`](../models/marts/dim_company.sql)

A company is the company half of the fingerprint. Its display name is the one its listings use most often, picked with another `qualify`.

From [lines 13 to 24](../models/marts/dim_company.sql#L13-L24):

```sql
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
```

## 9. The calendar: [`dim_date.sql`](../models/marts/dim_date.sql)

`generate_series` makes one row per day between the earliest listing date and the latest crawl, and the [`date_key`](../macros/date_key.sql#L2-L4) macro turns each day into a yyyymmdd integer.

From [lines 15 to 20](../models/marts/dim_date.sql#L15-L20):

```sql
days as (

    select cast(unnest(generate_series(first_day, last_day, interval 1 day)) as date) as date_day
    from bounds

)
```

## 10. The fact table: [`fct_postings.sql`](../models/marts/fct_postings.sql)

One row per open posting. Its keys are hashes of the same natural keys the dimensions hash, so the fact never has to look them up, and a missing role becomes Unclassified.

From [lines 20 to 29](../models/marts/fct_postings.sql#L20-L29):

```sql
    select
        {{ dbt_utils.generate_surrogate_key(['postings.fingerprint']) }}          as posting_key,
        postings.fingerprint,
        postings.job_id                                                          as listing_id,

        -- foreign keys: the same hash the dimension computes from its natural key
        {{ dbt_utils.generate_surrogate_key(['postings.company_natural_key']) }}  as company_key,
        {{ dbt_utils.generate_surrogate_key(["coalesce(roles.role_name, 'Unclassified')"]) }}  as role_key,
        {{ date_key('postings.posted_at') }}                                     as posted_date_key,
        {{ date_key('postings.first_seen_at') }}                                 as first_seen_date_key,
```

## 11. Proving nothing was lost: [`assert_every_open_listing_reaches_fct_postings.sql`](../tests/assert_every_open_listing_reaches_fct_postings.sql)

A singular test returns the fingerprints of open listings that never reached the fact. Together with `unique` on the fingerprint and the test that the absorbed listings add up, it shows de-duplication merges listings without dropping or double counting any.

From [lines 5 to 9](../tests/assert_every_open_listing_reaches_fct_postings.sql#L5-L9):

```sql
select listings.fingerprint
from {{ ref('stg_jobscout__jobs') }} as listings
left join {{ ref('fct_postings') }} as postings using (fingerprint)
where listings.is_active
  and postings.fingerprint is null
```

## 12. Checking against the report: [`report_family_totals.sql`](../analyses/report_family_totals.sql)

One `GROUP BY ROLLUP` gives a row per role family plus a grand total, which the analysis lines up with the first line of jobscout's 2026-11-26 report.

From [lines 20 to 32](../analyses/report_family_totals.sql#L20-L32):

```sql
by_family as (

    select
        coalesce(roles.role_family, 'All open postings')  as role_family,
        grouping(roles.role_family)                       as is_total,
        min(roles.family_order)                           as family_order,
        count(*)                                          as open_postings

    from {{ ref('fct_postings') }} as postings
    inner join {{ ref('dim_role') }} as roles using (role_key)
    group by rollup (roles.role_family)

)
```

## 13. Checking against jobscout's own code: [`jobscout_postings()`](../scripts/compare_with_jobscout.py#L32-L45)

The script runs jobscout's `store.search()` and `classify()` on the same database, opened read-only, and compares the kept listing and role of every posting with the fact table.

From [`jobscout_postings()`](../scripts/compare_with_jobscout.py#L32-L45):

```python
def jobscout_postings() -> dict[str, str | None]:
    """Kept listing id -> role group, from jobscout's own functions."""
    sys.dont_write_bytecode = True  # leave no .pyc files behind in jobscout's folder
    sys.path.insert(0, str(JOBSCOUT))
    import jobscout  # noqa: E402
    import store  # noqa: E402

    market = json.loads((JOBSCOUT / "market.json").read_text(encoding="utf-8"))
    roles = {name: re.compile(pattern, re.I) for name, pattern in market["roles"].items()}
    conn = sqlite3.connect(f"{DB.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    rows = store.search(conn, results_per_page=10**9)["results"]
    conn.close()
    return {r["id"]: jobscout.classify(r["title"], roles) for r in rows}
```

## 14. Keeping the rules in step: [`source_rows()`](../scripts/sync_seeds.py#L57-L63)

The seeds are copies of jobscout's rules. The script reads `SOURCE_PRIORITY` out of `store.py` by parsing it, never importing it, and `--check` reports when a seed has drifted.

From [`source_rows()`](../scripts/sync_seeds.py#L57-L63):

```python
def source_rows(store_source: str) -> list[dict]:
    """SOURCE_PRIORITY from store.py's source text, read as a literal."""
    for node in ast.parse(store_source).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "SOURCE_PRIORITY" for t in node.targets):
            priority = ast.literal_eval(node.value)
            return [{"source_system": source, "priority": rank} for source, rank in priority.items()]
    raise SystemExit("SOURCE_PRIORITY not found in store.py")
```

## Where to go next

- [Design decisions and trade-offs](../ARCHITECTURE.md#design-decisions-and-trade-offs)
- [The model tests](../models/marts/_marts__models.yml)
- [jobscout](https://github.com/kevinmastascusa/jobscout), where the data comes from
