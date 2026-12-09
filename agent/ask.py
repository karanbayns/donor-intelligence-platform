"""Ask the agent questions about the donor data, and add donors, from the command line (M2).

Run from the repository root, with the database running:

    uv run --env-file .env python -m agent.ask "How many donors responded to the 97NK mailing?"

With a question, answers it and exits. Without one, starts an interactive session in
which follow-up questions keep the earlier conversation; press Return on an empty line to
end it. Each answer is followed by the SQL statements that produced it, and by the
documents it searched, with the citations returned, and by any scores requested from the
scoring API. Every question, query, search, scoring call, and answer is recorded in
logs/agent.jsonl.

When the agent proposes a new donor, the proposal is shown and nothing is added until you
type yes. A possible duplicate needs a second yes. Anything else, or the end of input,
cancels the proposal. Each proposal, decision, and new key is recorded in the log.
"""

import json
import sys

from agent.assistant import Answer, Assistant
from agent.donor_entry import DonorNotAdded, DonorProposal

LABELS = {
    "state": "state",
    "gender": "gender",
    "zip": "ZIP code",
    "birth_date": "birth date",
    "age": "age",
    "ageflag": "age flag",
    "homeownr": "home owner",
    "income": "income",
}


def print_answer(answer: Answer) -> None:
    print()
    print(answer.text)
    if answer.queries:
        print()
        print("SQL used:")
        for number, query in enumerate(answer.queries, start=1):
            if query.result is not None:
                outcome = f"{len(query.result.rows)} rows"
                if query.result.truncated:
                    outcome += ", truncated"
            else:
                outcome = f"{query.status}: {query.error}"
            print(f"[{number}] ({outcome})")
            print(query.sql.strip())
    if answer.searches:
        print()
        print("Documents searched:")
        for number, search in enumerate(answer.searches, start=1):
            print(f"[{number}] {search.query}")
            if search.error:
                print(f"    failed: {search.error}")
            for citation in search.citations:
                print(f"    {citation}")
            if search.stale:
                print(f"    note: changed since the index was built: {', '.join(search.stale)}")
    if answer.scorings:
        print()
        print("Scores requested:")
        for number, scoring in enumerate(answer.scorings, start=1):
            outcome = (f"failed: {scoring['error']}" if scoring["error"]
                       else f"{scoring['count']} donors, model version {', '.join(scoring['versions']) or 'none'}")
            print(f"[{number}] {scoring['tool']} {json.dumps(scoring['request'])} ({outcome})")
    print()


def ask_yes_no(prompt: str) -> bool:
    """Return True only if the user types yes; the end of input counts as no."""
    while True:
        try:
            reply = input(prompt).strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return False
        if reply in ("yes", "y"):
            return True
        if reply in ("no", "n"):
            return False
        print("Please type yes or no.")


def describe(proposal: DonorProposal) -> str:
    return ", ".join(f"{LABELS[name]} {'not given' if value is None else value}"
                     for name, value in proposal.values.items())


def confirm_pending(assistant: Assistant) -> None:
    """Show the pending proposal, ask the user to confirm it, and add the donor if confirmed."""
    proposal = assistant.pending
    print("Proposed donor (nothing has been added yet):")
    print(f"  {describe(proposal)}")
    keys = ", ".join(str(key) for key in proposal.duplicate_keys)
    if proposal.duplicate_count > len(proposal.duplicate_keys):
        keys += f", and {proposal.duplicate_count - len(proposal.duplicate_keys)} more"
    if proposal.duplicate_count:
        print(f"  Possible duplicates: {proposal.duplicate_count} donor(s) with the same ZIP code, "
              f"birth date, and gender: {keys}")
    else:
        print("  Possible duplicates: none")

    if not ask_yes_no("Add this donor? (yes/no): "):
        assistant.decide(add=False)
        print("Cancelled. Nothing was added.")
        print()
        return
    if proposal.duplicate_count and not ask_yes_no(
            f"Add it even though it may duplicate donor(s) {keys}? (yes/no): "):
        assistant.decide(add=False)
        print("Cancelled. Nothing was added.")
        print()
        return
    try:
        key = assistant.decide(add=True, confirm_duplicates=proposal.duplicate_count > 0)
    except DonorNotAdded as error:
        print(f"Not added: {error}")
    else:
        print(f"Added donor {key}.")
    print()


def handle(assistant: Assistant, question: str) -> None:
    print_answer(assistant.ask(question))
    if assistant.pending is not None:
        confirm_pending(assistant)


def main() -> int:
    assistant = Assistant()
    print(f"Model: {assistant.model}. Logging to {assistant.log.path} "
          f"(session {assistant.log.session_id}).")
    if len(sys.argv) > 1:
        handle(assistant, " ".join(sys.argv[1:]))
        return 0
    while True:
        try:
            question = input("Question (Return to quit): ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not question:
            return 0
        try:
            handle(assistant, question)
        except Exception as error:  # report and keep the session going
            print(f"Error: {type(error).__name__}: {error}", file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
