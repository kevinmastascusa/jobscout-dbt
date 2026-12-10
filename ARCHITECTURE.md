<!-- showcase:managed -->
# Architecture

jobscout-dbt is a dbt project that turns jobscout's job listings into a star schema in a local DuckDB file. It reads jobscout's SQLite database read-only through DuckDB's sqlite extension ([`profiles.yml`](profiles.yml#L13-L17)), builds staging, intermediate and mart models, tests them, and checks the result against jobscout's market report and against jobscout's own code. The README shows the [star schema](README.md#what-it-builds) and the [lineage](README.md#lineage); this page explains the code behind them.

## Layers

```mermaid
flowchart LR
  subgraph src["jobscout, read-only"]
    jobs[("jobs.db: jobs")]
  end
  subgraph rules["seeds, copied from jobscout"]
    prio[("source_priority")]
    pat[("role_patterns")]
  end
  stg["stg_jobscout__jobs (view)"]
  dedup["int_postings_deduped (view)"]
  roles["int_posting_roles (Python table)"]
  fct["fct_postings (table)"]
  dims["dim_company, dim_role, dim_date (tables)"]
  checks["analyses and compare_with_jobscout.py"]
  jobs --> stg --> dedup --> roles --> fct
  prio --> dedup
  pat --> roles
  dedup --> fct
  stg --> dims
  pat --> dims
  fct --> checks
  dims --> checks
```

| Layer | Models | Materialized as |
|---|---|---|
| Staging | [`stg_jobscout__jobs.sql`](models/staging/stg_jobscout__jobs.sql): one row per listing, renamed and typed | view |
| Intermediate | [`int_postings_deduped.sql`](models/intermediate/int_postings_deduped.sql): one row per open posting; [`int_posting_roles.py`](models/intermediate/int_posting_roles.py): its role group | view, and a Python table |
| Marts | [`fct_postings.sql`](models/marts/fct_postings.sql), [`dim_company.sql`](models/marts/dim_company.sql), [`dim_role.sql`](models/marts/dim_role.sql), [`dim_date.sql`](models/marts/dim_date.sql) | tables |

