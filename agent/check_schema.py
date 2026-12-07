"""Check that the agent can read the mart schema and its descriptions (M2).

Run from the repository root, after scripts/create_mart.sh:

    uv run --env-file .env python -m agent.check_schema

Connects as agent_reader, the agent's own login, and checks that it can see the four
mart views and a description for every view and column. This shows that the login's
SELECT permission on the mart schema is enough to read the descriptions. Exits with 1 if
a check fails, and with 0 if all pass.
"""

import sys

from agent.db import connect
from agent.schema import format_for_prompt, load_mart_schema

EXPECTED_VIEWS = {"donor_profile", "gift_history", "donor_rfa_asof", "training_labels"}


def main() -> int:
    connection = connect()
    try:
        views = load_mart_schema(connection)
    finally:
        connection.close()

    failures = []
    seen = {view.name for view in views}
    for name in sorted(EXPECTED_VIEWS - seen):
        failures.append(f"mart.{name} is not visible to agent_reader")

    for view in views:
        described = sum(1 for column in view.columns if column.description)
        print(f"mart.{view.name}: {len(view.columns)} columns, {described} described")
        if not view.description:
            failures.append(f"mart.{view.name} has no view description")
        for column in view.columns:
            if not column.description:
                failures.append(f"mart.{view.name}.{column.name} has no description")

    prompt_text = format_for_prompt(views)
    print(f"Schema text for the model: {len(prompt_text)} characters")

    for failure in failures:
        print(f"FAIL: {failure}", file=sys.stderr)
    if failures:
        return 1
    print("agent_reader can read every mart view and description.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
