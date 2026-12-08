#!/usr/bin/env bash
# Create the objects for adding donors through the agent, and test them (M2, D7).
# Usage, from the repository root, with the core tables loaded:  ./scripts/create_donor_entry.sh
# Loads the ZIP reference, creates the key sequence, the procedures, and the agent_writer
# login, checks the login's permissions, and tests it. Reads AGENT_WRITER_PASSWORD from .env.
# Runs sql/donor_entry/01 to 05 as sa and 06 as agent_writer. Safe to run more than once.
# Stops at the first error.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -f .env ]; then
  echo "Stopping: .env not found in the repository root." >&2
  exit 1
fi
set -a; source .env; set +a

# The same rules as AGENT_DB_PASSWORD (scripts/create_agent_login.sh): the password is placed
# inside a quoted SQL string and a shell command.
allowed='^[A-Za-z0-9!@#%^*_+=.-]+$'
if [ -z "${AGENT_WRITER_PASSWORD:-}" ]; then
  echo "Stopping: set AGENT_WRITER_PASSWORD in .env (see .env.example)." >&2
  exit 1
fi
if [ "${#AGENT_WRITER_PASSWORD}" -lt 16 ]; then
  echo "Stopping: AGENT_WRITER_PASSWORD must be at least 16 characters long." >&2
  exit 1
fi
if [[ ! "$AGENT_WRITER_PASSWORD" =~ $allowed ]]; then
  echo "Stopping: AGENT_WRITER_PASSWORD may contain only letters, digits, and ! @ # % ^ * _ + = . -" >&2
  exit 1
fi

REFERENCE=data/reference/zip_state.csv
if [ ! -f "$REFERENCE" ]; then
  echo "Stopping: $REFERENCE not found (see scripts/generate_zip_reference.py)." >&2
  exit 1
fi
# Rows in the reference, not counting the header line.
expected_zip_rows=$(( $(wc -l < "$REFERENCE") - 1 ))

SA_SQLCMD='/opt/mssql-tools18/bin/sqlcmd -C -S localhost -U sa -P "$MSSQL_SA_PASSWORD" -b -I -W'
WRITER_SQLCMD='/opt/mssql-tools18/bin/sqlcmd -C -S localhost -U agent_writer -P "$AGENT_WRITER_PASSWORD" -d donor_intelligence -b -I -W'

docker compose exec -T sqlserver mkdir -p /tmp/donor_entry
docker compose cp "$REFERENCE" sqlserver:/tmp/donor_entry/zip_state.csv > /dev/null
for f in sql/donor_entry/*.sql; do
  docker compose cp "$f" "sqlserver:/tmp/donor_entry/$(basename "$f")" > /dev/null
done

run_as_sa() {
  echo "running $1 as sa"
  docker compose exec -T sqlserver bash -c "$SA_SQLCMD $2 -i /tmp/donor_entry/$1"
  echo
}

run_as_sa 01_zip_state.sql "-v EXPECTED_ZIP_ROWS=$expected_zip_rows"
run_as_sa 02_sequence.sql ""
run_as_sa 03_procedures.sql ""
echo "running 04_create_agent_writer.sql as sa"
docker compose exec -T -e AGENT_WRITER_PASSWORD="$AGENT_WRITER_PASSWORD" sqlserver bash -c \
  "$SA_SQLCMD -v AGENT_WRITER_PASSWORD=\"\$AGENT_WRITER_PASSWORD\" -i /tmp/donor_entry/04_create_agent_writer.sql"
echo
run_as_sa 05_check_permissions.sql ""

echo "running 06_test_agent_writer.sql as agent_writer"
docker compose exec -T -e AGENT_WRITER_PASSWORD="$AGENT_WRITER_PASSWORD" sqlserver bash -c \
  "$WRITER_SQLCMD -i /tmp/donor_entry/06_test_agent_writer.sql"

echo
echo "The donor entry objects are in place and all agent_writer tests passed."
