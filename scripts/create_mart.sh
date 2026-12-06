#!/usr/bin/env bash
# Create the mart views and check them (M1-09).
# Usage, from the repository root, with the core tables loaded:  ./scripts/create_mart.sh
# The views use CREATE OR ALTER, so running this again is safe. Stops at the first error.
set -euo pipefail
cd "$(dirname "$0")/.."

SQLCMD='/opt/mssql-tools18/bin/sqlcmd -C -S localhost -U sa -P "$MSSQL_SA_PASSWORD" -b -I -W'

docker compose exec -T sqlserver mkdir -p /tmp/mart
for f in sql/mart/*.sql; do
  docker compose cp "$f" "sqlserver:/tmp/mart/$(basename "$f")" > /dev/null
done
for f in sql/mart/*.sql; do
  echo "running $(basename "$f")"
  start=$(date +%s)
  docker compose exec -T sqlserver bash -c "$SQLCMD -i /tmp/mart/$(basename "$f")"
  echo "finished $(basename "$f") in $(( $(date +%s) - start )) s"
done
