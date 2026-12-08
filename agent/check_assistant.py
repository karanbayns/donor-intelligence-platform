"""End-to-end check of the agent loop and its audit log (M2).

Run from the repository root, with the database running:

    uv run --env-file .env python -m agent.check_assistant

Asks Claude one fixed question whose answer is known, using a few API calls, and checks
that a query ran, that the database returned the known count, that the answer states it,
and that the log holds every event of the question without any result rows. Logs to
logs/check_assistant.jsonl so the main log stays clean. Exits with 1 if a check fails.
"""

import json
import sys

from agent.assistant import Assistant
from agent.audit_log import AuditLog

QUESTION = "How many rows does mart.training_labels contain?"
EXPECTED_COUNT = 191_779
REQUIRED_EVENTS = {"question", "model_call", "tool_call", "tool_result", "answer"}


def main() -> int:
    log = AuditLog("logs/check_assistant.jsonl")
    answer = Assistant(log=log).ask(QUESTION)

    checks = []
    ok_queries = [query for query in answer.queries if query.status == "ok"]
    checks.append(("At least one query ran successfully", bool(ok_queries),
                   f"{len(answer.queries)} queries, {len(ok_queries)} succeeded"))
    # Any row of any successful query may hold the count: Claude may also return a
    # breakdown, for example one row per sample followed by a total row.
    returned = any(EXPECTED_COUNT in row
                   for query in ok_queries for row in query.result.rows)
    checks.append(("The database returned the known count", returned, f"expected {EXPECTED_COUNT}"))
    stated = "191,779" in answer.text or "191779" in answer.text
    checks.append(("The answer states the count", stated, ""))

    with log.path.open(encoding="utf-8") as log_file:
        events = [json.loads(line) for line in log_file]
    session = [event for event in events if event["session_id"] == log.session_id]
    found = {event["event"] for event in session}
    checks.append(("The log holds every event of the question", REQUIRED_EVENTS <= found,
                   "missing: " + ", ".join(sorted(REQUIRED_EVENTS - found)) if REQUIRED_EVENTS - found else ""))
    logged_sql = [event["sql"] for event in session
                  if event["event"] == "tool_call" and event["tool"] == "run_sql_query"]
    checks.append(("The log holds the SQL of every query",
                   logged_sql == [query.sql for query in answer.queries], f"{len(logged_sql)} statements"))
    checks.append(("The log holds no result rows",
                   not any("rows" in event for event in session), ""))

    failed = 0
    for name, passed, detail in checks:
        failed += not passed
        print(f"{'PASS' if passed else 'FAIL'} {name}" + (f" ({detail})" if detail else ""))
    if failed:
        print(f"{failed} check(s) failed. The answer was:\n{answer.text}", file=sys.stderr)
        return 1
    print("The agent loop and its audit log work.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
