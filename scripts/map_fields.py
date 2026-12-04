#!/usr/bin/env python3
"""Build the field-to-table mapping for M1-04 from the data dictionary.

Usage: uv run scripts/map_fields.py [--raw data/raw] [--out docs/field_mapping.csv]

Field names and their order come from the dictionary (data/raw/docs/cup98dic.txt).
Each field is assigned to a destination table by its dictionary section, using
the ranges in GROUPS below. The script then compares the dictionary with the
learning and validation headers and reports every difference. It reads header
rows only, never records.
"""
import argparse
import csv
import re
import sys
from collections import Counter
from pathlib import Path

# (first field, last field, dictionary section, destination table, note)
# Ranges follow the dictionary's own order and must cover every field once.
GROUPS = [
    ("ODATEDW", "HIT", "Donor attributes", "donor", ""),
    ("MBCRAFT", "PUBOPP", "Mail order responses", "donor_lifestyle", ""),
    ("DATASRCE", "DATASRCE", "Overlay data source", "donor", ""),
    ("MALEMILI", "FEDGOV", "Neighbourhood percentages", "donor_neighbourhood", ""),
    ("SOLP3", "GEOCODE", "Solicitation limits and flags", "donor", ""),
    ("COLLECT1", "LIFESRC", "Donor interests", "donor_lifestyle", ""),
    ("PEPSTRFL", "PEPSTRFL", "PEP Star status", "donor", ""),
    ("POP901", "AC2", "1990 Census neighbourhood", "donor_neighbourhood", ""),
    ("ADATE_2", "ADATE_24", "Promotion history: mail dates", "donor_promotion", "wide to long"),
    ("RFA_2", "RFA_24", "Promotion history: RFA status", "donor_promotion", "wide to long"),
    ("CARDPROM", "NUMPRM12", "Promotion summaries", "donor_summary", "proposed table"),
    ("RDATE_3", "RDATE_24", "Giving history: gift dates", "gift", "wide to long"),
    ("RAMNT_3", "RAMNT_24", "Giving history: gift amounts", "gift", "wide to long"),
    ("RAMNTALL", "AVGGIFT", "Giving summaries", "donor_summary", "proposed table; leakage unresolved for some fields"),
    ("CONTROLN", "CONTROLN", "Record key", "donor", "primary key"),
    ("TARGET_B", "TARGET_D", "Targets", "donor_target", "labels only"),
    ("HPHONE_D", "HPHONE_D", "Phone indicator", "donor", ""),
    ("RFA_2R", "MDMAUD_A", "Byte splits of RFA_2 and MDMAUD", "not loaded to core",
     "copies of RFA_2 and MDMAUD characters, verified by scripts/check_derived.py; kept in stg"),
    ("CLUSTER2", "GEOCODE2", "Cluster and county size", "donor", ""),
]
WIDE_COLUMN = {"ADATE": "mail_date", "RFA": "rfa_code", "RDATE": "gift_date", "RAMNT": "gift_amount"}
# Descriptive names for fields that are used often or whose source name is unclear.
# Every other field keeps its source name in lowercase. See docs/erd.md.
RENAMES = {
    "PVASTATE": "chapter_region_code",
    "DOB": "birth_date",
    "ODATEDW": "origin_date",
    "FISTDATE": "first_gift_date",
    "NEXTDATE": "second_gift_date",
    "LASTDATE": "last_gift_date",
    "LASTGIFT": "last_gift_amount",
    "MINRDATE": "min_gift_date",
    "MINRAMNT": "min_gift_amount",
    "MAXRDATE": "max_gift_date",
    "MAXRAMNT": "max_gift_amount",
    "MAXADATE": "last_promotion_date",
}


