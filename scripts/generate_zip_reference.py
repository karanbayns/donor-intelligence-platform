"""Generate data/reference/zip_state.csv from the zipcodes package (M2).

Usage, from the repository root:  uv run scripts/generate_zip_reference.py

Writes one row per US ZIP code with its state and whether the package marks it active.
The stored procedures that add donors use this reference to check that a ZIP code exists
and belongs to the given state. The CSV is committed, so a rebuild does not need the
zipcodes package; run this script again only to refresh the reference.

Source: the zipcodes package (MIT licence), https://github.com/seanpianka/zipcodes.
"""

import csv
import importlib.metadata
import re
import sys
from pathlib import Path

import zipcodes

TARGET = Path("data/reference/zip_state.csv")
ZIP_PATTERN = re.compile(r"^\d{5}$")
STATE_PATTERN = re.compile(r"^[A-Z]{2}$")


def main() -> None:
    rows = []
    problems = []
    seen = set()
    for entry in zipcodes.list_all():
        zip_code, state, active = entry["zip_code"], entry["state"], entry["active"]
        if not ZIP_PATTERN.match(zip_code):
            problems.append(f"ZIP code {zip_code!r} is not 5 digits")
        if not STATE_PATTERN.match(state):
            problems.append(f"state {state!r} for ZIP code {zip_code} is not 2 capital letters")
        if zip_code in seen:
            problems.append(f"ZIP code {zip_code} appears more than once")
        seen.add(zip_code)
        rows.append((zip_code, state, 1 if active else 0))
    if problems:
        sys.exit("Stopping: the zipcodes data has problems:\n  " + "\n  ".join(problems[:20]))

    rows.sort()
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    with TARGET.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["zip_code", "state", "is_active"])
        writer.writerows(rows)

    version = importlib.metadata.version("zipcodes")
    active = sum(row[2] for row in rows)
    states = len({row[1] for row in rows})
    print(f"Wrote {TARGET} from zipcodes {version}: {len(rows)} ZIP codes "
          f"({active} active, {len(rows) - active} inactive) in {states} states.")


if __name__ == "__main__":
    main()
