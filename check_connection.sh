#!/usr/bin/env bash
# Runs SELECT @@VERSION inside the running container. Usage: ./check_connection.sh
set -euo pipefail
set -a; source .env; set +a
docker compose exec sqlserver /opt/mssql-tools18/bin/sqlcmd \
  -C -S localhost -U sa -P "$MSSQL_SA_PASSWORD" -Q "SELECT @@VERSION"
