# Mutation testing the models

Do this repo's tests catch logic bugs, or only broken keys and nulls? To find out, small bugs were planted in the SQL models one at a time, and `dbt build` was run on the CI fixture after each one. A planted bug that makes the build fail is **killed**. One that leaves the build green is a **survivor**: a bug that would ship.

Before the tests added on this branch, 19 of the 31 planted bugs that change the output survived all 73 tests. After, all 19 fail the build. An off-the-shelf profiler, Recce's profile diff, flags 16 of the 19 for a reviewer to look at. Every number below was measured on this repo and its 20-listing fixture; none is an estimate.

## Two runs

| | Run 1 (2026-12-08) | Run 2 (2026-12-09) |
|---|---|---|
| Mutants | 47, every site that matches ten operators in the six SQL models | the 19 survivors of run 1 |
| Code | the models at `b034a33` | `b034a33` (before) and `2917a4d` (after) |
| Data | the 20-listing fixture, then jobscout's real crawl database (10,707 postings) | the 20-listing fixture |
| Harness | its own, separate from run 2's | a throwaway script; the table of mutants below is enough to repeat it |

Run 2 reproduced run 1's result on the 19 survivors before writing any test, so both runs agree on the starting point.

## Method

- **One change at a time.** Each mutant is one text replacement on one line of one model, applied to a copy of the project, never to the repo itself.
- **The CI fixture.** `scripts/make_fixture_db.py` writes 20 invented listings in two crawls through jobscout's own code: 19 open listings, which collapse into 15 postings. Every run in run 2 reads the same fixture file.
- **Killed or survived.** A mutant is killed when `dbt build` fails: a data test or unit test fails, or a model errors. It survives when the build passes.
- **Does it change anything?** After each build, the four mart tables (`fct_postings`, `dim_company`, `dim_date`, `dim_role`) are read back, rows and column types, and compared with an unmutated build on the same fixture. A mutant that changes nothing is **equivalent** on this data: no test that reads the data could catch it, so it is left out of the score.
- **Tools:** dbt Core 1.12.7, dbt-duckdb 1.11.1, DuckDB 2.0.1, Python 3.13.

## Operators

Run 1 applied ten operators at every site where they fit:

| Operator | Sites |
|---|---:|
| Join type swap | 3 |
| Drop a `where` condition | 1 |
| Flip an `order by` direction or drop a tie-break | 6 |
| Drop a `coalesce` default | 3 |
| Drop a boolean term or an `in` list item | 5 |
| Shift a comparison boundary (`>=` to `>`, `= 1` to `= 0`) | 12 |
| Change arithmetic (`+` to `-`, `/ 2` to `/ 1`) | 3 |
| Swap an aggregate (`min` and `max`, `count(distinct)` to `count`) | 7 |
| `union all` to `union` | 1 |
| Drop a time zone conversion or a `distinct`, change a split index or date step | 6 |
| **Total** | **47** |

## Before: 12 of 31

Of run 1's 47 mutants, 2 did not build and 14 changed no mart output on the fixture. That leaves 31 that change the output. The 73 tests (72 data tests and 1 unit test) killed 12 of them:

- **The one unit test killed all 6** output-changing mutants in `int_postings_deduped` (M11, M13, M14, M16, M17, M19).
- **The 72 data tests killed 6 of the 25** in the other five models: `relationships` tests killed M20 and M41 to M44, and `unique` on `dim_company.company_key` killed M32.

The other 19 survived. Run 1 found the same 19 surviving on the real crawl database, so these are not bugs that only a 20-row fixture misses. Run 2 applied each one to `b034a33` and got the same result: all 19 change the marts, and all 19 pass `dbt build`.

## The 19 survivors and what catches them now

"What it does" is what run 2 saw in the marts on the fixture. "Caught by" lists the tests that fail at `2917a4d`.

