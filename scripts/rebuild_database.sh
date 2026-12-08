#!/usr/bin/env bash
# Rebuild and verify the whole database with one command (M1-12).
# Usage, from the repository root:  ./scripts/rebuild_database.sh
# Runs every step in order and stops at the first error, naming the step that failed. Safe to
# run again on an existing database: each step rebuilds its layer from the raw files, and the
# index, views, and login are created only where they do not exist or are updated in place.
# Prerequisites and the .env setup are described in README.md.
set -Eeuo pipefail
cd "$(dirname "$0")/.."

TOTAL_STEPS=11
step_number=0
step_name="starting"
step_start=$(date +%s)
run_start=$(date +%s)

# trap ... ERR runs whenever a command fails. With set -e the script then stops, so this
# message is the last line, and it names the step to look at. -E in set passes the trap on
# to functions.
trap 'echo >&2; echo "Rebuild stopped at step $step_number of $TOTAL_STEPS: $step_name" >&2' ERR

begin_step() {
  step_number=$((step_number + 1))
  step_name="$1"
  step_start=$(date +%s)
  echo
  echo "=== Step $step_number of $TOTAL_STEPS: $step_name"
}

end_step() {
  echo "--- Step $step_number finished in $(( $(date +%s) - step_start )) s"
}

stop() {
  echo "Stopping at step $step_number of $TOTAL_STEPS: $1" >&2
  exit 1
}

# The step scripts are run with bash, so they work even if a clone lost their executable bit.

begin_step "check the prerequisites"
command -v docker > /dev/null || stop "Docker is not installed."
docker compose version > /dev/null 2>&1 || stop "Docker Compose v2 (docker compose) is not available."
docker info > /dev/null 2>&1 || stop "Docker is not running. Start Docker Desktop and try again."
command -v uv > /dev/null || stop "uv is not installed."
[ -f .env ] || stop ".env not found. Copy .env.example to .env and set the passwords."
set -a; source .env; set +a
[ -n "${MSSQL_SA_PASSWORD:-}" ] || stop "MSSQL_SA_PASSWORD is not set in .env."
[ -n "${AGENT_DB_PASSWORD:-}" ] || stop "AGENT_DB_PASSWORD is not set in .env."
[ -n "${AGENT_WRITER_PASSWORD:-}" ] || stop "AGENT_WRITER_PASSWORD is not set in .env."
end_step

begin_step "download the raw data (files already present are skipped)"
uv run scripts/download_data.py
for f in cup98LRN.txt cup98VAL.txt valtargt.txt; do
  [ -f "data/raw/$f" ] || stop "data/raw/$f is missing after the download."
done
end_step

begin_step "start the container and wait until it is healthy"
# --wait returns only once the health check in compose.yaml passes, so SQL Server is
# accepting connections before the next step runs.
docker compose up -d --wait
end_step

begin_step "load staging"
bash scripts/load_staging.sh
end_step

begin_step "create the core tables"
bash scripts/create_core.sh
end_step

begin_step "load the core tables"
bash scripts/load_core.sh
end_step

begin_step "create the index"
# Step 5 drops the core tables and their index, so the index is created again after the
# load (docs/indexes.md). measure_index.sh is not used: it also rewrites docs/plans/.
SQLCMD='/opt/mssql-tools18/bin/sqlcmd -C -S localhost -U sa -P "$MSSQL_SA_PASSWORD" -b -I -W'
docker compose exec -T sqlserver mkdir -p /tmp/indexes
docker compose cp sql/indexes/create_indexes.sql sqlserver:/tmp/indexes/create_indexes.sql > /dev/null
docker compose exec -T sqlserver bash -c "$SQLCMD -i /tmp/indexes/create_indexes.sql"
end_step

begin_step "create and check the mart views"
bash scripts/create_mart.sh
end_step

begin_step "create and test the agent login"
bash scripts/create_agent_login.sh
end_step

begin_step "create and test the donor entry objects and the agent_writer login"
bash scripts/create_donor_entry.sh
end_step

begin_step "run the assertions"
bash scripts/run_assertions.sh
end_step

echo
echo "Rebuild complete: all $TOTAL_STEPS steps passed in $(( $(date +%s) - run_start )) s."
