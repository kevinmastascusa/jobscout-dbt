# jobscout-dbt

[![dbt build](https://github.com/kevinmastascusa/jobscout-dbt/actions/workflows/dbt-build.yml/badge.svg)](https://github.com/kevinmastascusa/jobscout-dbt/actions/workflows/dbt-build.yml)
[![dbt docs](https://github.com/kevinmastascusa/jobscout-dbt/actions/workflows/docs.yml/badge.svg)](https://kevinmastascusa.github.io/jobscout-dbt/)
[![dev container](https://github.com/kevinmastascusa/jobscout-dbt/actions/workflows/devcontainer.yml/badge.svg)](https://github.com/kevinmastascusa/jobscout-dbt/actions/workflows/devcontainer.yml)

A dbt project that models the job postings collected by jobscout, a job-board crawler, as a small star schema in DuckDB, and checks the result against jobscout's own market report. It runs locally with no cloud account and no credentials. jobscout's SQLite database is attached read-only, and no job data is copied into this repo.

Built and tested with dbt Core 1.12.7, dbt-duckdb 1.11.1 and DuckDB 2.0.1 on Python 3.13.

## What it builds

```mermaid
erDiagram
    dim_company ||--o{ fct_postings : company_key
    dim_role ||--o{ fct_postings : role_key
    dim_date ||--o{ fct_postings : posted_date_key
    dim_date ||--o{ fct_postings : first_seen_date_key

    fct_postings {
        varchar posting_key PK
        varchar fingerprint
        varchar listing_id
        varchar company_key FK
        varchar role_key FK
        int posted_date_key FK
        int first_seen_date_key FK
        varchar title
        boolean is_remote
        double salary_mid_usd
        bigint listing_count
    }
    dim_company {
        varchar company_key PK
        varchar company_name
        varchar company_natural_key
        varchar source_systems
    }
    dim_role {
        varchar role_key PK
        varchar role_name
        varchar role_family
        int match_order
    }
    dim_date {
        int date_key PK
        date date_day
        bigint iso_week
        boolean is_weekend
    }
```

jobscout stores a **listing** per job per source. The same job often appears more than once: one title posted for several cities, or the same job on a company board and in the Hacker News thread. Listings that share a **fingerprint** (normalized company name and normalized title) are one **posting**. `fct_postings` has one row per open posting.

On the 2026-11-26 crawl that is 14,512 listings (12,578 open), which collapse into 10,707 postings. 1,047 of those postings absorbed duplicates, up to 18 listings each. The dimensions hold 335 companies, 13 role groups plus an Unclassified member, and 6,201 days.

## Lineage

```mermaid
flowchart LR
    src[("jobscout jobs.db<br/>(read-only)")] --> stg[stg_jobscout__jobs]
    stg --> dedup[int_postings_deduped]
    prio[/seed: source_priority/] --> dedup
    dedup --> roles["int_posting_roles<br/>(Python model)"]
    pat[/seed: role_patterns/] --> roles
    dedup --> fct[fct_postings]
    roles --> fct
    stg --> dc[dim_company]
    stg --> dd[dim_date]
    pat --> dr[dim_role]
```

| Model | One row per | What it does |
|---|---|---|
| `stg_jobscout__jobs` (view) | listing, open or closed | Renames columns, turns 0/1 flags into booleans and ISO text into UTC timestamps, keeps SQLite's rowid. Filters nothing. |
| `int_postings_deduped` (view) | open posting | Collapses listings with the same fingerprint, keeping the copy jobscout's `store.search()` keeps. Adds `listing_count`. |
| `int_posting_roles` (Python, table) | open posting | Matches the title against jobscout's role patterns in order; the first match wins. |
| `fct_postings` (table) | open posting | Foreign keys to the three dimensions, salary measures, remote flag, and the posting's own title, location and url. |
| `dim_company` (table) | company | Display name, the sources it appears in, how many company boards it has, first and last seen. |
| `dim_role` (table) | role group | Role name, family (AI, Data or Cloud), match order and title pattern, plus Unclassified. |
| `dim_date` (table) | day | Calendar attributes for every day from the earliest posting date to the latest crawl. |

The seeds `role_patterns` and `source_priority` hold jobscout's two business rules (see below).

The [docs site](https://kevinmastascusa.github.io/jobscout-dbt/) shows the same lineage as a graph you can click through, with the description, columns and tests of every model. It is the site `dbt docs generate` produces, built from the invented listings described under [CI](#ci), so no listing from a real crawl is on it. Like this repo, the docs site shows the SQL of the two analysis files, and that SQL quotes figures from jobscout's market report of the 2026-11-26 crawl (see [Checking it against jobscout](#checking-it-against-jobscout)).

<!-- showcase:start -->
## Read the code

Each model, test and check is walked through with links to the exact lines. [ARCHITECTURE.md](ARCHITECTURE.md) covers the layers, the keys and what each design choice costs, and the [code tour](docs/CODE_TOUR.md) follows the data from the attached SQLite file to the checks against jobscout's report. The data comes from [jobscout](https://github.com/kevinmastascusa/jobscout), a job-board crawler that is public too.

Good places to start:

- The de-duplication rule, one `qualify row_number()` per fingerprint: [`ranked`](models/intermediate/int_postings_deduped.sql#L21-L36)
- The Python model that runs jobscout's regexes, lookarounds included: [`model()`](models/intermediate/int_posting_roles.py#L18-L31)
- The report check built with one `GROUP BY ROLLUP`: [`by_family`](analyses/report_family_totals.sql#L20-L32)
<!-- showcase:end -->

## Design decisions

**The same de-duplication rule as jobscout.** Among open listings with one fingerprint, keep the best source first (company boards, then Remotive, then HN; a source missing from the seed ranks last), then the copy jobscout stored first, meaning the lowest SQLite rowid. The second rule matters more than it looks. `store.search()` keeps the first copy SQLite returns, and a table scan returns rows in rowid order. On the 2026-11-26 crawl only 1 posting spans two sources, while 1,046 collapse copies from a single source, so the rowid tie-break decides almost every merge. DuckDB's sqlite extension exposes `rowid`, so the SQL can match it exactly.

**A Python model for the regexes.** The role patterns in jobscout's `market.json` are Python regular expressions, and two of them use lookarounds (`(?<!ai/)` in BI / Data Warehouse, a `(?!...)` guard in Cloud / Infrastructure). DuckDB's regex engine, RE2, has no lookarounds. Rewriting the patterns for RE2 would drift from jobscout, so `int_posting_roles` runs them with Python's `re`, the same engine jobscout uses. It reads only `job_id` and `title`, so it takes a second or two.

**Hash surrogate keys.** `company_key`, `role_key` and `posting_key` are `dbt_utils.generate_surrogate_key` (an md5 hash) of a natural key: the normalized company name, the role name, the fingerprint. `fct_postings` computes the same hashes from its own columns instead of looking keys up in the dimensions, so the fact and the dimensions do not depend on each other and build in parallel. `relationships` tests then prove that every key in the fact exists in its dimension. `dim_date` keeps the readable yyyymmdd integer key that date dimensions usually use.

**An Unclassified member instead of null keys.** 7,842 of the 10,707 postings match none of the 13 role patterns. They point at an Unclassified row in `dim_role` rather than at nothing, so an inner join to `dim_role` never drops a posting and `role_key` can be tested `not_null`.

**A role-playing date dimension.** `dim_date` is joined twice, through `posted_date_key` and `first_seen_date_key`. One table serves both meanings.

**Degenerate dimensions.** Title, location and url describe only their own posting, so they stay on the fact. A dimension for them would have one row per fact row.

**Business rules as seeds.** `scripts/sync_seeds.py` copies `roles` and `role_families` from jobscout's `market.json` and `SOURCE_PRIORITY` from its `store.py` (parsed, not imported) into the two seeds, and uses nothing else from either file. `--check` exits 1 when a seed has drifted from jobscout, and a role listed in two families is refused because `dim_role` gives each role one family.

**Read-only source, no data in git.** `profiles.yml` attaches jobs.db with `read_only: true`, staging is a view, and the DuckDB warehouse file is git-ignored. The repo holds only code, docs and the two rule seeds.

## Tests

`dbt build` runs 76 data tests and 5 unit tests.

- **Generic tests:** `unique` and `not_null` on every key, `accepted_values` for sources, salary sources and role families, `relationships` from every fact key to its dimension, `dbt_utils.equal_rowcount` between the dedup and role models, and `dbt_utils.expression_is_true` for `salary_min_usd <= salary_max_usd`, for the midpoint lying inside that range, and for `first_seen_at <= last_seen_at` on listings and companies.
- **Singular tests** in `tests/`: every open listing reaches `fct_postings`, and `listing_count` sums to the number of open listings. Together with `unique` on the fingerprint, these show that de-duplication merges listings without dropping or double counting any. A third keeps every `*_at` column a plain UTC `TIMESTAMP`, so a reader in another time zone sees the same dates.
- **Unit tests** with mock rows:
  - `int_postings_deduped`, six listings: a company board copy beats HN, the earlier-stored board copy beats the later one, a closed listing is ignored, and a source missing from the priority seed ranks last. Reversing the rowid tie-break makes it fail.
  - `stg_jobscout__jobs`, one listing per source: board ids, the company half of the fingerprint, the 0/1 remote and active flags, and times converted to UTC.
  - `dim_company`: the most-used display name, each source and board counted once, and the span from the earliest first sighting to the latest last sighting.
  - `dim_date`: only Saturday and Sunday are weekend days.
  - `fct_postings`: the salary midpoint is null when an end is missing or 0, as in jobscout's report.
- **Source freshness:** `dbt source freshness` warns when the newest crawl is more than 3 days old and errors after 14.

[Mutation testing](docs/mutation-testing.md) measures what these tests catch. Planting small logic bugs in the models one at a time, 19 of the 31 that change the output passed the earlier 73 tests. All 19 fail the build now.

### CI

[GitHub Actions](.github/workflows/dbt-build.yml) runs all of the above on every push to main, on every pull request, and every Monday, without jobscout's real database (it never goes in git). It checks out jobscout next to this repo, then:

1. `scripts/sync_seeds.py --check`: the seeds still match jobscout's `market.json` and `store.py`.
2. `scripts/make_fixture_db.py`: builds a stand-in database of 20 invented listings in two crawls, written by jobscout's own `make_job()`, `upsert()` and `close_missing()`, so the schema, fingerprints and rowid order are what a real crawl produces. The listings cover a job on a company board and on HN or Remotive, one title for two cities on one board, a listing closed between crawls, a board that fails to load, the two lookaround titles, and salaries listed, parsed from text or missing. The script fails if any of those cases drops out.
3. `dbt build`, then `dbt source freshness`.
4. `scripts/compare_with_jobscout.py`: the 15 postings in the fixture match jobscout's own search and roles.

The checks were tested by breaking the rule on purpose: changing the de-duplication tie-break to keep the last stored copy fails the unit test, and on the fixture the comparison with jobscout finds the wrong kept listing too.

The Monday run is there because jobscout can change without a commit here: a new column, a renamed source or an edited role pattern turns the build red until this repo follows.

A second workflow, [dbt docs](.github/workflows/docs.yml), builds the docs site on every pull request and publishes it to GitHub Pages on every push to main.

A third workflow, [dev container](.github/workflows/devcontainer.yml), creates the dev container on every pull request and every push to main, and runs `dbt build` inside it (see [In a codespace](#in-a-codespace)).

[Dependabot](.github/dependabot.yml) looks for newer versions once a month and opens one pull request for the four pinned packages and one for the actions the workflows use, so the build tests each set of updates together.

## Checking it against jobscout

1. `analyses/report_roles_reconciliation.sql` rebuilds the Roles table of jobscout's report (open jobs, remote share, median listed salary and how many salaries it uses) and compares each row with `out/market-2026-11-26.md`. All 13 rows match. It rounds with `round_even()`, because Python's `round()` sends halves to the even neighbour.
2. `analyses/report_family_totals.sql` rebuilds the report's first line with one `GROUP BY ROLLUP`: 1,940 AI, 498 data and 427 cloud postings out of 10,707. All four numbers match.
3. `scripts/compare_with_jobscout.py` runs jobscout's own `store.search()` and `classify()` on the same database and compares posting by posting. On the 2026-11-26 crawl: the same 10,707 kept listings, and the same role group for every one.

The report numbers belong to the 2026-11-26 crawl. After a new crawl, `matches_report = false` marks what changed since then.

## Run it

Needs jobscout's database at `../jobscout/data/jobs.db`, or set `JOBSCOUT_DB` to its path. Run every command from this folder, where dbt finds `profiles.yml`.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
dbt deps
dbt build
```

On macOS or Linux, activate with `source .venv/bin/activate`.

Look at the results:

```powershell
dbt show --select report_roles_reconciliation --limit 20
dbt show --select report_family_totals
python scripts/compare_with_jobscout.py
dbt docs generate
dbt docs serve --port 8481
```

Query the star schema directly, for example the companies with the most remote data postings:

```powershell
dbt show --inline "select c.company_name, count(*) as remote_data_postings from {{ ref('fct_postings') }} f join {{ ref('dim_role') }} r using (role_key) join {{ ref('dim_company') }} c using (company_key) where r.role_family = 'Data' and f.is_remote group by all order by 2 desc" --limit 10
```

After changing role patterns in jobscout's `market.json`:

```powershell
python scripts/sync_seeds.py
dbt build
```

Run `dbt build` when no jobscout crawl is running, so SQLite is not mid-write.

### Without a crawl

To run what CI runs, with jobscout's code next to this folder but no crawl, point both paths at the fixture. Your own warehouse file and jobscout's database are left alone.

```powershell
$env:JOBSCOUT_DB = "fixture/jobs.db"
$env:JOBSCOUT_WAREHOUSE = "fixture/warehouse.duckdb"
python scripts/make_fixture_db.py --out $env:JOBSCOUT_DB
dbt build
python scripts/compare_with_jobscout.py
```

Clear both variables afterwards (`Remove-Item Env:JOBSCOUT_DB, Env:JOBSCOUT_WAREHOUSE`) to go back to the real crawl.

### In a codespace

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/kevinmastascusa/jobscout-dbt)

The repo has a [dev container](.devcontainer/devcontainer.json): a description of a ready-made Linux environment that GitHub Codespaces and VS Code can start. Creating it runs [`setup.sh`](.devcontainer/setup.sh), which clones jobscout into a git-ignored `.jobscout` folder, installs the pinned packages into `.venv`, builds the fixture and runs `dbt build` and the comparison with jobscout. The container sets the two fixture variables above, so it opens on a warehouse built from the invented listings.

GitHub Actions checks the dev container on every pull request: the [dev container workflow](.github/workflows/devcontainer.yml) creates it with the Dev Containers project's own action, lets `setup.sh` finish, and then runs `dbt build` and the comparison with jobscout inside it.

## Limits

- `fct_postings` is a snapshot of the latest crawl. jobscout updates each listing's row in place, so the database keeps no history of title or salary changes, and closed listings appear only in staging.
- Coverage is what jobscout crawls (the company boards it lists, HN and Remotive), not the whole job market.
- Role groups come from title keywords, so they are approximate in the same way as jobscout's report.

## Ideas for extending it

- A dbt snapshot of `stg_jobscout__jobs` taken after each crawl, to keep history as a type 2 slowly changing dimension.
- A posting-to-skill bridge table from `market.json`'s skill patterns, to rebuild the report's skill shares. That means matching every description in Python, which suits an incremental model that only processes new postings.
- A BigQuery target. The Python role model is the obstacle: BigQuery's regex engine is RE2 too, and dbt runs Python models on BigQuery through Dataproc.