| ID | Model and line | Change | What it does | Caught by |
|---|---|---|---|---|
| M01 | `stg_jobscout__jobs` 20 | drop `'workable'` from the board sources | Workable listings lose their board id | staging unit test |
| M02 | `stg_jobscout__jobs` 20 | drop `'greenhouse'` from the board sources | Greenhouse listings lose their board id | staging unit test |
| M03 | `stg_jobscout__jobs` 24 | `split_part(fingerprint, '\|', 1)` to `2` | the company key becomes the title half: `dim_company` grows from 6 rows to 16, and `fct_postings` hashes the same wrong key, so `relationships` still passes | staging unit test |
| M04 | `stg_jobscout__jobs` 27 | `remote = 1` to `remote = 0` | every remote flag is inverted | staging unit test |
| M05 | `stg_jobscout__jobs` 27 | `remote = 1` to `remote >= 0` | every posting is remote | staging unit test |
| M06 | `stg_jobscout__jobs` 34 | drop `at time zone 'UTC'` on `posted_at` | the column becomes `TIMESTAMP WITH TIME ZONE` | timestamp type test |
| M07 | `stg_jobscout__jobs` 35 | the same on `first_seen_at` | the same, in `fct_postings` and `dim_company` | timestamp type test |
| M08 | `stg_jobscout__jobs` 36 | the same on `last_seen_at` | the same, in `fct_postings` and `dim_company` | timestamp type test |
| M09 | `stg_jobscout__jobs` 37 | `active = 1` to `active = 0` | `fct_postings` keeps only the closed listing, 1 row instead of 15; both singular tests read the same flag, so they still agree | staging unit test |
| M10 | `stg_jobscout__jobs` 37 | `active = 1` to `active >= 0` | the closed listing counts as open, 16 rows instead of 15 | staging unit test |
| M27 | `fct_postings` 46 | `/ 2` to `/ 1` | every salary midpoint doubles | midpoint unit test, midpoint-in-range test |
| M28 | `fct_postings` 46 | `+` to `-` | every salary midpoint turns negative | midpoint unit test, midpoint-in-range test |
| M31 | `dim_company` 23 | `count(*) desc` to `asc` | the least-used display name wins: Acme Inc. becomes Acme | `dim_company` unit test |
| M34 | `dim_company` 32 | drop `distinct` in `string_agg` | a source repeats in `source_systems` once per listing | `dim_company` unit test |
| M35 | `dim_company` 33 | `count(distinct board_id)` to `count(board_id)` | `board_count` counts listings, not boards | `dim_company` unit test |
| M36 | `dim_company` 34 | `min(first_seen_at)` to `max` | first seen becomes the latest first sighting | `dim_company` unit test |
| M37 | `dim_company` 35 | `max(last_seen_at)` to `min` | last seen becomes the earliest last sighting | `dim_company` unit test |
| M45 | `dim_date` 33 | `isodow >= 6` to `> 6` | Saturday is no longer a weekend day | `dim_date` unit test |
| M46 | `dim_date` 33 | `isodow >= 6` to `>= 5` | Friday becomes a weekend day | `dim_date` unit test |

The midpoint-in-range test was measured on its own at `d4f0d92`, before the midpoint unit test existed. At `2917a4d` the unit test fails first, and dbt skips the model and its data tests.

## After: 31 of 31

| | Before, `b034a33` | After, `2917a4d` |
|---|---|---|
| Tests in `dbt build` | 72 data tests, 1 unit test | 76 data tests, 5 unit tests |
| The 19 survivors killed (run 2) | 0 of 19 | 19 of 19 |
| Output-changing mutants killed | 12 of 31 (run 1) | 31 of 31 |

The after score adds run 2's 19 to run 1's 12. Run 2 did not repeat those 12. Every test that killed them is unchanged on this branch, and adding tests cannot turn a failing build green, so they stay killed. An independent re-run of all 47 mutants against `2917a4d` is the check on this count.

## The tests added

| Test | Kind | What it asserts | Survivors it catches |
|---|---|---|---|
| `staging_reads_boards_company_keys_flags_and_utc_times` | unit, `stg_jobscout__jobs` | one listing per source: board ids for company boards only, the company half of the fingerprint, the 0/1 flags in all four combinations, a -05:00 offset and a Remotive date without one read as UTC | M01 to M05, M09, M10 |
| `assert_timestamps_are_utc_without_time_zone` | singular | every `*_at` column in staging, dedup, `fct_postings` and `dim_company` is a plain `TIMESTAMP` | M06 to M08 |
| `fct_postings_midpoint_needs_both_salary_ends` | unit, `fct_postings` | the midpoint is the mean of both ends, and null when an end is missing or 0 | M27, M28 |
| `salary_mid_usd between salary_min_usd and salary_max_usd` | data, `fct_postings` | a midpoint lies inside its range | M27, M28 |
| `dim_company_aggregates_its_listings` | unit, `dim_company` | the most-used name wins (ties alphabetical), each source and board counts once, the span runs from the earliest first sighting to the latest last sighting | M31, M34 to M37 |
| `dim_date_marks_saturday_and_sunday_as_weekend` | unit, `dim_date` | the calendar runs from the posting day to the last crawl, and only Saturday and Sunday are weekend days | M45, M46 |
| `first_seen_at <= last_seen_at` | data, `stg_jobscout__jobs` and `dim_company` | no listing or company is last seen before it was first seen | none |

Each test states a rule the models are meant to follow, taken from the model docs, the SQL comments or jobscout's own code, rather than the symptom of one mutant. The midpoint rule, for example, is jobscout's `median_salary()`, which skips a missing or zero end.

The four new unit tests catch 16 of the 19 survivors. The other three are a type change that only a test on column types can see.

## Next to a profiler

