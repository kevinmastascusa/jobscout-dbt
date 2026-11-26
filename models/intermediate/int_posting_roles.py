"""Give every open posting its role group, the way jobscout's market report does.

This is a Python model rather than SQL because the title patterns are Python regexes,
and two of them use lookarounds: (?<!ai/) in "BI / Data Warehouse" and a (?!...) guard
in "Cloud / Infrastructure". DuckDB's regex engine (RE2) has no lookarounds, so running
the patterns with Python's re module is what keeps every role identical to the report.

Patterns are tried in match_order and the first match wins, as in jobscout.classify().
A title that matches no pattern gets a null role_name; fct_postings maps that to the
"Unclassified" member of dim_role.
"""

import re

import pandas as pd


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
