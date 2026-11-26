"""Copy jobscout's two business rules into this project's seeds.

jobscout keeps the rules this warehouse needs in two places:

  market.json  "roles" (job title regexes, first match wins) and "role_families"
  store.py     SOURCE_PRIORITY (which copy of a duplicated job to keep)

This script reads only those keys and writes them to seeds/role_patterns.csv and
seeds/source_priority.csv, so dbt can see the rules in its lineage graph and a clone
of this repo builds without jobscout's code. store.py is parsed, never imported.

Run from the project folder (jobscout is expected next to it, or set JOBSCOUT_DIR):

    python scripts/sync_seeds.py            # rewrite the seeds
    python scripts/sync_seeds.py --check    # exit 1 if a seed is out of date
"""

from __future__ import annotations

import argparse
import ast
import csv
import io
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JOBSCOUT = Path(os.environ.get("JOBSCOUT_DIR", ROOT.parent / "jobscout"))


def role_rows(market: dict) -> list[dict]:
    """One row per role group, in jobscout's match order, with its family.

    Mirrors jobscout.families(): with no role_families every role is "AI", and a role
    left out of every family is reported under "Other". A role listed in two families
    is refused, because dim_role gives each role exactly one family."""
    roles = market["roles"]
    families = market.get("role_families") or {"AI": list(roles)}
    family_order = {family: i for i, family in enumerate(families, 1)}
    rows = []
    for order, (name, pattern) in enumerate(roles.items(), 1):
        homes = [family for family, names in families.items() if name in names]
        if len(homes) > 1:
            raise SystemExit(f"Role {name!r} is in more than one family: {homes}")
        family = homes[0] if homes else "Other"
        rows.append({
            "match_order": order,
            "role_name": name,
            "role_family": family,
            "family_order": family_order.get(family, len(families) + 1),
            "title_pattern": pattern,
        })
    return rows


def source_rows(store_source: str) -> list[dict]:
    """SOURCE_PRIORITY from store.py's source text, read as a literal."""
    for node in ast.parse(store_source).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "SOURCE_PRIORITY" for t in node.targets):
            priority = ast.literal_eval(node.value)
            return [{"source_system": source, "priority": rank} for source, rank in priority.items()]
    raise SystemExit("SOURCE_PRIORITY not found in store.py")


def to_csv(rows: list[dict]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Copy jobscout's role patterns and source priority into seeds/.")
    ap.add_argument("--check", action="store_true", help="only report; exit 1 if a seed differs from jobscout")
    ap.add_argument("--jobscout", type=Path, default=JOBSCOUT, help="jobscout folder (default: ../jobscout)")
    args = ap.parse_args(argv)

    market = json.loads((args.jobscout / "market.json").read_text(encoding="utf-8"))
    wanted = {
        "role_patterns.csv": to_csv(role_rows(market)),
        "source_priority.csv": to_csv(source_rows((args.jobscout / "store.py").read_text(encoding="utf-8"))),
    }

    stale = []
    for name, text in wanted.items():
        path = ROOT / "seeds" / name
        if path.exists() and path.read_text(encoding="utf-8") == text:
            continue
        stale.append(name)
        if not args.check:
            path.write_text(text, encoding="utf-8", newline="\n")

    if not stale:
        print("Seeds match jobscout.")
        return 0
    if args.check:
        print("Out of date: " + ", ".join(stale) + ". Run: python scripts/sync_seeds.py, then dbt build.")
        return 1
    print("Rewrote: " + ", ".join(stale) + ". Run dbt build to load them.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
