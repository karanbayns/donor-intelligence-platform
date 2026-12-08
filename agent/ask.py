"""Ask the agent questions about the donor data from the command line (M2).

Run from the repository root, with the database running:

    uv run --env-file .env python -m agent.ask "How many donors responded to the 97NK mailing?"

With a question, answers it and exits. Without one, starts an interactive session in
which follow-up questions keep the earlier conversation; press Return on an empty line to
end it. Each answer is followed by the SQL statements that produced it. Every question,
query, and answer is recorded in logs/agent.jsonl.
"""

import sys

from agent.assistant import Answer, Assistant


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
    print()


def main() -> int:
    assistant = Assistant()
    print(f"Model: {assistant.model}. Logging to {assistant.log.path} "
          f"(session {assistant.log.session_id}).")
    if len(sys.argv) > 1:
        print_answer(assistant.ask(" ".join(sys.argv[1:])))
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
            print_answer(assistant.ask(question))
        except Exception as error:  # report and keep the session going
            print(f"Error: {type(error).__name__}: {error}", file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
