"""Write docs/mutation-results/results.json from the recorded mutation runs of 2026-12-09.

Nothing is run again here. The script reads what the runs recorded and joins it into one file
a viewer can load: dbt's run_results.json and manifest.json, Recce's state and summary for
each profile diff, the output of CI's compare script, and the harness's snapshot of the four
marts. docs/mutation-results-schema.md describes the fields; docs/mutation-testing.md the
method and the findings.

    python scripts/mutation_results.py --recorded <folder of recorded runs>
    python scripts/mutation_results.py --recorded <folder> --out other.json

The recorded folder is laid out the way the runs wrote it. <id> is a mutant id, or BASE (or
CONTROL for Recce) for the unmutated build on the same fixture:

  before.json, mid-before.json        harness verdict and mart snapshot per mutant at b034a33
  after.json, mid-after.json          harness verdict per mutant at 2917a4d
  after-bytype.json                   exit codes of the separate seed, run and test steps
  compare-before-full.json            compare_with_jobscout.py exit code and output at b034a33
  fixture-jobs.db                     the fixture every run read
  runs-before/<id>/run_results.json   dbt build at b034a33; BASE also keeps manifest.json
  runs-mid-before/<id>/...            the same for F1 and F2
  runs-after/<id>/run_results.json    dbt build at 2917a4d
  runs-mid-after/<id>/...             the same for F1 and F2
  runs-after-bytype/<id>/run_results_{seed,run,test}.json
                                      dbt seed, run and test as separate steps at 2917a4d, so a
                                      failing unit test cannot skip the data tests; BASE also
                                      keeps manifest.json
  runs-recce/<id>/recce_state.json, recce_summary.md

Git is read for the model lines, so run it from a clone that has both commits.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import subprocess
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_VERSION = 1
MARTS = ["fct_postings", "dim_company", "dim_date", "dim_role"]
STATES = {"before": "b034a33", "after": "2917a4d"}

STG = "models/staging/stg_jobscout__jobs.sql"
FCT = "models/marts/fct_postings.sql"
DCO = "models/marts/dim_company.sql"
DDA = "models/marts/dim_date.sql"

# (id, source, file, line, find, replace, operator). Each mutant replaces `find` once on `line`.
MUTANTS = [
    ("M01", "run_1_survivor", STG, 20, "'ashby', 'workable')", "'ashby')", "in_list_item_drop"),
    ("M02", "run_1_survivor", STG, 20, "('greenhouse', 'lever',", "('lever',", "in_list_item_drop"),
    ("M03", "run_1_survivor", STG, 24, "split_part(fingerprint, '|', 1)", "split_part(fingerprint, '|', 2)",
     "split_index_change"),
    ("M04", "run_1_survivor", STG, 27, "remote = 1", "remote = 0", "comparison_boundary_shift"),
    ("M05", "run_1_survivor", STG, 27, "remote = 1", "remote >= 0", "comparison_boundary_shift"),
    ("M06", "run_1_survivor", STG, 34, "cast(posted as timestamptz) at time zone 'UTC'",
     "cast(posted as timestamptz)", "time_zone_drop"),
    ("M07", "run_1_survivor", STG, 35, "cast(first_seen as timestamptz) at time zone 'UTC'",
     "cast(first_seen as timestamptz)", "time_zone_drop"),
    ("M08", "run_1_survivor", STG, 36, "cast(last_seen as timestamptz) at time zone 'UTC'",
     "cast(last_seen as timestamptz)", "time_zone_drop"),
    ("M09", "run_1_survivor", STG, 37, "active = 1", "active = 0", "comparison_boundary_shift"),
    ("M10", "run_1_survivor", STG, 37, "active = 1", "active >= 0", "comparison_boundary_shift"),
    ("M27", "run_1_survivor", FCT, 46, "/ 2", "/ 1", "arithmetic_change"),
    ("M28", "run_1_survivor", FCT, 46, "postings.salary_min_usd + postings.salary_max_usd",
     "postings.salary_min_usd - postings.salary_max_usd", "arithmetic_change"),
    ("M31", "run_1_survivor", DCO, 23, "order by count(*) desc", "order by count(*) asc", "order_by_flip"),
    ("M34", "run_1_survivor", DCO, 32, "string_agg(distinct source_system", "string_agg(source_system",
     "distinct_drop"),
    ("M35", "run_1_survivor", DCO, 33, "count(distinct board_id)", "count(board_id)", "aggregate_swap"),
    ("M36", "run_1_survivor", DCO, 34, "min(first_seen_at)", "max(first_seen_at)", "aggregate_swap"),
    ("M37", "run_1_survivor", DCO, 35, "max(last_seen_at)", "min(last_seen_at)", "aggregate_swap"),
    ("M45", "run_1_survivor", DDA, 33, "isodow(date_day) >= 6", "isodow(date_day) > 6", "comparison_boundary_shift"),
    ("M46", "run_1_survivor", DDA, 33, "isodow(date_day) >= 6", "isodow(date_day) >= 5", "comparison_boundary_shift"),
    ("F1", "run_2_zero_end", FCT, 45, "postings.salary_min_usd <> 0 and ", "", "boolean_term_drop"),
    ("F2", "run_2_zero_end", FCT, 45, " and postings.salary_max_usd <> 0", "", "boolean_term_drop"),
]
ZERO_END = {"F1", "F2"}

CHECK_TYPES = [
    ("existing_data_tests", "Data tests in the repo at b034a33"),
    ("existing_unit_test", "The unit test in the repo at b034a33"),
    ("new_data_tests", "Data tests added at d4f0d92"),
    ("new_unit_tests", "Unit tests added at d4f0d92 and 2917a4d"),
    ("profiler_recce", "Recce 1.75.0 profile diff of the four marts, unmutated build against mutant build"),
    ("ci_compare_script", "scripts/compare_with_jobscout.py, which CI runs after dbt build"),
]
RECCE_STATS = ["data_type", "row_count", "not_null_proportion", "distinct_proportion", "distinct_count",
               "is_unique", "min", "max", "avg", "median"]
NOT_RECORDED = "not recorded"


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True,
                          encoding="utf-8").stdout


def model_line(commit: str, file: str, line: int) -> str:
    return git("show", f"{commit}:{file}").splitlines()[line - 1]


def clean(message: str | None) -> str:
    """dbt's message for a test, as recorded. Unit test diffs use CRLF inside; keep LF only."""
    if message is None or not message.strip():
        return NOT_RECORDED
    return message.replace("\r", "").strip("\n")


