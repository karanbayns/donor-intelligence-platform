#!/usr/bin/env python3
"""Profile the raw KDD Cup 1998 files. Standard library only (Python 3.8+).

Usage: python scripts/profile_data.py [--raw data/raw] [--out FILE]

Prints observations only, as summary counts. No record-level values are
printed. File roles are found by name, and every result is printed so it can
be checked by eye against the dataset documentation.
"""
import argparse
import csv
import re
import sys
from collections import Counter
from pathlib import Path

csv.field_size_limit(sys.maxsize)
KEY = "CONTROLN"
# Name-based rule: a column is treated as date-like if its name contains DATE
# or is DOB. This is an assumption about naming, not a claim from the dictionary.
DATE_NAME = re.compile(r"DATE|^DOB$")


def find_files(raw):
    txt = [p for p in raw.glob("*") if p.is_file() and p.suffix.lower() == ".txt"]

    def pick(pred):
        return sorted(p for p in txt if pred(p.name.lower()))

    return {
        "learning": pick(lambda n: "lrn" in n),
        "validation": pick(lambda n: "val" in n and "valtargt" not in n),
        "validation targets": pick(lambda n: "valtargt" in n),
    }


def shape(value):
    """Replace digits with 9 and letters with A, so formats can be compared."""
    return re.sub(r"[A-Za-z]", "A", re.sub(r"\d", "9", value))


def profile(path):
    # utf-8-sig removes a byte order mark if present; errors="replace" keeps
    # the run going on unexpected bytes and the count is reported below.
    with open(path, newline="", encoding="utf-8-sig", errors="replace") as handle:
        reader = csv.reader(handle)
        try:
            header = next(reader)
        except StopIteration:
            return None
        n = len(header)
        blanks, zeros = [0] * n, [0] * n
        date_idx = [i for i, h in enumerate(header) if DATE_NAME.search(h)]
        patterns = {i: Counter() for i in date_idx}
        key_i = header.index(KEY) if KEY in header else None
        keys, rows, ragged = [], 0, 0
        for row in reader:
            if not row:
                continue
            rows += 1
            if len(row) != n:
                ragged += 1
                continue
            for i, v in enumerate(row):
                s = v.strip()
                if s == "":
                    blanks[i] += 1
                elif s == "0":
                    zeros[i] += 1
            for i in date_idx:
                patterns[i][shape(row[i].strip())] += 1
            if key_i is not None:
                keys.append(row[key_i].strip())
    return dict(header=header, rows=rows, ragged=ragged, blanks=blanks,
                zeros=zeros, patterns=patterns, keys=keys, key_i=key_i)


def report(raw, emit):
    files = find_files(raw)
    results = {}
    for role, paths in files.items():
        emit(f"\n=== {role}: {[p.name for p in paths]}")
        if len(paths) != 1:
            emit(f"EXPECTED exactly one file; found {len(paths)}. Skipping.")
            continue
        r = profile(paths[0])
        if r is None:
            emit("File is empty.")
            continue
        results[role] = r
        h = r["header"]
        emit(f"records (excluding header): {r['rows']}")
        emit(f"fields in header: {len(h)}")
        emit(f"rows whose field count differs from the header (excluded from the counts below): {r['ragged']}")
        emit(f"first 8 header names: {h[:8]}")
        if r["key_i"] is None:
            emit(f"{KEY} is NOT in the header")
        else:
            k = r["keys"]
            dup = len(k) - len(set(k))
            emit(f"{KEY}: {len(k)} values, {len(set(k))} distinct, "
                 f"duplicates={dup}, unique={dup == 0}")

    emit("\n=== key overlap between files")
    names = list(results)
    shown = False
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if results[a]["key_i"] is not None and results[b]["key_i"] is not None:
                ov = len(set(results[a]["keys"]) & set(results[b]["keys"]))
                emit(f"{a} and {b}: {ov} shared {KEY} values")
                shown = True
    if not shown:
        emit("not computed (need two files that both contain the key)")

    for role in ("learning", "validation"):
        if role not in results:
            continue
        r, h = results[role], results[role]["header"]
        emit(f"\n=== {role}: date-like columns (name contains DATE, or is DOB)")
        emit("shape: 9 = digit, A = letter; up to 4 most common shapes with counts")
        for i, c in r["patterns"].items():
            top = [("(blank)" if s == "" else s, n) for s, n in c.most_common(4)]
            emit(f"{h[i]}: {top}")
        emit(f"\n=== {role}: missing-value indicators")
        order = sorted(range(len(h)), key=lambda i: -r["blanks"][i])[:15]
        emit(f"15 columns with most blanks: {[(h[i], r['blanks'][i]) for i in order]}")
        order = sorted(range(len(h)), key=lambda i: -r["zeros"][i])[:15]
        emit(f"15 columns with most zeros: {[(h[i], r['zeros'][i]) for i in order]}")
        if "AGE" in h:
            j = h.index("AGE")
            emit(f"AGE: blanks={r['blanks'][j]}, zeros={r['zeros'][j]}")
        else:
            emit("AGE is not in the header")

    if "validation targets" in results:
        emit(f"\n=== validation targets header: {results['validation targets']['header']}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--raw", type=Path, default=Path("data/raw"))
    ap.add_argument("--out", type=Path, help="also write the report to this file")
    args = ap.parse_args()
    if not args.raw.is_dir():
        raise SystemExit(f"Directory not found: {args.raw}")
    lines = []

    def emit(text):
        print(text)
        lines.append(text)

    report(args.raw, emit)
    if args.out:
        args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