The materializations are set per folder in [`dbt_project.yml`](dbt_project.yml#L16-L23), and anonymous usage reporting is switched off there ([line 14](dbt_project.yml#L14)).

## How one posting is chosen

A listing is one row in jobscout's `jobs` table: one job on one source. A posting is one job after duplicates collapse.

```mermaid
flowchart TD
  all["every listing in jobs"] --> open{"is_active?"}
  open -->|"no"| staged["stays in staging only"]
  open -->|"yes"| group["group by fingerprint"]
  group --> best["lowest source priority: boards 0, Remotive 1, HN 2, unknown 9"]
  best --> first["then the lowest SQLite rowid, the copy stored first"]
  first --> posting["one row in int_postings_deduped"]
```

The rule lives in [`ranked`](models/intermediate/int_postings_deduped.sql#L21-L36), and [`listing_count`](models/intermediate/int_postings_deduped.sql#L26) records how many open listings each posting absorbed.

## Code map

| File | What's there |
|---|---|
| [`profiles.yml`](profiles.yml) | the DuckDB warehouse file (path from `JOBSCOUT_WAREHOUSE`, or `jobscout_warehouse.duckdb`), the sqlite extension, UTC as the time zone, and the read-only attach of jobscout's database (path from `JOBSCOUT_DB`, or `../jobscout/data/jobs.db`) |
| [`dbt_project.yml`](dbt_project.yml) | folders, materializations per layer, usage reporting off |
| [`models/staging/`](models/staging) | the source definition with freshness limits, the staging model, and its column tests |
| [`models/intermediate/`](models/intermediate) | the de-duplication view, the Python role model, their tests and the unit test |
| [`models/marts/`](models/marts) | the fact and three dimensions, and their tests |
| [`models/_docs.md`](models/_docs.md) | the doc blocks `dbt docs` shows for the overview, the staging model, the fingerprint, the company key and the fact |
| [`macros/date_key.sql`](macros/date_key.sql) | the yyyymmdd integer key for `dim_date` |
| [`seeds/`](seeds) | the two rule seeds and their tests |
| [`tests/`](tests) | two singular tests: no open listing lost, none counted twice |
| [`analyses/`](analyses) | the report's role table and family totals, rebuilt and compared |
| [`scripts/sync_seeds.py`](scripts/sync_seeds.py) | copies the rules from jobscout into the seeds, or checks that they still match |
| [`scripts/compare_with_jobscout.py`](scripts/compare_with_jobscout.py) | compares the fact table with jobscout's own `store.search()` and `classify()`, posting by posting |
| [`scripts/make_fixture_db.py`](scripts/make_fixture_db.py) | builds a small jobscout database of invented listings with jobscout's own code, for CI |
| [`.github/workflows/dbt-build.yml`](.github/workflows/dbt-build.yml) | CI: seed check, fixture, `dbt build`, freshness and the jobscout comparison, on every push and pull request and every Monday |
| [`.github/workflows/docs.yml`](.github/workflows/docs.yml) | builds the dbt docs site from the same fixture on every pull request, and publishes it to GitHub Pages on every push to main |
| [`.devcontainer/`](.devcontainer) | the dev container: a Python 3.13 image and the setup script that builds the fixture warehouse when the container is created |
| [`.github/workflows/devcontainer.yml`](.github/workflows/devcontainer.yml) | creates the dev container on every pull request and every push to main, then runs `dbt build` and the jobscout comparison inside it |

## Design decisions and trade-offs

### The same de-duplication rule as jobscout

**What:** open listings that share a fingerprint keep one copy: the best source, then the lowest SQLite rowid ([`ranked`](models/intermediate/int_postings_deduped.sql#L21-L36)). Staging keeps the rowid for that tie-break ([`source`](models/staging/stg_jobscout__jobs.sql#L5-L10)).
**Why:** the [header comment](models/intermediate/int_postings_deduped.sql#L1-L6): this is the copy jobscout's `store.search()` keeps, because SQLite scans a table in rowid order.
**Trade-off:** the tie-break follows the order rows were written to the SQLite file, and it decides almost every merge: on the 2026-11-26 crawl only 1 of the 1,047 merged postings spans two sources.

### A Python model for the role patterns

**What:** [`model()`](models/intermediate/int_posting_roles.py#L18-L31) compiles jobscout's title patterns with Python's `re` and gives each posting the first role that matches.
**Why:** the [docstring](models/intermediate/int_posting_roles.py#L1-L11): two patterns use regex lookarounds, which DuckDB's RE2 engine can't run, so rewriting them for SQL would drift from jobscout.
**Trade-off:** the build needs pandas and Python, and the matching runs title by title outside DuckDB's SQL engine. It reads only two columns, and took about 1.4 seconds for 10,707 titles here.

### Hash surrogate keys, computed on both sides

**What:** the fact computes its keys from natural keys with `dbt_utils.generate_surrogate_key` ([`final`](models/marts/fct_postings.sql#L18-L57)), and each dimension computes the same hash, for example [`dim_company.sql`](models/marts/dim_company.sql#L42-L52). `relationships` tests check that every fact key exists in its dimension ([`_marts__models.yml`](models/marts/_marts__models.yml#L22-L53)).
**Effect:** the fact and the dimensions don't read each other, so dbt can build them in parallel.
**Trade-off:** the hashing expression is repeated in several models. If one side changes, only the `relationships` tests catch it.

### An Unclassified member instead of null keys

**What:** [`dim_role.sql`](models/marts/dim_role.sql#L25-L39) adds an Unclassified row, and the fact maps a missing role to it ([line 27](models/marts/fct_postings.sql#L27)).
**Why:** the [header comment](models/marts/dim_role.sql#L1-L3): every posting points at a row, so joining to `dim_role` never drops a posting.
**Trade-off:** 7,842 of the 10,707 postings on this crawl land there, because jobscout's role groups only cover AI, data and cloud titles. Any count over all postings has to decide what to do with them.

### One date dimension, used twice

**What:** [`dim_date.sql`](models/marts/dim_date.sql#L15-L20) generates one row per day, and [`date_key`](macros/date_key.sql#L2-L4) turns a date into a yyyymmdd integer. The fact joins it twice, through the posted date and the first-seen date ([lines 28 to 29](models/marts/fct_postings.sql#L28-L29)). Title, location and url stay on the fact as degenerate dimensions ([header](models/marts/fct_postings.sql#L1-L4)).
**Why:** the [header comment](models/marts/dim_date.sql#L1-L3) calls it a role-playing dimension: one table, two meanings depending on the key used.
**Trade-off:** the calendar runs from the earliest date in the listings to the latest crawl, 6,201 days on this crawl.

### jobscout's rules as seeds, copied by a script

**What:** [`sync_seeds.py`](scripts/sync_seeds.py) copies the role patterns and families from `market.json` ([`role_rows()`](scripts/sync_seeds.py#L32-L54)) and `SOURCE_PRIORITY` from `store.py`, parsed rather than imported ([`source_rows()`](scripts/sync_seeds.py#L57-L63)). With `--check` it only reports and exits 1 when a seed is out of date ([`main()`](scripts/sync_seeds.py#L74-L102)).
**Why:** the [docstring](scripts/sync_seeds.py#L8-L10): dbt sees the rules in its lineage graph, and a clone builds without jobscout's code.
**Trade-off:** the seeds are copies and can drift. `--check` notices, and CI runs it against jobscout's latest code on every push and every Monday ([workflow](.github/workflows/dbt-build.yml)).

### A read-only source and no data in git

**What:** jobscout's database is attached with `read_only: true` ([`profiles.yml`](profiles.yml#L13-L17)), staging is a view, and the warehouse file, dbt's output and the installed packages are git-ignored ([`.gitignore`](.gitignore)).
**Why:** the [comment](profiles.yml#L1-L2): no secrets, the warehouse is a local file, and jobscout's database is only read.
**Trade-off:** a fresh clone can't build real numbers without a jobscout crawl next to it. With jobscout's code but no crawl, [`make_fixture_db.py`](scripts/make_fixture_db.py) builds a small database of invented listings, which is what CI builds from.

## Testing

`dbt build` runs each model's tests as part of the build:

- generic tests in the model YAML files: `unique` and `not_null` on keys, `accepted_values` on sources and families, `relationships` from every fact key to its dimension, `dbt_utils.equal_rowcount` between the two intermediate models ([`_int__models.yml`](models/intermediate/_int__models.yml#L54-L57)) and `dbt_utils.expression_is_true` on salary ranges and midpoints ([`_marts__models.yml`](models/marts/_marts__models.yml#L4-L11)) and on first and last sightings ([staging](models/staging/_jobscout__models.yml#L5-L8), [companies](models/marts/_marts__models.yml#L91-L94));
- five unit tests with mock rows: the de-duplication rule ([`_int__models.yml`](models/intermediate/_int__models.yml#L76-L100)); staging's board ids, company keys, flags and UTC times ([`_jobscout__models.yml`](models/staging/_jobscout__models.yml#L71-L107)); and the salary midpoint, the company aggregates and the weekend flag ([`_marts__models.yml`](models/marts/_marts__models.yml#L165-L231));
- three singular tests: every open listing reaches the fact ([test](tests/assert_every_open_listing_reaches_fct_postings.sql)), the absorbed listings add up to every open listing ([test](tests/assert_listing_counts_add_up.sql)), and every `*_at` column is a plain UTC `TIMESTAMP` ([test](tests/assert_timestamps_are_utc_without_time_zone.sql));
- source freshness limits on jobscout's table: a warning after 3 days without a crawl, an error after 14 ([`_jobscout__sources.yml`](models/staging/_jobscout__sources.yml#L16-L20)).

How much the tests catch is measured in [mutation-testing.md](docs/mutation-testing.md): small logic bugs planted in the models one at a time, each run through `dbt build` on the fixture. The staging, company, calendar and midpoint unit tests came out of that run: it found logic bugs the data tests let through.

Beyond the tests, two analyses rebuild numbers from jobscout's 2026-11-26 market report and compare them: the role table ([`report_roles_reconciliation.sql`](analyses/report_roles_reconciliation.sql)) and the family totals ([`report_family_totals.sql`](analyses/report_family_totals.sql)). [`compare_with_jobscout.py`](scripts/compare_with_jobscout.py) runs jobscout's own search and role code on the same database and compares posting by posting. On that crawl all 13 role rows and all four totals match, and the script finds the same 10,707 postings with the same roles. The commands are in the README's [Run it](README.md#run-it) section.

### CI on a fixture database

jobscout's real database is never in git, so [CI](.github/workflows/dbt-build.yml) checks out jobscout next to this repo and builds a stand-in. [`make_fixture_db.py`](scripts/make_fixture_db.py) writes 20 invented listings in two crawls through jobscout's own `make_job()`, `upsert()` and `close_missing()`, so the fixture has the schema, fingerprints, rowid order and open/closed flags a real crawl would produce. A hand-written table could quietly differ on any of those, and the de-duplication tie-break depends on rowid order. The listings cover each rule the models depend on: a job on a company board and on HN or Remotive, one title for two cities on one board, a listing closed between crawls, a board that fails to load (it closes nothing), the two lookaround titles, and salaries listed, parsed from text or missing. The script counts each case after building and fails when one drops to zero, and it replaces only a file it made itself (it stamps its databases with SQLite's `PRAGMA application_id`).

CI then runs `sync_seeds.py --check`, `dbt build`, `dbt source freshness` and `compare_with_jobscout.py` on that database. A scheduled run every Monday catches a change in jobscout that this repo hasn't followed yet.

**Trade-off:** the fixture shows the rules hold; it can't show the real numbers, which only a crawl gives. And because CI reads jobscout's main branch, a jobscout commit can turn this repo's build red with no change here. That is on purpose: it is the drift the weekly run exists to catch.

## Limits

- The fact table is a snapshot of the latest crawl. jobscout updates listings in place, so there is no history of title or salary changes.
- Real numbers need a jobscout crawl. The CI fixture covers the rules, not the market.
- The analyses hold the 2026-11-26 report numbers, so after a new crawl they show what changed instead of matching.
- Role groups come from title keywords, as in jobscout's report, so 7,842 of the 10,707 postings are Unclassified.
