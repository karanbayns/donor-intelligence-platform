#!/usr/bin/env python3
"""Check whether the byte-split fields equal the bytes of their source codes.

Usage: uv run scripts/check_derived.py [--raw data/raw]

The dictionary describes RFA_2R, RFA_2F, and RFA_2A as the recency, frequency,
and amount codes of RFA_2, and MDMAUD_R, MDMAUD_F, and MDMAUD_A as the same
codes of MDMAUD. This script compares each split field with the matching
character of its source field, in both files. It prints counts and the
distinct code values only, never record-level values.
"""
import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

csv.field_size_limit(sys.maxsize)
# split field -> (source field, character position, counting from 0)
SPLITS = {
    "RFA_2R": ("RFA_2", 0), "RFA_2F": ("RFA_2", 1), "RFA_2A": ("RFA_2", 2),
    "MDMAUD_R": ("MDMAUD", 0), "MDMAUD_F": ("MDMAUD", 1), "MDMAUD_A": ("MDMAUD", 2),
}
FILES = {"learning": "cup98LRN.txt", "validation": "cup98VAL.txt"}


def check(path):
    match, mismatch, short = Counter(), Counter(), Counter()
    values = {f: Counter() for f in SPLITS}
    with open(path, newline="", encoding="utf-8-sig", errors="replace") as f:
        reader = csv.DictReader(f)
        missing = [c for c in list(SPLITS) + ["RFA_2", "MDMAUD"] if c not in reader.fieldnames]
        if missing:
            raise SystemExit(f"Stopping: columns not found in {path.name}: {missing}")
        for row in reader:
            for field, (source, pos) in SPLITS.items():
                split, code = row[field].strip(), row[source].strip()
                values[field][split] += 1
                if len(code) <= pos:
                    short[field] += 1
                elif split == code[pos]:
                    match[field] += 1
                else:
                    mismatch[field] += 1
    return match, mismatch, short, values


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--raw", type=Path, default=Path("data/raw"))
    raw = ap.parse_args().raw
    total_mismatch = 0
    for role, name in FILES.items():
        match, mismatch, short, values = check(raw / name)
        print(f"\n=== {role}: {name}")
        print("field: equals source character | differs | source code too short | distinct values")
        for field in SPLITS:
            total_mismatch += mismatch[field] + short[field]
            print(f"{field}: {match[field]} | {mismatch[field]} | {short[field]} | "
                  f"{sorted(values[field])}")
    print(f"\nrows where a split field does not equal its source character: {total_mismatch}")


if __name__ == "__main__":
    main()
