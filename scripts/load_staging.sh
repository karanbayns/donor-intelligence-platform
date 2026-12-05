#!/usr/bin/env bash
# Load the raw files into the stg schema (M1-05).
# Usage, from the repository root, with the container running:  ./scripts/load_staging.sh
# Copies the three raw files and the generated SQL into the container, then
# runs the SQL files in order. Stops at the first error.
set -euo pipefail
cd "$(dirname "$0")/.."

# Single quotes keep $MSSQL_SA_PASSWORD unexpanded here; it is expanded inside
# the container, which received it from compose.yaml.
SQLCMD='/opt/mssql-tools18/bin/sqlcmd -C -S localhost -U sa -P "$MSSQL_SA_PASSWORD" -b -I'

docker compose exec -T sqlserver mkdir -p /tmp/import
for f in cup98LRN.txt cup98VAL.txt valtargt.txt; do
  echo "copying data/raw/$f"
  docker compose cp "data/raw/$f" "sqlserver:/tmp/import/$f"
done
for f in sql/stg/*.sql; do
  docker compose cp "$f" "sqlserver:/tmp/import/$(basename "$f")"
done
for f in sql/stg/*.sql; do
  echo "running $(basename "$f")"
  docker compose exec -T sqlserver bash -c "$SQLCMD -i /tmp/import/$(basename "$f")"
done
