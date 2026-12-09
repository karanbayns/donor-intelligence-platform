"""End-to-end check of donor entry through the agent, with the Claude API (M2).

Run from the repository root, with the database running:

    uv run --env-file .env python -m agent.check_donor_entry

Asks Claude to add a fictional donor, and plays the user's part in code: it cancels the
first proposal, asks for the same donor again, confirms the second proposal, and then asks
Claude for the new key. It checks that Claude has no tool that writes, that nothing is
added before confirmation, that exactly one donor is added after it, and that the log holds
every proposal, decision, and insert. Uses about 6 to 8 API calls, and logs to
logs/check_donor_entry.jsonl so the main log stays clean. Prints counts, keys, and PASS or
FAIL only. Exits with 1 if a check fails.

The donor added here stays in the database until the next rebuild
(scripts/rebuild_database.sh).
"""

import json
import sys

from agent.assistant import Assistant
from agent.audit_log import AuditLog
from agent.check_donor_tool import entered_count, read_entered

REQUEST = ("Please add a new donor: female, living in Oregon, ZIP code 97201, born in March "
           "1980, a home owner, income category 4.")
AGAIN = "Sorry, I cancelled that by mistake. Please propose the same donor again."
FOLLOW_UP = "What key was the new donor given?"
EXPECTED = {"state": "OR", "gender": "F", "zip": "97201", "birth_date": "1980-03-01",
            "homeownr": "H", "income": 4}
ENTERED_KEY_START = 200_001
results: list[tuple[str, bool, str]] = []


def record(name: str, passed: bool, detail: str = "") -> None:
    results.append((name, passed, detail))


def matches_request(proposal) -> tuple[bool, str]:
    if proposal is None:
        return False, "no valid proposal"
    wrong = [name for name, value in EXPECTED.items() if proposal.values.get(name) != value]
    return not wrong, ("differs in: " + ", ".join(wrong)) if wrong else ""


def report() -> int:
    failed = 0
    for name, passed, detail in results:
        failed += not passed
        print(f"{'PASS' if passed else 'FAIL'} {name}" + (f" ({detail})" if detail else ""))
    if failed:
        print(f"{failed} check(s) failed.", file=sys.stderr)
        return 1
    print("Donor entry through the agent works.")
    return 0


def main() -> int:
    log = AuditLog("logs/check_donor_entry.jsonl")
    assistant = Assistant(log=log)
    tool_names = sorted(tool["name"] for tool in assistant.tools)
    record("Claude has no tool that writes: only the query, the search, the scores, and the proposal",
           tool_names == ["get_donor_scores", "propose_new_donor", "rank_donors", "run_sql_query",
                          "search_documents"], ", ".join(tool_names))
    start = entered_count()

    # 1. Claude proposes the requested donor, and nothing is added yet.
    answer = assistant.ask(REQUEST)
    passed, detail = matches_request(answer.pending)
    record("Claude proposes the requested donor", passed, detail)
    record("Nothing is added before confirmation", entered_count() == start)
    if answer.pending is None:
        print("Claude made no valid proposal. Its answer was:\n" + answer.text, file=sys.stderr)
        return report()

    # 2. The user cancels: nothing is added.
    assistant.decide(add=False)
    record("Cancelling adds nothing", entered_count() == start and assistant.pending is None)

    # 3. The user asks again and confirms: exactly one donor is added.
    answer = assistant.ask(AGAIN)
    passed, detail = matches_request(answer.pending)
    record("Claude proposes the same donor again", passed, detail)
    if answer.pending is None:
        print("Claude made no valid proposal. Its answer was:\n" + answer.text, file=sys.stderr)
        return report()
    key = assistant.decide(add=True, confirm_duplicates=answer.pending.duplicate_count > 0)
    record("Confirming adds exactly one donor", entered_count() == start + 1, f"key {key}")
    row = read_entered(key)
    record("The new donor has a key of 200001 or more and is visible as 'entered'",
           key >= ENTERED_KEY_START and row is not None and row["sample"] == "entered",
           "" if row else "not found")

    # 4. Claude is told the outcome, so a follow-up question can use the new key.
    answer = assistant.ask(FOLLOW_UP)
    record("Claude states the new key in a follow-up answer", str(key) in answer.text)

    # 5. The log holds every proposal, decision, and insert, and no result rows.
    with log.path.open(encoding="utf-8") as log_file:
        events = [json.loads(line) for line in log_file]
    session = [event for event in events if event["session_id"] == log.session_id]
    proposals = [event for event in session if event["event"] == "donor_proposal"]
    decisions = [event["decision"] for event in session if event["event"] == "donor_decision"]
    added = [event["controln"] for event in session if event["event"] == "donor_added"]
    record("The log holds the valid proposals", sum(event["is_valid"] for event in proposals) >= 2,
           f"{len(proposals)} proposal event(s)")
    record("The log holds both decisions, cancel then add", decisions == ["cancel", "add"],
           ", ".join(decisions))
    record("The log holds the insert with the new key", added == [key], f"{added}")
    record("The log holds no result rows", not any("rows" in event for event in session))
    return report()


if __name__ == "__main__":
    sys.exit(main())