def node_name(unique_id: str) -> str:
    return unique_id.split(".")[2] if unique_id.startswith(("model.", "seed.")) else unique_id


def test_catalog(manifest: dict) -> dict[str, dict]:
    """Every data test and unit test in one manifest, keyed by test name."""
    tests: dict[str, dict] = {}

    def add(name: str, entry: dict) -> None:
        if name in tests:
            raise ValueError(f"two tests named {name}")
        tests[name] = entry

    for node in manifest["nodes"].values():
        if node["resource_type"] != "test":
            continue
        meta = node.get("test_metadata") or {}
        reads = sorted(node_name(n) for n in node["depends_on"]["nodes"] if n.startswith(("model.", "seed.")))
        entry = {
            "unique_id": node["unique_id"],
            "kind": "generic" if meta else "singular",
            "test": (f"{meta['namespace']}.{meta['name']}" if meta.get("namespace") else meta["name"]) if meta
            else node["name"],
            "model": node_name(node["attached_node"]) if node.get("attached_node") else None,
            "column": node.get("column_name"),
            "arguments": {k: v for k, v in (meta.get("kwargs") or {}).items() if k != "model"},
            "reads": reads,
            "file": node["original_file_path"].replace("\\", "/"),
        }
        add(node["name"], entry)
    for unit in manifest.get("unit_tests", {}).values():
        add(unit["name"], {
            "unique_id": unit["unique_id"],
            "kind": "unit",
            "test": "unit_test",
            "model": unit["model"],
            "column": None,
            "arguments": {},
            "reads": [unit["model"]],
            "file": unit["original_file_path"].replace("\\", "/"),
            "description": unit.get("description") or "",
        })
    return tests


def test_rows(run_results: dict, by_uid: dict[str, str]) -> dict[str, dict]:
    rows = {}
    for r in run_results["results"]:
        if r["unique_id"].startswith(("test.", "unit_test.")):
            rows[by_uid[r["unique_id"]]] = {"status": r["status"], "failures": r["failures"],
                                            "output": clean(r["message"])}
    return rows


