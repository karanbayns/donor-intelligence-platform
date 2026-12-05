#!/usr/bin/env bash
# Create the core and mart schemas and the core tables (M1-06).
# Usage, from the repository root, with the container running:  ./scripts/create_core.sh
# Copies the generated SQL in sql/core/ into the container and runs it in order.
# Each run drops and recreates the core tables, so any data in them is removed.
set -euo pipefail
cd "$(dirname "$0")/.."

# Single quotes keep $MSSQL_SA_PASSWORD unexpanded here; it is expanded inside
# the container, which received it from compose.yaml.
SQLCMD='/opt/mssql-tools18/bin/sqlcmd -C -S localhost -U sa -P "$MSSQL_SA_PASSWORD" -b -I'

docker compose exec -T sqlserver mkdir -p /tmp/core
for f in sql/core/*.sql; do
  docker compose cp "$f" "sqlserver:/tmp/core/$(basename "$f")"
done
for f in sql/core/*.sql; do
  echo "running $(basename "$f")"
  docker compose exec -T sqlserver bash -c "$SQLCMD -i /tmp/core/$(basename "$f")"
done
