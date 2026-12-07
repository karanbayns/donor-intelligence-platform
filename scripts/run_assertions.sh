#!/usr/bin/env bash
# Run the SQL assertions (M1-10).
# Usage, from the repository root, with the core tables loaded:  ./scripts/run_assertions.sh
# Runs every file in sql/assertions/ in order, and keeps going after a file fails, so that
# every failure is reported. Exits with 1 if any file failed (an assertion failed or the
# file could not run), and with 0 if all passed.
set -euo pipefail
cd "$(dirname "$0")/.."

# Single quotes keep $MSSQL_SA_PASSWORD unexpanded here; it is expanded inside
# the container, which received it from compose.yaml.
SQLCMD='/opt/mssql-tools18/bin/sqlcmd -C -S localhost -U sa -P "$MSSQL_SA_PASSWORD" -b -I -W'

docker compose exec -T sqlserver mkdir -p /tmp/assertions
for f in sql/assertions/*.sql; do
  docker compose cp "$f" "sqlserver:/tmp/assertions/$(basename "$f")" > /dev/null
done

# A plain string rather than an array: the bash 3.2 that ships with macOS treats an
# empty array as unbound under set -u.
failed=""
for f in sql/assertions/*.sql; do
  name=$(basename "$f")
  echo "running $name"
  start=$(date +%s)
  # Testing the command in an if keeps set -e from stopping the script on a failure.
  if docker compose exec -T sqlserver bash -c "$SQLCMD -i /tmp/assertions/$name"; then
    echo "finished $name in $(( $(date +%s) - start )) s"
  else
    echo "FAILED $name after $(( $(date +%s) - start )) s"
    failed="$failed $name"
  fi
  echo
done

if [ -n "$failed" ]; then
  echo "Files with failures:$failed"
  exit 1
fi
echo "All assertion files passed."
