"""Test the donor entry tool against the database, without the Claude API (M2).

Run from the repository root, with the database running:

    uv run --env-file .env python -m agent.check_donor_tool

Calls agent/donor_entry.py directly: previews as agent_writer, adds as agent_writer, and
counts and reads entered donors as agent_reader through mart.donor_profile. Prints counts,
keys, and PASS or FAIL only. Exits with 1 if a check fails, and with 0 if all pass.

The checks add two fictional donors, which stay in the database until the next rebuild
(scripts/rebuild_database.sh). Earlier runs may have left donors with the same values, so
the checks compare counts before and after, rather than expecting exact totals.
"""

import sys

from agent.db import connect
from agent.donor_entry import (INVALID_DONOR_ERROR, UNCONFIRMED_DUPLICATE_ERROR, DonorNotAdded,
                               add_donor, preview_donor)

ENTERED_KEY_START = 200_001
VALID = {"state": "OR", "gender": "F", "zip": "97201", "birth_year": 1971, "birth_month": 6,
         "homeownr": "H"}
results: list[tuple[str, bool, str]] = []


def record(name: str, passed: bool, detail: str = "") -> None:
    results.append((name, passed, detail))


def entered_count() -> int:
    connection = connect()
    try:
        cursor = connection.cursor()
        cursor.execute("SELECT COUNT(*) FROM mart.donor_profile WHERE sample = 'entered';")
        return cursor.fetchone()[0]
    finally:
        connection.close()


def read_entered(key: int):
    """Read one entered donor as agent_reader; returns None if it is not visible."""
    connection = connect()
    try:
        cursor = connection.cursor(as_dict=True)
        cursor.execute(
            "SELECT sample, state, zip, gender, birth_date, ageflag, homeownr "
            "FROM mart.donor_profile WHERE controln = %s;", (key,))
        return cursor.fetchone()
    finally:
        connection.close()


def refused_with(arguments: dict, text: str) -> tuple[bool, str]:
    proposal = preview_donor(arguments)
    return (not proposal.is_valid and text.lower() in proposal.problems.lower(),
            proposal.problems[:120])


def main() -> int:
    start = entered_count()

    # 1. A valid donor is previewed with the values that would be stored, and nothing is written.
    proposal = preview_donor(VALID)
    values = proposal.values
    record("A valid donor is accepted by the preview", proposal.is_valid, proposal.problems[:120])
    record("The preview returns the values that would be stored",
           values.get("state") == "OR" and values.get("zip") == "97201"
           and values.get("gender") == "F" and values.get("birth_date") == "1971-06-01"
           and values.get("homeownr") == "H",
           f"birth_date {values.get('birth_date')}")
    record("The age is inferred from the birth date",
           values.get("ageflag") == "I" and isinstance(values.get("age"), int),
           f"age {values.get('age')}, ageflag {values.get('ageflag')}")
    record("The preview writes nothing", entered_count() == start)

    # 2. The database rules are applied: ZIP code and state, and required gender.
    passed, detail = refused_with({**VALID, "zip": "90210"}, "")
    record("A ZIP code from another state is refused", passed, detail)
    no_gender = {name: value for name, value in VALID.items() if name != "gender"}
    passed, detail = refused_with(no_gender, "")
    record("A donor without a gender is refused", passed, detail)

    # 3. Fields that cannot be stored, and values of the wrong type, are refused in Python.
    passed, detail = refused_with({**VALID, "name": "Test Donor"}, "name is not a field")
    record("A field that is not stored (a name) is refused", passed, detail)
    passed, detail = refused_with({**VALID, "birth_year": "nineteen seventy"}, "birth_year")
    record("A value of the wrong type is refused", passed, detail)

    # 4. An invalid proposal cannot be added.
    invalid = preview_donor({**VALID, "zip": "90210"})
    try:
        add_donor(invalid, confirm_duplicates=True)
        record("An invalid proposal cannot be added", False, "it was added")
    except DonorNotAdded as error:
        record("An invalid proposal cannot be added", error.number == INVALID_DONOR_ERROR,
               f"error {error.number}")
    record("Nothing was written by the refused checks", entered_count() == start)

    # 5. A valid donor is added, and agent_reader can see it.
    first = preview_donor(VALID)
    key = add_donor(first, confirm_duplicates=first.duplicate_count > 0)
    record("A valid donor is added with a key of 200001 or more", key >= ENTERED_KEY_START,
           f"key {key}")
    record("Exactly one donor was added", entered_count() == start + 1)
    row = read_entered(key)
    record("agent_reader sees the new donor in mart.donor_profile as 'entered'",
           row is not None and row["sample"] == "entered" and row["state"] == "OR"
           and row["zip"] == "97201" and str(row["birth_date"]) == "1971-06-01",
           "" if row else "not found")

    # 6. The same donor again is a possible duplicate: refused unless confirmed.
    second = preview_donor(VALID)
    record("The preview lists the new donor as a possible duplicate",
           second.duplicate_count >= 1 and key in second.duplicate_keys,
           f"{second.duplicate_count} possible duplicate(s)")
    try:
        add_donor(second, confirm_duplicates=False)
        record("An unconfirmed duplicate is refused", False, "it was added")
    except DonorNotAdded as error:
        record("An unconfirmed duplicate is refused", error.number == UNCONFIRMED_DUPLICATE_ERROR,
               f"error {error.number}")
    record("The refused duplicate wrote nothing", entered_count() == start + 1)
    second_key = add_donor(second, confirm_duplicates=True)
    record("A confirmed duplicate is added under a new key",
           second_key > key and entered_count() == start + 2, f"key {second_key}")

    failed = 0
    for name, passed, detail in results:
        failed += not passed
        print(f"{'PASS' if passed else 'FAIL'} {name}" + (f" ({detail})" if detail else ""))
    if failed:
        print(f"{failed} check(s) failed.", file=sys.stderr)
        return 1
    print(f"All donor tool checks passed. Test donors {key} and {second_key} remain until the "
          "next rebuild.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