Could a data profiler have caught the 19 without new tests? [Recce](https://github.com/DataRecce/recce) (1.75.0, open source, run locally with no account and its telemetry switched off) compares two builds of a dbt project. Its profile diff computes, for every column of a model, the type, row count, share of nulls, distinct count and share, whether the column is unique, and the min, max, mean and median, then reports a check as a mismatch when any of these differ.

For each survivor, the unmutated `b034a33` was built into a `base` schema and the mutant into `main` of the same DuckDB file, and `recce run` ran one profile diff per mart. A control run with no mutation reported no mismatch.

| Detector | Survivors flagged | What it is |
|---|---:|---|
| Tests at `b034a33` (72 data, 1 unit) | 0 of 19 | pass or fail inside `dbt build` |
| Recce profile diff of the four marts | 16 of 19 | a review aid: a known-good build against the new one |
| Run 1's summary profile (row counts, null counts, numeric sums) | 8 of 19 | a review aid, from run 1 |
| Tests at `2917a4d` (76 data, 5 unit) | 19 of 19 | pass or fail inside `dbt build` |

- **What Recce sees that row counts and sums miss.** The type change in M06 to M08 (`data_type`, and the min and max, which now carry a time zone). The share of true values in a boolean, so an inverted `is_remote` (M04) and a shifted weekend (M45, M46) show up even though no row, null or distinct count moves. The latest first sighting replacing the earliest (M36), through the column's max and distinct count.
- **What it misses: M31, M34 and M37.** Each one changes values without changing any column's summary. Acme Inc. becomes Acme (M31) and a source list repeats a name (M34), but the number of distinct names and lists stays the same, and Recce takes no min or max of text. In M37 each company's last sighting moves earlier, yet the earliest and latest across all companies and the number of distinct values stay the same.
- **A profile diff is not a test.** It needs a trusted build to compare against, and it flags every change, intended or not; deciding which flag is a bug is left to whoever reads it. The tests fail the build on their own, with no base build and no reader.

## What the tests still miss

- **The tests were written with the 19 survivors in view.** 31 of 31 shows that the known gaps are closed. It does not show how the tests do on bugs nobody has listed yet.
- **Equivalent on the fixture is not the same as harmless.** The fixture has no salary with a missing or zero end, so dropping either half of the midpoint's zero check (line 45 of `fct_postings`) changes no fixture output. Run 2 tried both changes: they pass every test at `b034a33` and fail the midpoint unit test at `2917a4d`. Mock rows in a unit test reach cases the data does not have. Which of run 1's 14 equivalent mutants hide a rule like this was not examined.
- **The `first_seen_at <= last_seen_at` checks catch none of the 19, by construction.** M36 moves a company's first sighting to the latest one, which is still no later than its last sighting; M37 moves the last sighting to the earliest one, which is still no earlier than the first. These checks guard jobscout's data, not this repo's SQL. The `dim_company` unit test catches both.
- **The type test checks types, not values.** dbt runs in UTC (`profiles.yml`), so M06 to M08 give the same instants there, and no value check can tell them apart. The bug shows for readers in another zone, as DuckDB's CLI and Python client default to the machine's zone. Run 2 read M08's warehouse in a session set to `America/New_York`: one company was last seen before it was first seen. In UTC, none.
- **The score counts `dbt build` only.** CI also runs `scripts/compare_with_jobscout.py`, which fails on M09 and M10 (measured) because the kept postings no longer match jobscout's own search. CI already caught those two before this branch; the unit test now catches them inside `dbt build`.
- **Not mutated:** the Python role model `int_posting_roles`, the `date_key` macro, the seeds and the analyses. The roles are checked posting by posting by `compare_with_jobscout.py`.
- **Small and single-line.** One fixture of 20 invented listings, and every mutant is a one-line change. A real bug can span lines or models.

## Prior art

[dbt-saboteur](https://github.com/johnmikel/dbt-saboteur) (Go, MIT, created 2026-10-31) is a command-line tool that does this kind of run for any dbt project: it copies the project, plants mutations, runs `dbt build` and reports which survive. Nothing here replaces it. This page is a measurement of one repo's tests, and the change it led to is the tests themselves. Mutation testing itself is decades older than dbt.

## Repeat one mutant

In a clone you can throw away, with jobscout's code next to it (see the README's [Without a crawl](../README.md#without-a-crawl)):

```powershell
$env:JOBSCOUT_DB = "fixture/jobs.db"
$env:JOBSCOUT_WAREHOUSE = "fixture/warehouse.duckdb"
python scripts/make_fixture_db.py --out $env:JOBSCOUT_DB
dbt build
```

Then change one line from the table above, for example `isodow(date_day) >= 6` to `>= 5` on line 33 of `models/marts/dim_date.sql` (M46), and run `dbt build` again. At `b034a33` it passes; at `2917a4d` it fails on `dim_date_marks_saturday_and_sunday_as_weekend`.
