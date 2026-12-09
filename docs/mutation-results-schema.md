# Mutation results: the JSON

[`mutation-results/results.json`](mutation-results/results.json) holds every result of run 2 in [mutation-testing.md](mutation-testing.md), one row per mutant, for a viewer to load. [`scripts/mutation_results.py`](../scripts/mutation_results.py) writes it from the files the runs recorded. It runs nothing again and adds no estimate. Re-running it on the same recorded files gives the same bytes.

```
python scripts/mutation_results.py --recorded <folder of recorded runs>
```

The script's docstring lists the recorded files it reads.

## Top level

| Field | What it holds |
|---|---|
| `schema_version` | `1` |
| `states` | `before` (`b034a33`, 72 data tests and 1 unit test) and `after` (`2917a4d`, 76 and 5): full commit, short commit, subject, test counts |
| `fixture` | the builder script, its file's SHA-256, 20 listings, 19 open, 15 postings in `fct_postings` |
| `tools` | dbt Core, dbt-duckdb, DuckDB and Recce versions |
| `recorded_between` | the first and last `generated_at` of the dbt runs read |
| `real_crawl` | `included: false`. No mutant ran on the real crawl database. |
| `check_types` | the six checks below, with a label each |
| `summary` | counts per state: builds failed, mutants caught by any test, mutants caught by each check |
| `tests` | every test at `after`, keyed by test name |
| `control` | the unmutated build, laid out like a mutant's `results` |
| `mutants` | 21 rows: the 19 survivors of run 1 (`M..`) and the two zero-end mutants of run 2 (`F1`, `F2`) |

## Check types

| `id` | What it is | Runs at |
|---|---|---|
| `existing_data_tests` | the 72 data tests at `b034a33` | both states |
| `existing_unit_test` | `dedup_keeps_best_source_then_first_stored` | both states |
| `new_data_tests` | the 4 data tests added on the branch | `after` |
| `new_unit_tests` | the 4 unit tests added on the branch | `after` |
| `profiler_recce` | Recce's profile diff of the four marts, unmutated build against mutant build | `before`, the 19 survivors only |
| `ci_compare_script` | `scripts/compare_with_jobscout.py`, run on each mutant's warehouse | `before`, the 19 survivors only |

The model SQL is the same at both commits: the branch changed only test YAML and `tests/`. So Recce and the compare script would see the same data at `after`. They were not run again there, and their `after` verdict is `not run`.

## A test (`tests.<name>`)

| Field | What it holds |
|---|---|
| `unique_id` | dbt's id for the test |
| `kind` | `generic`, `singular` or `unit` |
| `test` | the generic test (`not_null`, `dbt_utils.expression_is_true`), the singular test's name, or `unit_test` |
| `model`, `column` | what the test is attached to, or `null` |
| `arguments` | the generic test's arguments, without `model` |
| `reads` | the models and seeds it reads |
| `file` | where it is defined |
| `description` | unit tests only: what the mock rows cover |
| `check_type` | one of the four test check types |
| `in_states` | `["after"]` for a new test, `["before", "after"]` for an existing one |

## A mutant (`mutants[]`)

| Field | What it holds |
|---|---|
| `id` | `M01` to `M46` as numbered by run 1, or `F1`, `F2` |
| `source` | `run_1_survivor` or `run_2_zero_end` |
| `model`, `file`, `line` | the model, its SQL file and the 1-based line changed |
| `operator` | `in_list_item_drop`, `split_index_change`, `comparison_boundary_shift`, `time_zone_drop`, `arithmetic_change`, `order_by_flip`, `distinct_drop`, `aggregate_swap` or `boolean_term_drop` |
| `change` | `find` and `replace` (the exact text, replaced once), and the whole line before and after |
| `output_change` | what the mutant did to the four marts on the fixture, against the unmutated build: `changes_output`, `changed_tables`, and per table the row counts, `content_changed` and `type_changes` |
| `results.before`, `results.after` | one state result each, below |

`F1` and `F2` have `changes_output: false`: the fixture has no salary with a zero end, so they change nothing it holds. Only the midpoint unit test's mock rows reach them.

## A state result (`results.before`, `results.after`)

| Field | What it holds |
|---|---|
| `commit` | the short commit the state was measured at |
| `dbt_build` | the single `dbt build` CI runs: `exit_code`, `result` (`survived` or `killed`), test statuses counted, model and seed statuses counted, and the tests that failed |
| `separate_steps` | `after` only: exit codes of `dbt seed`, `dbt run` and `dbt test` run one after another |
| `checks.<check type>` | the verdict for each check type, below |
| `tests.<name>` | every test at that commit: `status` (`pass`, `fail`, `error`, `skipped`), `failures` (rows returned, or 1 for a unit test diff), and `output` |

`output` is dbt's recorded message with carriage returns removed: `Got 5 results, configured to fail if != 0` for a data test, or the row diff for a unit test. dbt records no message when a test passes, so a pass reads `not recorded`. Its `failures: 0` is the record.

At `before` nothing failed, so the one build ran every test. At `after` a failing unit test makes `dbt build` skip the model it tests and every test downstream. So the `tests` and `checks` at `after` come from `dbt test` run on its own after `dbt run`, where nothing is skipped. `dbt_build` still shows what the CI build reported.

## Verdicts

| Verdict | Test check types | `profiler_recce` | `ci_compare_script` |
|---|---|---|---|
| `caught` | at least one test in the group failed | Recce counted at least one check under "Data Mismatch Detected" | the script exited non-zero |
| `missed` | every test in the group passed | no check mismatched | the script exited 0 |
| `not present` | the group has no tests at this commit | | |
| `not run` | | not run for this mutant or state | not run for this mutant or state |
| `incomplete` | a test was skipped and none failed (no row has it) | | |

A test check's verdict also carries `tests` (how many) and `failed` (their names).

`profiler_recce` also carries the following fields:
- `checks_run`, `mismatched_checks`, `incomplete_checks`: Recce's own counts, from its summary.
- `flagged_models`.
- `differences`: one entry per mart, column and statistic that differ, with the `base` and `current` values from Recce's profile. Recce's statistics are `data_type`, `row_count`, `not_null_proportion`, `distinct_proportion`, `distinct_count`, `is_unique`, `min`, `max`, `avg` and `median`.

`ci_compare_script` also carries `exit_code` and the script's `output`.

On `control` there is no bug to catch, so a silent check reads `quiet` and a check that fires reads `false_alarm`. Every check that ran on the control is `quiet`.
