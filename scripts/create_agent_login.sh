#!/usr/bin/env bash
# Create the read-only agent login and test its permissions (M1-11).
# Usage, from the repository root, with the database loaded:  ./scripts/create_agent_login.sh
# Reads AGENT_DB_PASSWORD from .env, runs sql/security/01 and 02 as sa, then runs 03 as
# agent_reader. Safe to run more than once. Stops at the first error.
set -euo pipefail
cd "$(dirname "$0")/.."

# Read AGENT_DB_PASSWORD from .env. set -a exports every variable that .env defines.
if [ ! -f .env ]; then
  echo "Stopping: .env not found in the repository root." >&2
  exit 1
fi
set -a; source .env; set +a

# The password is placed inside a quoted SQL string and a shell command, so only characters
# that are safe in both are allowed. The pattern is kept in a variable so that bash reads
# the special characters literally.
allowed='^[A-Za-z0-9!@#%^*_+=.-]+$'
if [ -z "${AGENT_DB_PASSWORD:-}" ]; then
  echo "Stopping: set AGENT_DB_PASSWORD in .env (see .env.example)." >&2
  exit 1
fi
if [ "${#AGENT_DB_PASSWORD}" -lt 16 ]; then
  echo "Stopping: AGENT_DB_PASSWORD must be at least 16 characters long." >&2
  exit 1
fi
if [[ ! "$AGENT_DB_PASSWORD" =~ $allowed ]]; then
  echo "Stopping: AGENT_DB_PASSWORD may contain only letters, digits, and ! @ # % ^ * _ + = . -" >&2
  exit 1
fi

# Single quotes keep the $ variables unexpanded here. MSSQL_SA_PASSWORD is expanded inside
# the container, which received it from compose.yaml. AGENT_DB_PASSWORD is passed to each
# command that needs it with docker compose exec -e, so it never goes into compose.yaml.
SA_SQLCMD='/opt/mssql-tools18/bin/sqlcmd -C -S localhost -U sa -P "$MSSQL_SA_PASSWORD" -b -I -W'
AGENT_SQLCMD='/opt/mssql-tools18/bin/sqlcmd -C -S localhost -U agent_reader -P "$AGENT_DB_PASSWORD" -d donor_intelligence -b -I -W'

docker compose exec -T sqlserver mkdir -p /tmp/security
for f in sql/security/*.sql; do
  docker compose cp "$f" "sqlserver:/tmp/security/$(basename "$f")" > /dev/null
done

echo "running 01_create_agent_reader.sql as sa"
docker compose exec -T -e AGENT_DB_PASSWORD="$AGENT_DB_PASSWORD" sqlserver bash -c \
  "$SA_SQLCMD -v AGENT_DB_PASSWORD=\"\$AGENT_DB_PASSWORD\" -i /tmp/security/01_create_agent_reader.sql"

echo
echo "running 02_check_permissions.sql as sa"
docker compose exec -T sqlserver bash -c "$SA_SQLCMD -i /tmp/security/02_check_permissions.sql"

echo
echo "running 03_test_agent_reader.sql as agent_reader"
docker compose exec -T -e AGENT_DB_PASSWORD="$AGENT_DB_PASSWORD" sqlserver bash -c \
  "$AGENT_SQLCMD -i /tmp/security/03_test_agent_reader.sql"

echo
echo "The agent login is in place and all permission tests passed."
