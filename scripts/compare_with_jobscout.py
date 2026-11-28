"""Compare fct_postings with jobscout's own code, posting by posting.

Runs jobscout's store.search() with no filters (every open posting, duplicates collapsed)
and jobscout.classify() on the same database, read-only, then checks that the warehouse
kept the same listing for every posting and gave it the same role group.

    python scripts/compare_with_jobscout.py

Needs a jobscout checkout next to this project (or JOBSCOUT_DIR), and a warehouse built
from the same database state: a crawl between `dbt build` and this script shows up as
differences. JOBSCOUT_DB and JOBSCOUT_WAREHOUSE pick other files, as profiles.yml does;
CI uses them to compare on the fixture.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
JOBSCOUT = Path(os.environ.get("JOBSCOUT_DIR", ROOT.parent / "jobscout"))
DB = Path(os.environ.get("JOBSCOUT_DB", JOBSCOUT / "data" / "jobs.db"))
WAREHOUSE = Path(os.environ.get("JOBSCOUT_WAREHOUSE", ROOT / "jobscout_warehouse.duckdb"))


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


def warehouse_postings() -> dict[str, str | None]:
    """Kept listing id -> role group, from the warehouse (Unclassified read as no role)."""
    con = duckdb.connect(str(WAREHOUSE), read_only=True)
    rows = con.execute(
        "select f.listing_id, r.role_name from fct_postings f join dim_role r using (role_key)"
    ).fetchall()
    con.close()
    return {listing: (None if role == "Unclassified" else role) for listing, role in rows}


def main() -> int:
    theirs, ours = jobscout_postings(), warehouse_postings()
    only_jobscout = sorted(theirs.keys() - ours.keys())
    only_warehouse = sorted(ours.keys() - theirs.keys())
    role_diffs = sorted(k for k in theirs.keys() & ours.keys() if theirs[k] != ours[k])

    print(f"jobscout store.search(): {len(theirs)} postings")
    print(f"warehouse fct_postings:  {len(ours)} postings")
    print(f"kept listing differs:    {len(only_jobscout)} only in jobscout, {len(only_warehouse)} only in the warehouse")
    print(f"role group differs:      {len(role_diffs)}")
    for k in role_diffs[:10]:
        print(f"  {k}: jobscout {theirs[k]!r}, warehouse {ours[k]!r}")

    same = not (only_jobscout or only_warehouse or role_diffs)
    print("Same postings, same roles." if same else "Differences found.")
    return 0 if same else 1


if __name__ == "__main__":
    raise SystemExit(main())