def dictionary(path):
    names, codes = [], {}
    for line in open(path, encoding="utf-8", errors="replace"):
        m = re.match(r"^([A-Z][A-Z0-9_]*)\s{2,}\S", line)
        if m:
            names.append(m.group(1))
        c = re.search(r"'(\d\d[A-Z0-9]{2})'\s*==>\s*xxxx_(\d+)", line)
        if c:
            codes[int(c.group(2))] = c.group(1)
    return names, codes


def header(path):
    with open(path, newline="", encoding="utf-8-sig", errors="replace") as f:
        return next(csv.reader(f))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--raw", type=Path, default=Path("data/raw"))
    ap.add_argument("--out", type=Path, default=Path("docs/field_mapping.csv"))
    args = ap.parse_args()
    names, codes = dictionary(args.raw / "docs" / "cup98dic.txt")
    lrn = header(args.raw / "cup98LRN.txt")
    val = header(args.raw / "cup98VAL.txt")

    problems = 0
    dup = [n for n, c in Counter(names).items() if c > 1]
    print(f"dictionary fields: {len(names)} ({len(set(names))} distinct); duplicates: {dup}")
    print(f"promotion codes found in dictionary: {len(codes)}")
    print(f"learning header fields: {len(lrn)}; validation header fields: {len(val)}")
    only_dict = [n for n in names if n not in lrn]
    only_lrn = [n for n in lrn if n not in names]
    print(f"in dictionary but not in learning header: {only_dict}")
    print(f"in learning header but not in dictionary: {only_lrn}")
    print(f"dictionary order equals learning header order: {names == lrn}")
    problems += bool(dup) + bool(only_dict) + bool(only_lrn)

    assign = {}
    for first, last, section, table, note in GROUPS:
        if first not in names or last not in names:
            print(f"GROUP ERROR: {first} or {last} not in dictionary")
            problems += 1
            continue
        i, j = names.index(first), names.index(last)
        if i > j:
            print(f"GROUP ERROR: {first} comes after {last}")
            problems += 1
            continue
        for n in names[i:j + 1]:
            if n in assign:
                print(f"GROUP ERROR: {n} assigned twice")
                problems += 1
            assign[n] = (section, table, note)
    unassigned = [n for n in names if n not in assign]
    print(f"fields not assigned to any group: {unassigned}")
    problems += bool(unassigned)

    missing_renames = [n for n in RENAMES if n not in names]
    print(f"renamed fields not in dictionary: {missing_renames}")
    problems += bool(missing_renames)

    rows = []
    for k, n in enumerate(names, 1):
        section, table, note = assign.get(n, ("", "UNASSIGNED", ""))
        m = re.fullmatch(r"(ADATE|RFA|RDATE|RAMNT)_(\d+)", n)
        if m:
            column, code = WIDE_COLUMN[m.group(1)], codes.get(int(m.group(2)), "NOT FOUND")
        else:
            column, code = RENAMES.get(n, n.lower()), ""
        rows.append({
            "source_field": n,
            "dictionary_order": k,
            "learning_position": lrn.index(n) + 1 if n in lrn else "",
            "in_validation": "Y" if n in val else "N",
            "dictionary_section": section,
            "destination_table": table,
            "destination_column": column,
            "promotion_code": code,
            "note": note,
        })
    # Wide fields share a column name by design (one row per promotion); every
    # other destination column must be unique within its table.
    pairs = Counter((r["destination_table"], r["destination_column"])
                    for r in rows if not r["promotion_code"])
    clashes = sorted(p for p, c in pairs.items() if c > 1)
    print(f"duplicate column names within a table: {clashes}")
    problems += bool(clashes)
    left = [r["source_field"] for r in rows if r["destination_table"] in ("TO DECIDE", "UNASSIGNED")]
    print(f"fields still marked TO DECIDE or UNASSIGNED: {left}")
    problems += bool(left)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    print("\nfields per destination table:")
    for t, c in sorted(Counter(r["destination_table"] for r in rows).items()):
        print(f"  {t}: {c}")
    print(f"\nwrote {len(rows)} rows to {args.out}; problems found: {problems}")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
