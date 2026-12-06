#!/usr/bin/env bash
# Measure the gift history query without and with the candidate index (M1-08).
# Usage, from the repository root, with the core tables loaded:  ./scripts/measure_index.sh
# Saves the full output of each measurement to docs/plans/ and prints the
# logical reads and times. Leaves the index in place at the end.
set -euo pipefail
cd "$(dirname "$0")/.."

SQLCMD='/opt/mssql-tools18/bin/sqlcmd -C -S localhost -U sa -P "$MSSQL_SA_PASSWORD" -b -I -W'
run() {
  docker compose exec -T sqlserver bash -c "$SQLCMD -i /tmp/indexes/$1"
}

mkdir -p docs/plans
docker compose exec -T sqlserver mkdir -p /tmp/indexes
for f in sql/indexes/*.sql; do
  docker compose cp "$f" "sqlserver:/tmp/indexes/$(basename "$f")" > /dev/null
done

echo "== before: dropping the candidate index"
run drop_indexes.sql
run measure_gift_history.sql > docs/plans/gift_history_before.txt
echo "== after: creating the candidate index"
run create_indexes.sql
run measure_gift_history.sql > docs/plans/gift_history_after.txt

for f in docs/plans/gift_history_before.txt docs/plans/gift_history_after.txt; do
  echo
  echo "== $f"
  grep -E "logical reads|elapsed time" "$f" || true
done