def group_verdict(rows: dict[str, dict], names: list[str]) -> dict:
    if not names:
        return {"verdict": "not present", "tests": 0, "failed": []}
    failed = [n for n in names if rows[n]["status"] in ("fail", "error")]
    skipped = [n for n in names if rows[n]["status"] == "skipped"]
    if failed:
        verdict = "caught"
    elif skipped:
        verdict = "incomplete"
    else:
        verdict = "missed"
    return {"verdict": verdict, "tests": len(names), "failed": failed}


def build_summary(harness: dict, run_results: dict, by_uid: dict[str, str]) -> dict:
    """The single `dbt build` CI runs: a failing test here skips everything downstream of it."""
    tests = Counter(r["status"] for r in run_results["results"] if r["unique_id"].startswith(("test.", "unit_test.")))
    nodes = Counter(r["status"] for r in run_results["results"] if r["unique_id"].startswith(("model.", "seed.")))
    return {
        "exit_code": harness["exit_code"],
        "result": harness["verdict"],
        "tests": dict(sorted(tests.items())),
        "models_and_seeds": dict(sorted(nodes.items())),
        "failed": [by_uid[r["unique_id"]] for r in run_results["results"]
                   if r["unique_id"] in by_uid and r["status"] in ("fail", "error")],
    }


def recce_result(run_dir: Path, commit: str) -> dict:
    if not run_dir.exists():
        return {"verdict": "not run"}
    summary = (run_dir / "recce_summary.md").read_text(encoding="utf-8").replace("\r", "")
    counts = re.search(r"\|Checks Run\|Data Mismatch Detected\|Incomplete Schema Comparisons\|\n\|[-|]+\|\n"
                       r"\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|", summary)
    if not counts:
        raise ValueError(f"no checks summary in {run_dir / 'recce_summary.md'}")
    checks_run, mismatched, incomplete = (int(g) for g in counts.groups())
    state = load(run_dir / "recce_state.json")
    differences = []
    for run in sorted(state["runs"], key=lambda r: r["params"]["model"]):
        model = run["params"]["model"]

        def by_column(side: dict) -> dict[str, dict]:
            keys = [c["key"] for c in side["columns"]]
            return {row[0]: dict(zip(keys, row)) for row in side["data"]}

        base, current = by_column(run["result"]["base"]), by_column(run["result"]["current"])
        for column in list(base) + [c for c in current if c not in base]:
            b, c = base.get(column), current.get(column)
            if b is None or c is None:
                differences.append({"model": model, "column": column, "stat": "column",
                                    "base": "present" if b else "absent", "current": "present" if c else "absent"})
                continue
            for stat in RECCE_STATS:
                if b.get(stat) != c.get(stat):
                    differences.append({"model": model, "column": column, "stat": stat,
                                        "base": b.get(stat), "current": c.get(stat)})
    return {
        "verdict": "caught" if mismatched else "missed",
        "commit": commit,
        "recce_version": state["metadata"]["recce_version"],
        "checks_run": checks_run,
        "mismatched_checks": mismatched,
        "incomplete_checks": incomplete,
        "flagged_models": sorted({d["model"] for d in differences}),
        "differences": differences,
    }


def compare_result(record: dict | None, commit: str) -> dict:
    if record is None:
        return {"verdict": "not run"}
    out = {"verdict": "caught" if record["exit_code"] else "missed", "commit": commit,
           "exit_code": record["exit_code"], "output": clean(record["stdout"])}
    if record.get("stderr"):
        out["stderr"] = clean(record["stderr"])
    return out


def output_change(record: dict, base: dict) -> dict:
    tables = {}
    for table in MARTS:
        b, m = base["snapshot"][table], record["snapshot"][table]
        b_types, m_types = dict(b["types"]), dict(m["types"])
        tables[table] = {
            "rows_unmutated": b["rows"],
            "rows_mutant": m["rows"],
            "content_changed": b["hash"] != m["hash"],
            "type_changes": [{"column": c, "unmutated": b_types.get(c), "mutant": m_types.get(c)}
                             for c in list(b_types) + [c for c in m_types if c not in b_types]
                             if b_types.get(c) != m_types.get(c)],
        }
    return {"changes_output": record["changes_output"],
            "changed_tables": [t for t in MARTS if tables[t]["content_changed"] or tables[t]["type_changes"]],
            "tables": tables}


