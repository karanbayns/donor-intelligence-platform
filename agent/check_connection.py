"""Check the agent's database connection (M2).

Run from the repository root, with the database running:

    uv run --env-file .env python -m agent.check_connection

Connects as agent_reader and checks three things: the connection works, it uses the
agent_reader login, and that login can read the mart. Prints counts only, never donor
records. Exits with 1 if a check fails, and with 0 if all pass.
"""

import sys

from agent.db import DATABASE, LOGIN, connect

# Rows in mart.training_labels: 95,412 learning and 96,367 validation donors.
EXPECTED_LABEL_ROWS = 191_779


def main() -> int:
    connection = connect()
    try:
        cursor = connection.cursor()
        cursor.execute(
            "SELECT SUSER_SNAME(), DB_NAME(), "
            "CAST(SERVERPROPERTY('ProductVersion') AS nvarchar(128));"
        )
        login, database, version = cursor.fetchone()
        cursor.execute("SELECT COUNT_BIG(*) FROM mart.training_labels;")
        label_rows = cursor.fetchone()[0]
    finally:
        connection.close()

    print(f"SQL Server version: {version}")
    print(f"login: {login} (expected {LOGIN})")
    print(f"database: {database} (expected {DATABASE})")
    print(f"mart.training_labels rows: {label_rows} (expected {EXPECTED_LABEL_ROWS})")

    failures = []
    if login != LOGIN:
        failures.append("the connection does not use the agent_reader login")
    if database != DATABASE:
        failures.append("the connection is not to donor_intelligence")
    if label_rows != EXPECTED_LABEL_ROWS:
        failures.append("mart.training_labels does not have the expected row count")

    for failure in failures:
        print(f"FAIL: {failure}", file=sys.stderr)
    if failures:
        return 1
    print("The agent's database connection works.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
