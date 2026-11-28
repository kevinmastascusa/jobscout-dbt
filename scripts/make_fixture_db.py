"""Build a small jobscout database of invented listings, for CI.

CI has no crawl to read: jobscout's real database holds about 300 MB of live postings and is
never committed. This script builds a stand-in with jobscout's own code, so the fixture has
the same schema, fingerprints, rowid order and open/closed flags a real crawl produces:

  sources.make_job()     normalizes each listing (remote read from the location, salary read
                         from the description when the board gives none)
  store.connect()        creates jobs and jobs_fts
  store.upsert()         stores a crawl
  store.close_missing()  closes a board's listings that a later crawl no longer finds

Two crawls a week apart cover each rule the models depend on: one job on a company board and
on HN or Remotive, one title posted for two cities on one board, a listing taken down between
crawls, a board that fails to load on the second crawl (so it closes nothing), titles that only
the regex lookarounds keep out of a role group, and salaries listed, parsed from text or
missing. Every company, title and listing is invented.

    python scripts/make_fixture_db.py                  # writes fixture/jobs.db
    python scripts/make_fixture_db.py --out other.db

Needs a jobscout checkout next to this project (or JOBSCOUT_DIR). It writes only to --out,
never to jobscout's own database, and replaces --out only when this script made it.
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JOBSCOUT = Path(os.environ.get("JOBSCOUT_DIR", ROOT.parent / "jobscout"))
DEFAULT_OUT = ROOT / "fixture" / "jobs.db"

# Stamped into every database this script writes (SQLite's PRAGMA application_id), so it can
# tell its own fixture from any other file before replacing it. The bytes spell "JSFX".
FIXTURE_ID = 0x4A534658
DAY = timedelta(days=1)


def import_jobscout():
    sys.dont_write_bytecode = True  # leave no .pyc files behind in jobscout's folder
    sys.path.insert(0, str(JOBSCOUT))
    import sources  # noqa: E402
    import store  # noqa: E402
    return sources, store


def crawls(sources, now: datetime) -> list[tuple[datetime, list[tuple[str, list[dict]]], list[dict]]]:
    """Two crawls: (seen_at, [(board id prefix, that board's listings)], HN and Remotive listings)."""
    first, second = now - 7 * DAY, now

    def iso(t: datetime) -> str:
        return t.isoformat(timespec="seconds")

    def job(job_id, company, title, *, location="", salary=None, text="", posted):
        lo, hi = salary or (None, None)
        return sources.make_job(
            id=job_id, source=job_id.split(":")[0], company=company, title=title, location=location,
            description=text or f"{title} at {company}. An invented listing for jobscout-dbt's CI.",
            url="https://example.com/" + job_id.replace(":", "/"), posted=posted,
            salary_min=lo, salary_max=hi, salary_source="listed" if lo else None,
        )

    acme = [
        # one title for two cities on one board: the copy stored first (lower rowid) is kept
        job("greenhouse:acme:101", "Acme Inc.", "Senior Data Engineer", location="Remote, US",
            salary=(150_000, 190_000), posted=iso(first - 3 * DAY)),
        job("greenhouse:acme:102", "Acme Inc.", "Senior Data Engineer", location="New York, NY",
            salary=(150_000, 190_000), posted=iso(first - 3 * DAY)),
        job("greenhouse:acme:103", "Acme Inc.", "Analytics Engineer", location="Philadelphia, PA",
            text="Analytics Engineer at Acme. Pay: $110,000 - $135,000 a year.", posted=iso(first - 5 * DAY)),
        job("greenhouse:acme:104", "Acme Inc.", "Business Intelligence Developer", location="Remote",
            posted=iso(first - 8 * DAY)),
        # taken down before the second crawl, so close_missing() closes it
        job("greenhouse:acme:105", "Acme Inc.", "Account Executive", location="Chicago, IL",
            posted=iso(first - 20 * DAY)),
    ]
    acme_later = acme[:4] + [
        # first stored a week after its HN copy, and still kept: source priority beats rowid
        job("greenhouse:acme:106", "Acme Inc.", "Staff Analytics Engineer", location="Remote",
            posted=iso(second - 2 * DAY)),
    ]
    globex = [
        # (?<!ai/) keeps this out of BI / Data Warehouse; it lands in AI / LLM Engineer
        job("lever:globex:a1", "Globex", "AI/BI Engineer", location="Austin, TX", posted=iso(first - 4 * DAY)),
        # the (?!...) guard keeps data center work out of Cloud / Infrastructure: Unclassified
        job("lever:globex:a2", "Globex", "Data Center Infrastructure Technician", location="Ashburn, VA",
            posted=iso(first - 6 * DAY)),
        job("lever:globex:a3", "Globex", "Cloud Infrastructure Engineer", location="Remote",
            posted=iso(first - 2 * DAY)),
        job("lever:globex:a4", "Globex", "ETL Developer", location="Denver, CO",
            salary=(95_000, 120_000), posted=iso(first - 9 * DAY)),
    ]
    initech = [
        job("ashby:initech:f1", "Initech", "Forward Deployed Engineer", location="San Francisco, CA",
            salary=(140_000, 175_000), posted=iso(first - 1 * DAY)),
        job("ashby:initech:f2", "Initech", "Data Scientist", location="Remote, US", posted=iso(first - 12 * DAY)),
        job("ashby:initech:f3", "Initech", "Machine Learning Engineer", location="Boston, MA",
            posted=iso(first - 15 * DAY)),
    ]
    umbrella = [
        job("workable:umbrella:QA1", "Umbrella Health", "Data Quality Analyst", location="Raleigh, NC",
            posted=iso(first - 7 * DAY)),
        job("workable:umbrella:CA2", "Umbrella Health", "Clinical Data Analyst", location="Home-based, US",
            posted=iso(first - 3 * DAY)),
    ]
    hn = [
        # the same jobs as Acme's board listings: the board copies win
        job("hn:9001", "Acme", "Senior Data Engineer", location="Remote", posted=iso(first - 1 * DAY)),
        job("hn:9003", "Acme", "Staff Analytics Engineer", location="Remote", posted=iso(first - 1 * DAY)),
        job("hn:9002", "Hooli", "Data Platform Engineer", location="Remote (US)",
            text="Hooli is hiring a Data Platform Engineer, $160k-$200k.", posted=iso(first - 1 * DAY)),
    ]
    # Remotive dates carry no UTC offset; profiles.yml reads them as UTC
    remotive_posted = (first - 2 * DAY).replace(tzinfo=None).isoformat(timespec="seconds")
    remotive = [
        job("remotive:7001", "Globex", "ETL Developer", location="USA", posted=remotive_posted),
        job("remotive:7002", "Vandelay Industries", "Data Analyst", location="Anywhere", posted=remotive_posted),
    ]

    return [
        (first, [("greenhouse:acme:", acme), ("lever:globex:", globex),
                 ("ashby:initech:", initech), ("workable:umbrella:", umbrella)], hn + remotive),
        # Initech's board fails to load: no listings and no close_missing(), as in jobscout.crawl()
        (second, [("greenhouse:acme:", acme_later), ("lever:globex:", globex),
                  ("workable:umbrella:", umbrella)], hn + remotive),
    ]


# Each case the fixture must keep covering, as a query that counts its examples. Editing the
# listings above so that one of these drops to zero fails the build instead of quietly
# shrinking what CI tests.
COVERAGE = {
    "closed listing": "SELECT COUNT(*) FROM jobs WHERE active = 0",
    "job on two sources": """SELECT COUNT(*) FROM (SELECT fingerprint FROM jobs WHERE active = 1
                             GROUP BY fingerprint HAVING COUNT(DISTINCT source) > 1)""",
    "job twice on one board": """SELECT COUNT(*) FROM (SELECT fingerprint FROM jobs WHERE active = 1
                                 GROUP BY fingerprint, source HAVING COUNT(*) > 1)""",
    "board that failed to load": """SELECT COUNT(*) FROM jobs WHERE active = 1
                                    AND last_seen < (SELECT MAX(last_seen) FROM jobs)""",
    "salary parsed from text": "SELECT COUNT(*) FROM jobs WHERE salary_source = 'parsed from text'",
    "listed salary": "SELECT COUNT(*) FROM jobs WHERE salary_source = 'listed'",
    "open listing with no salary": "SELECT COUNT(*) FROM jobs WHERE active = 1 AND salary_min IS NULL",
    # the two role patterns RE2 cannot run: (?<!ai/) in BI / Data Warehouse, (?!...) in Cloud / Infrastructure
    "title that only the (?<!ai/) guard keeps out of BI": "SELECT COUNT(*) FROM jobs WHERE active = 1 AND title LIKE 'AI/BI %'",
    "title that only the (?!...) guard keeps out of Cloud": """SELECT COUNT(*) FROM jobs WHERE active = 1
                                                              AND title LIKE '%Data Center%Infrastructure%'""",
    "remote from location text": "SELECT COUNT(*) FROM jobs WHERE remote = 1 AND location NOT LIKE '%remote%'",
}


def application_id(path: Path) -> int:
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        return conn.execute("PRAGMA application_id").fetchone()[0]
    finally:
        conn.close()


def build(out: Path, now: datetime) -> dict[str, int]:
    sources, store = import_jobscout()
    if out.exists():
        if application_id(out) != FIXTURE_ID:
            raise SystemExit(f"{out} exists and was not made by this script; leaving it alone.")
        out.unlink()

    conn = store.connect(out)
    conn.execute(f"PRAGMA application_id = {FIXTURE_ID}")
    for seen_at, boards, others in crawls(sources, now):
        seen = seen_at.isoformat(timespec="seconds")
        for prefix, jobs in boards:  # as jobscout.crawl(): store a board, then close what it dropped
            store.upsert(conn, jobs, seen)
            store.close_missing(conn, prefix, seen)
        store.upsert(conn, others, seen)  # HN and Remotive close nothing
    conn.commit()

    counts = {name: conn.execute(sql).fetchone()[0] for name, sql in COVERAGE.items()}
    counts["listings"] = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
    counts["open listings"] = conn.execute("SELECT COUNT(*) FROM jobs WHERE active = 1").fetchone()[0]
    conn.close()
    return counts


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build a small jobscout database of invented listings.")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="where to write it (default: fixture/jobs.db)")
    args = ap.parse_args(argv)

    counts = build(args.out, datetime.now(timezone.utc).replace(microsecond=0))
    print(f"Wrote {args.out}: {counts['listings']} listings, {counts['open listings']} open.")
    missing = [name for name in COVERAGE if counts[name] == 0]
    for name in COVERAGE:
        print(f"  {name}: {counts[name]}")
    if missing:
        print("The fixture no longer covers: " + ", ".join(missing))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