def by_id(records: list[dict]) -> dict[str, dict]:
    return {r["id"]: r for r in records}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--recorded", type=Path, required=True, help="folder of recorded runs (see the docstring)")
    ap.add_argument("--out", type=Path, default=ROOT / "docs" / "mutation-results" / "results.json")
    args = ap.parse_args()
    rec = args.recorded.resolve()

    commits = {s: {"commit": git("rev-parse", c).strip(), "short": c,
                   "subject": git("log", "-1", "--format=%s", c).strip()} for s, c in STATES.items()}
    manifests = {"before": load(rec / "runs-before" / "BASE" / "manifest.json"),
                 "after": load(rec / "runs-after-bytype" / "BASE" / "manifest.json")}
    catalogs = {s: test_catalog(m) for s, m in manifests.items()}
    existing = set(catalogs["before"])
    if not existing <= set(catalogs["after"]):
        raise ValueError(f"tests dropped between states: {sorted(existing - set(catalogs['after']))}")

    def check_type(name: str, entry: dict) -> str:
        unit = entry["kind"] == "unit"
        if name in existing:
            return "existing_unit_test" if unit else "existing_data_tests"
        return "new_unit_tests" if unit else "new_data_tests"

    tests = {}
    for name, entry in catalogs["after"].items():
        tests[name] = {**entry, "check_type": check_type(name, entry),
                       "in_states": [s for s in STATES if name in catalogs[s]]}
    tests = dict(sorted(tests.items(), key=lambda kv: (kv[1]["check_type"], kv[0])))
    groups = {s: {ct: [n for n in catalogs[s] if tests[n]["check_type"] == ct] for ct, _ in CHECK_TYPES[:4]}
              for s in STATES}
    by_uid = {e["unique_id"]: n for n, e in tests.items()}

    harness = {"before": by_id(load(rec / "before.json")) | by_id(load(rec / "mid-before.json")),
               "after": by_id(load(rec / "after.json")) | by_id(load(rec / "mid-after.json"))}
    bytype = by_id(load(rec / "after-bytype.json"))
    compare = load(rec / "compare-before-full.json")
    base_snapshot = harness["before"]["BASE"]

    def state_results(mid: str, state: str, recce_dir: str) -> dict:
        build_dir = rec / (f"runs-mid-{state}" if mid in ZERO_END else f"runs-{state}") / mid
        build = build_summary(harness[state][mid], load(build_dir / "run_results.json"), by_uid)
        if state == "before":
            # Nothing failed at b034a33, so the one build ran every test: none was skipped.
            rows = test_rows(load(build_dir / "run_results.json"), by_uid)
            steps = None
        else:
            step_dir = rec / "runs-after-bytype" / mid
            for step in ("seed", "run"):
                bad = [r["unique_id"] for r in load(step_dir / f"run_results_{step}.json")["results"]
                       if r["status"] != "success"]
                if bad:
                    raise ValueError(f"{mid}: dbt {step} did not succeed for {bad}")
            rows = test_rows(load(step_dir / "run_results_test.json"), by_uid)
            steps = bytype[mid]["exit_codes"]
        if set(rows) != set(catalogs[state]):
            raise ValueError(f"{mid} {state}: recorded tests do not match the manifest")
        checks = {ct: group_verdict(rows, groups[state][ct]) for ct, _ in CHECK_TYPES[:4]}
        if state == "before":
            checks["profiler_recce"] = recce_result(rec / "runs-recce" / recce_dir, STATES["before"])
            checks["ci_compare_script"] = compare_result(compare.get(mid), STATES["before"])
        else:
            checks["profiler_recce"] = {"verdict": "not run"}
            checks["ci_compare_script"] = {"verdict": "not run"}
        out = {"commit": STATES[state], "dbt_build": build}
        if steps is not None:
            out["separate_steps"] = {"exit_codes": steps, "note": "tests below come from dbt test run on its own"}
        out["checks"] = checks
        out["tests"] = dict(sorted(rows.items()))
        return out

    mutants = []
    for mid, source, file, line, find, replace, operator in MUTANTS:
        recorded = harness["before"][mid]["mutation"]
        if (recorded["file"], recorded["line"], recorded["old"], recorded["new"]) != (file, line, find, replace):
            raise ValueError(f"{mid}: the recorded mutation differs from this script's list: {recorded}")
        before_line = model_line(STATES["before"], file, line)
        if model_line(STATES["after"], file, line) != before_line:
            raise ValueError(f"{mid}: {file}:{line} differs between the two commits")
        if before_line.count(find) != 1:
            raise ValueError(f"{mid}: '{find}' is not on {file}:{line} exactly once")
        mutants.append({
            "id": mid,
            "source": source,
            "model": Path(file).stem,
            "file": file,
            "line": line,
            "operator": operator,
            "change": {"find": find, "replace": replace, "line_before": before_line,
                       "line_after": before_line.replace(find, replace)},
            "output_change": output_change(harness["before"][mid], base_snapshot),
            "results": {s: state_results(mid, s, mid) for s in STATES},
        })

    # On the unmutated build there is no bug to catch: a check that stays silent is right.
    control_results = {s: state_results("BASE", s, "CONTROL") for s in STATES}
    for state in control_results.values():
        for check in state["checks"].values():
            check["verdict"] = {"caught": "false_alarm", "missed": "quiet"}.get(check["verdict"], check["verdict"])
    control = {
        "id": "CONTROL",
        "note": "the unmutated build on the same fixture; every test should pass and nothing should be flagged",
        "results": control_results,
    }

    fixture = rec / "fixture-jobs.db"
    con = sqlite3.connect(f"file:{fixture.as_posix()}?mode=ro", uri=True)
    try:
        listings, open_listings = con.execute("select count(*), sum(active = 1) from jobs").fetchone()
    finally:
        con.close()

    run_results = [load(p) for p in sorted(rec.glob("runs-*/*/run_results*.json"))]
    dbt_versions = sorted({r["metadata"]["dbt_version"] for r in run_results})
    run_times = sorted(r["metadata"]["generated_at"] for r in run_results)

    def count(state: str, test: callable) -> int:
        return sum(1 for m in mutants if test(m["results"][state]))

    survivors = [m for m in mutants if m["source"] == "run_1_survivor"]
    summary = {
        "mutants": len(mutants),
        "run_1_survivors": len(survivors),
        "zero_end_mutants": len(mutants) - len(survivors),
        "dbt_build_failed": {s: count(s, lambda r: r["dbt_build"]["exit_code"] != 0) for s in STATES},
        "caught_by_any_test": {s: count(s, lambda r: any(r["checks"][ct]["verdict"] == "caught"
                                                         for ct, _ in CHECK_TYPES[:4])) for s in STATES},
        "caught_by": {s: {ct: count(s, lambda r, ct=ct: r["checks"][ct]["verdict"] == "caught") for ct, _ in CHECK_TYPES}
                      for s in STATES},
    }

    doc = {
        "schema_version": SCHEMA_VERSION,
        "generated_by": "scripts/mutation_results.py",
        "about": "Mutation runs on jobscout-dbt, 2026-12-09: each mutant is one planted bug in one model line, "
                 "built on the CI fixture before and after the tests added on branch claude/test-gaps-2026-12-09. "
                 "See docs/mutation-testing.md and docs/mutation-results-schema.md.",
        "states": {s: {**commits[s],
                       "data_tests": sum(1 for e in catalogs[s].values() if e["kind"] != "unit"),
                       "unit_tests": sum(1 for e in catalogs[s].values() if e["kind"] == "unit")}
                   for s in STATES},
        "fixture": {
            "builder": "scripts/make_fixture_db.py",
            "sha256": hashlib.sha256(fixture.read_bytes()).hexdigest(),
            "listings": listings,
            "open_listings": open_listings,
            "postings_in_fct_postings": base_snapshot["snapshot"]["fct_postings"]["rows"],
        },
        "tools": {"dbt_core": dbt_versions, "dbt_duckdb": "1.11.1", "duckdb": "2.0.1",
                  "recce": load(next(rec.glob("runs-recce/CONTROL/recce_state.json")))["metadata"]["recce_version"]},
        "recorded_between": [run_times[0], run_times[-1]],
        "real_crawl": {
            "included": False,
            "reason": "No mutant was run against jobscout's real crawl database. Results from it are added only "
                      "from runs on a copy of that database.",
        },
        "check_types": [{"id": ct, "label": label} for ct, label in CHECK_TYPES],
        "summary": summary,
        "tests": tests,
        "control": control,
        "mutants": mutants,
    }
    text = json.dumps(doc, indent=1, ensure_ascii=True) + "\n"
    for marker in ("C:\\\\", "C:/", "/Users/", "AppData", str(Path.home().name)):
        if marker in text:
            raise ValueError(f"a local path ({marker}) leaked into the output")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {args.out.relative_to(ROOT) if args.out.is_relative_to(ROOT) else args.out}: "
          f"{len(mutants)} mutants, {len(tests)} tests, {len(text):,} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
