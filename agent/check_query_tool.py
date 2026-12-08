"""Test the agent's query tool against the database (M2).

Run from the repository root, with the database running:

    uv run --env-file .env python -m agent.check_query_tool

Connects as agent_reader and checks the three layers of agent/query_tool.py: validation,
database permissions, and limits. Prints row counts and PASS or FAIL only, never donor
records. Exits with 1 if a check fails, and with 0 if all pass.
"""

import re
import sys
import time

import pymssql

from agent.db import connect
from agent.query_tool import DEFAULT_MAX_ROWS, QueryRejected, run_query

EXPECTED_LABEL_ROWS = 191_779
results: list[tuple[str, bool, str]] = []


def record(name: str, passed: bool, detail: str = "") -> None:
    results.append((name, passed, detail))


def error_number(error: Exception):
    """Return the SQL Server error number from a pymssql error, if it carries one."""
    if error.args and isinstance(error.args[0], int):
        return error.args[0]
    return None


def main() -> int:
    # 1. A valid query returns the expected count.
    result = run_query("SELECT COUNT(*) AS label_rows FROM mart.training_labels;")
    count = result.rows[0][0]
    record("A valid count query returns the expected count",
           count == EXPECTED_LABEL_ROWS, f"{count} rows (expected {EXPECTED_LABEL_ROWS})")

    # 2. A result larger than the limit is cut to the limit and marked as truncated.
    result = run_query("SELECT controln FROM mart.training_labels;")
    record("A large result is cut to the row limit and marked as truncated",
           len(result.rows) == DEFAULT_MAX_ROWS and result.truncated,
           f"{len(result.rows)} rows returned, truncated={result.truncated}")

    # 3. The validator rejects unsafe SQL before it reaches the database.
    unsafe = {
        "DELETE": "DELETE FROM mart.training_labels;",
        "EXEC": "EXEC sp_who;",
        "two statements": "SELECT 1 AS one; DROP TABLE core.gift;",
        "SELECT ... INTO": "SELECT * INTO #copy FROM mart.training_labels;",
        "a read from core": "SELECT TOP (1) controln FROM core.donor;",
    }
    for label, sql in unsafe.items():
        try:
            run_query(sql)
            record(f"The validator rejects {label}", False, "the statement ran")
        except QueryRejected:
            record(f"The validator rejects {label}", True)

    # 4. With the validator bypassed, the database itself refuses a write (error 229).
    connection = connect()
    try:
        connection.cursor().execute("DELETE FROM core.gift WHERE 1 = 0;")
        record("The database refuses a write that bypasses the validator", False,
               "the DELETE ran")
    except pymssql.Error as error:
        number = error_number(error)
        record("The database refuses a write that bypasses the validator",
               number == 229, f"error {number}")
    finally:
        connection.close()

    # 5. A slow statement is cancelled by the query timeout (2 s timeout, 5 s delay).
    connection = connect(query_timeout_seconds=2)
    start = time.perf_counter()
    try:
        connection.cursor().execute("WAITFOR DELAY '00:00:05';")
        record("The query timeout cancels a slow statement", False, "the statement finished")
    except pymssql.Error:
        elapsed = time.perf_counter() - start
        record("The query timeout cancels a slow statement", elapsed < 4.5,
               f"stopped after {elapsed:.1f} s")
    finally:
        connection.close()

    # 6. Dates and decimal amounts come back as exact text.
    result = run_query(
        "SELECT TOP (1) gift_date, gift_amount FROM mart.gift_history ORDER BY controln;"
    )
    gift_date, gift_amount = result.rows[0]
    record("Dates come back as YYYY-MM-DD text",
           isinstance(gift_date, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", gift_date) is not None)
    record("Decimal amounts come back as exact text",
           isinstance(gift_amount, str) and re.fullmatch(r"\d+\.\d+", gift_amount) is not None)

    failed = 0
    for name, passed, detail in results:
        failed += not passed
        print(f"{'PASS' if passed else 'FAIL'} {name}" + (f" ({detail})" if detail else ""))
    if failed:
        print(f"{failed} check(s) failed.", file=sys.stderr)
        return 1
    print("All query tool checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
