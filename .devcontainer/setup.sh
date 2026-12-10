#!/usr/bin/env bash
# Runs once, when the dev container is created. It follows the dbt build workflow,
# so the container opens on a warehouse built from the fixture of invented listings.
# JOBSCOUT_DIR, JOBSCOUT_DB and JOBSCOUT_WAREHOUSE are set in devcontainer.json.
set -euo pipefail

# jobscout's code is a separate repo. The fixture builder and the checks import it
# from JOBSCOUT_DIR, a git-ignored folder inside this one.
if [ -d "$JOBSCOUT_DIR/.git" ]; then
  git -C "$JOBSCOUT_DIR" pull --ff-only
else
  git clone --depth 1 https://github.com/kevinmastascusa/jobscout.git "$JOBSCOUT_DIR"
fi

# The same virtual environment the README sets up by hand. devcontainer.json puts
# it on the PATH of every terminal, and the next line does the same for this script.
if [ ! -d .venv ]; then
  python3 -m venv .venv
fi
export PATH="$PWD/.venv/bin:$PATH"
pip install -r requirements.txt

dbt deps
python scripts/sync_seeds.py --check
python scripts/make_fixture_db.py --out "$JOBSCOUT_DB"
dbt build
python scripts/compare_with_jobscout.py
