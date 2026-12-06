#!/usr/bin/env bash
# Load the core tables from staging (M1-07).
# Usage, from the repository root, with the container running:  ./scripts/load_core.sh
# Creates or updates the load procedures, runs core.load_all (which empties and
# reloads every core table), then checks every row and column count against the
# counts computed from the raw files. Stops at the first error.
set -euo pipefail
cd "$(dirname "$0")/.."

# Single quotes keep $MSSQL_SA_PASSWORD unexpanded here; it is expanded inside
# the container, which received it from compose.yaml.
SQLCMD='/opt/mssql-tools18/bin/sqlcmd -C -S localhost -U sa -P "$MSSQL_SA_PASSWORD" -b -I -W'

docker compose exec -T sqlserver mkdir -p /tmp/load
for f in sql/load/*.sql; do
  docker compose cp "$f" "sqlserver:/tmp/load/$(basename "$f")"
done
for f in sql/load/*.sql; do
  echo "running $(basename "$f")"
  start=$(date +%s)
  docker compose exec -T sqlserver bash -c "$SQLCMD -i /tmp/load/$(basename "$f")"
  echo "finished $(basename "$f") in $(( $(date +%s) - start )) s"
done
