#!/usr/bin/env python3
"""Check that every date-like field in the raw files is in YYMM format.

Usage: uv run scripts/check_dates.py [--raw data/raw]

A column is date-like if its name contains DATE or is DOB (the same rule as
profile_data.py). For each column the script prints counts and value ranges
only, never record-level values. DOB values shorter than four digits are
padded with leading zeros before checking, because M1-03 found that DOB is
stored without them; this padding is reported, not hidden.
"""
import argparse
import csv
import re
import sys
from collections import Counter
from pathlib import Path

csv.field_size_limit(sys.maxsize)
DATE_NAME = re.compile(r"DATE|^DOB$")
FILES = {"learning": "cup98LRN.txt", "validation": "cup98VAL.txt"}


def check(path):
    with open(path, newline="", encoding="utf-8-sig", errors="replace") as f:
        reader = csv.reader(f)
        header = next(reader)
        cols = [(i, h) for i, h in enumerate(header) if DATE_NAME.search(h)]
        stats = {h: dict(blank=0, zero=0, not_digits=0, padded=0, other_len=Counter(),
                         years=Counter(), months=Counter()) for _, h in cols}
        rows = skipped = 0
        for row in reader:
            if len(row) != len(header):
                skipped += 1
                continue
            rows += 1
            for i, h in cols:
                s, v = stats[h], row[i].strip()
                if v == "":
                    s["blank"] += 1
                    continue
                if not v.isdigit():
                    s["not_digits"] += 1
                    continue
                if v.strip("0") == "":
                    s["zero"] += 1
                    continue
                if h == "DOB" and len(v) < 4:
                    v = v.zfill(4)
                    s["padded"] += 1
                if len(v) != 4:
                    s["other_len"][len(v)] += 1
                    continue
                s["years"][v[:2]] += 1
                s["months"][v[2:]] += 1
    return rows, skipped, stats


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--raw", type=Path, default=Path("data/raw"))
    raw = ap.parse_args().raw
    for role, name in FILES.items():
        path = raw / name
        if not path.is_file():
            print(f"\n=== {role}: {path} not found, skipped")
            continue
        rows, skipped, stats = check(path)
        print(f"\n=== {role}: {name}, {rows} rows checked, "
              f"{skipped} rows skipped because their field count differs from the header")
        print("column: checked | blank | zero | not digits | other lengths | "
              "DOB padded | year range | month range | months outside 01-12")
        for h, s in stats.items():
            checked = sum(s["months"].values())
            bad = sum(n for m, n in s["months"].items() if not 1 <= int(m) <= 12)
            yr = f"{min(s['years'])}-{max(s['years'])}" if s["years"] else "none"
            mo = f"{min(s['months'])}-{max(s['months'])}" if s["months"] else "none"
            print(f"{h}: {checked} | {s['blank']} | {s['zero']} | {s['not_digits']} | "
                  f"{dict(s['other_len'])} | {s['padded']} | {yr} | {mo} | {bad}")


if __name__ == "__main__":
    main()
