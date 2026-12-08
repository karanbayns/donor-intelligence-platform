#!/usr/bin/env python3
"""Generate the core schema SQL with data types chosen from the data (M1-06; M2).

Usage: uv run scripts/generate_core_sql.py [--raw data/raw] [--mapping docs/field_mapping.csv]

Columns and tables come from docs/field_mapping.csv (M1-04). Every value of
every mapped field is read from all three raw files, and each column's type is
chosen by the rules below. The script writes docs/core_types.csv and three SQL
files in sql/core/. It prints counts only, never record-level values.

Type rules, applied to non-blank values after trimming spaces (the M1-07 load
must trim values the same way):
  date     the column is a YYMM field (its core name ends in _date), stored as
           the first day of the month; every value must be digits only
  text     any value is not a number, or any whole number longer than one
           character starts with 0 (a code such as 001002)
  integer  every value is a whole number; tinyint, smallint, int, or bigint
           is chosen from the smallest and largest values
  decimal  every value is a number and at least one has a decimal point;
           precision and scale come from the observed digits

M2: core.donor also holds donors added through the agent (docs/decisions.md, D7). Their
sample is 'entered', and their keys come from the sequence core.entered_donor_key, which
starts at ENTERED_KEY_START. ck_donor_key_range keeps the two key ranges apart: keys up
to the largest key in the raw files belong to file donors only, and keys from
ENTERED_KEY_START belong to entered donors only.
"""
import argparse
import csv
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

csv.field_size_limit(sys.maxsize)
DATABASE = "donor_intelligence"
FILES = {"cup98LRN.txt": "learning", "cup98VAL.txt": "validation", "valtargt.txt": "validation targets"}
INT = re.compile(r"-?\d+")
DEC = re.compile(r"-?(\d*)\.(\d*)")
LEADING_ZERO = re.compile(r"-?0\d+")

# Tables in creation order (a table is created after the tables it refers to).
TABLES = ["load_log", "donor", "promotion", "donor_neighbourhood", "donor_lifestyle",
          "donor_summary", "donor_target", "donor_promotion", "gift"]
PER_DONOR = ["donor_neighbourhood", "donor_lifestyle", "donor_summary", "donor_target"]
LONG = ["donor_promotion", "gift"]
# First key for donors added through the agent (M2, D7); must exceed every key in the files.
ENTERED_KEY_START = 200001


class Stats:
    def __init__(self):
        self.n = 0
        self.not_number = 0
        self.leading_zero = 0
        self.decimals = 0
        self.max_len = 0
        self.int_digits = 0
        self.scale = 0
        self.lo = None
        self.hi = None

    def add(self, v):
        self.n += 1
        self.max_len = max(self.max_len, len(v))
        if INT.fullmatch(v):
            if LEADING_ZERO.fullmatch(v):
                self.leading_zero += 1
            x = int(v)
            self.lo = x if self.lo is None else min(self.lo, x)
            self.hi = x if self.hi is None else max(self.hi, x)
            self.int_digits = max(self.int_digits, len(v.lstrip("-")))
            return
        m = DEC.fullmatch(v)
        if m and (m.group(1) or m.group(2)):
            self.decimals += 1
            self.int_digits = max(self.int_digits, len(m.group(1)) or 1)
            self.scale = max(self.scale, len(m.group(2)))
            return
        self.not_number += 1

    def merge(self, other):
        for k in ("n", "not_number", "leading_zero", "decimals"):
            setattr(self, k, getattr(self, k) + getattr(other, k))
        for k in ("max_len", "int_digits", "scale"):
            setattr(self, k, max(getattr(self, k), getattr(other, k)))
        if other.lo is not None:
            self.lo = other.lo if self.lo is None else min(self.lo, other.lo)
            self.hi = other.hi if self.hi is None else max(self.hi, other.hi)


def int_type(lo, hi):
    if lo >= 0 and hi <= 255:
        return "tinyint"
    if lo >= -32768 and hi <= 32767:
        return "smallint"
    if lo >= -2**31 and hi <= 2**31 - 1:
        return "int"
    return "bigint"


def choose(column, s):
    """Return (sql_type, rule) for a column from its merged statistics."""
    if column.endswith("_date"):
        if s.not_number or s.decimals or (s.n and (s.lo < 0 or s.hi > 9999)):
            return "date", "PROBLEM: date value that is not a whole number from 0 to 9999"
        return "date", "date: YYMM field"
    if s.n == 0:
        return "varchar(1)", "text: no non-blank values observed"
    if s.not_number:
        return f"varchar({s.max_len})", "text: values that are not numbers"
    if s.leading_zero:
        return f"varchar({s.max_len})", "text: whole numbers with a leading zero"
    if s.decimals:
        p = s.int_digits + s.scale
        if p > 38:
            return f"varchar({s.max_len})", "PROBLEM: decimal precision above 38"
        return f"decimal({p},{s.scale})", "decimal"
    return int_type(s.lo, s.hi), "integer"


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--raw", type=Path, default=Path("data/raw"))
    ap.add_argument("--mapping", type=Path, default=Path("docs/field_mapping.csv"))
    ap.add_argument("--types", type=Path, default=Path("docs/core_types.csv"))
    ap.add_argument("--out", type=Path, default=Path("sql/core"))
    args = ap.parse_args()

    mapping = [r for r in csv.DictReader(open(args.mapping, newline="", encoding="utf-8"))
               if r["destination_table"] not in ("not loaded to core",)]
    unknown = sorted({r["destination_table"] for r in mapping} - set(TABLES))
    if unknown:
        raise SystemExit(f"Stopping: tables in the mapping that this script does not know: {unknown}")
    fields = {r["source_field"] for r in mapping}

    stats = defaultdict(Stats)
    problems = 0
    for name, role in FILES.items():
        rows = ragged = 0
        with open(args.raw / name, newline="", encoding="utf-8-sig", errors="replace") as f:
            reader = csv.reader(f)
            header = next(reader)
            use = [(i, c) for i, c in enumerate(header) if c in fields]
            for row in reader:
                if not row:
                    continue
                rows += 1
                if len(row) != len(header):
                    ragged += 1
                    continue
                for i, c in use:
                    v = row[i].strip()
                    if v:
                        stats[c].add(v)
        print(f"read {rows} rows from {name} ({role}); {len(use)} mapped fields; "
              f"rows with another field count: {ragged}")
        problems += bool(ragged)

    # Merge statistics per destination column (wide fields share one column).
    columns = defaultdict(lambda: {"stats": Stats(), "sources": []})
    for r in mapping:
        col = columns[(r["destination_table"], r["destination_column"])]
        col["stats"].merge(stats[r["source_field"]])
        col["sources"].append(r["source_field"])

    types = {}
    for (table, column), col in columns.items():
        sql_type, rule = choose(column, col["stats"])
        if rule.startswith("PROBLEM"):
            problems += 1
            print(f"{rule}: {table}.{column}")
        types[(table, column)] = (sql_type, rule)
    numeric = ("tinyint", "smallint", "int", "bigint", "decimal")
    for t, c in [("donor_target", "target_b"), ("donor_target", "target_d"), ("gift", "gift_amount")]:
        if (t, c) in types and not types[(t, c)][0].startswith(numeric):
            problems += 1
            print(f"PROBLEM: {t}.{c} has a CHECK constraint but was typed {types[(t, c)][0]}")
    key_type = types[("donor", "controln")][0]
    if key_type not in ("tinyint", "smallint", "int", "bigint"):
        problems += 1
        print(f"PROBLEM: controln is not a whole number type ({key_type})")
    # Largest donor key in the raw files, which bounds the file donors' key range (M2).
    max_file_key = columns[("donor", "controln")]["stats"].hi
    if max_file_key is None or max_file_key >= ENTERED_KEY_START:
        problems += 1
        print(f"PROBLEM: the largest file key ({max_file_key}) is not below {ENTERED_KEY_START}")
    elif key_type in ("tinyint", "smallint"):
        problems += 1
        print(f"PROBLEM: controln was typed {key_type}, which cannot hold {ENTERED_KEY_START}")

    # Columns that the design adds (docs/erd.md), with their reasons.
    design = defaultdict(list)
    design["donor"].append(("sample", "varchar(10)", "NOT NULL", "design: source file of the record"))
    for t in PER_DONOR + LONG:
        design[t].append(("controln", key_type, "NOT NULL", "design: donor key"))
    for t in LONG:
        design[t].append(("promotion_code", "char(4)", "NOT NULL", "design: promotion key"))
    design["promotion"] += [
        ("promotion_code", "char(4)", "NOT NULL", "design: from the dictionary's code list"),
        ("field_suffix", "tinyint", "NOT NULL", "design: field suffix, 2 to 24"),
        ("promotion_year", "smallint", "NOT NULL", "design: from the first two characters of the code"),
        ("promotion_type", "char(2)", "NOT NULL", "design: last two characters of the code"),
        ("promotion_type_description", "varchar(200)", "NULL", "design: from the dictionary"),
    ]
    design["load_log"] += [
        ("load_id", "int IDENTITY(1,1)", "NOT NULL", "design: load record key"),
        ("table_name", "varchar(128)", "NOT NULL", "design"),
        ("source_file", "varchar(260)", "NULL", "design"),
        ("row_count", "int", "NOT NULL", "design"),
        ("loaded_at", "datetime2(0)", "NOT NULL", "design"),
    ]

    # Assemble the column list for every table: design key columns first.
    table_cols = {t: [] for t in TABLES}
    for t in TABLES:
        for name, sql_type, null, rule in design[t]:
            table_cols[t].append((name, sql_type, null, rule, ""))
    for (table, column), col in columns.items():
        if any(c[0] == column for c in table_cols[table]):
            problems += 1
            print(f"PROBLEM: mapped column {table}.{column} has the same name as a design column")
            continue
        sql_type, rule = types[(table, column)]
        # Keys, the dates that define a row in the long tables, and the targets
        # (a donor_target row exists only for a donor with a known target).
        not_null = (column == "controln" or (table in LONG and column in ("mail_date", "gift_date"))
                    or table == "donor_target")
        srcs = col["sources"]
        src = srcs[0] if len(srcs) == 1 else f"{srcs[0]} to {srcs[-1]} ({len(srcs)} fields)"
        entry = (column, sql_type, "NOT NULL" if not_null else "NULL", rule, src)
        if table == "donor" and column == "controln":
            table_cols[table].insert(0, entry)  # key first, for readability
        else:
            table_cols[table].append(entry)

    if problems:
        print(f"\nproblems found: {problems}. No files were written. Paste this output for review.")
        sys.exit(1)

    # docs/core_types.csv
    args.types.parent.mkdir(parents=True, exist_ok=True)
    with open(args.types, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["table", "column", "sql_type", "nullable", "rule", "source_fields",
                    "non_blank_values", "max_length"])
        for t in TABLES:
            for name, sql_type, null, rule, src in table_cols[t]:
                st = columns.get((t, name), {}).get("stats") if (t, name) in columns else None
                w.writerow([t, name, sql_type, null, rule, src,
                            st.n if st else "", st.max_len if st else ""])

    # SQL
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    head = f"-- Generated by scripts/generate_core_sql.py. Do not edit by hand.\nUSE [{DATABASE}];\nGO\n"
    (out / "01_create_schemas.sql").write_text(
        head + "IF SCHEMA_ID(N'core') IS NULL EXEC(N'CREATE SCHEMA [core]');\nGO\n"
        "IF SCHEMA_ID(N'mart') IS NULL EXEC(N'CREATE SCHEMA [mart]');\nGO\n")

    constraints = {
        "load_log": ["CONSTRAINT [pk_load_log] PRIMARY KEY ([load_id])"],
        "donor": ["CONSTRAINT [pk_donor] PRIMARY KEY ([controln])",
                  "CONSTRAINT [ck_donor_sample] CHECK ([sample] IN ('learning', 'validation', 'entered'))",
                  f"CONSTRAINT [ck_donor_key_range] CHECK (([sample] = 'entered' AND [controln] >= {ENTERED_KEY_START}) "
                  f"OR ([sample] <> 'entered' AND [controln] <= {max_file_key}))"],
        "promotion": ["CONSTRAINT [pk_promotion] PRIMARY KEY ([promotion_code])",
                      "CONSTRAINT [uq_promotion_field_suffix] UNIQUE ([field_suffix])"],
        "donor_promotion": ["CONSTRAINT [pk_donor_promotion] PRIMARY KEY ([controln], [promotion_code])",
                            "CONSTRAINT [fk_donor_promotion_promotion] FOREIGN KEY ([promotion_code]) "
                            "REFERENCES [core].[promotion] ([promotion_code])"],
        "gift": ["CONSTRAINT [pk_gift] PRIMARY KEY ([controln], [promotion_code])",
                 "CONSTRAINT [fk_gift_promotion] FOREIGN KEY ([promotion_code]) "
                 "REFERENCES [core].[promotion] ([promotion_code])",
                 "CONSTRAINT [ck_gift_gift_amount] CHECK ([gift_amount] >= 0)"],
        "donor_target": ["CONSTRAINT [ck_donor_target_target_b] CHECK ([target_b] IN (0, 1))",
                         "CONSTRAINT [ck_donor_target_target_d] CHECK ([target_d] >= 0)"],
    }
    for t in PER_DONOR + LONG:
        if t in PER_DONOR:
            constraints.setdefault(t, []).insert(0, f"CONSTRAINT [pk_{t}] PRIMARY KEY ([controln])")
        constraints.setdefault(t, []).append(
            f"CONSTRAINT [fk_{t}_donor] FOREIGN KEY ([controln]) REFERENCES [core].[donor] ([controln])")
    default = {("load_log", "loaded_at"): " CONSTRAINT [df_load_log_loaded_at] DEFAULT SYSUTCDATETIME()"}

    parts = [head, "-- Drop in reverse creation order so that foreign keys do not block the drops.\n"]
    for t in reversed(TABLES):
        parts.append(f"DROP TABLE IF EXISTS [core].[{t}];\n")
    parts.append("GO\n")
    for t in TABLES:
        lines = [f"    [{c}] {ty} {nl}{default.get((t, c), '')}" for c, ty, nl, _, _ in table_cols[t]]
        lines += [f"    {c}" for c in constraints.get(t, [])]
        parts.append(f"CREATE TABLE [core].[{t}] (\n" + ",\n".join(lines) + "\n);\nGO\n")
    (out / "02_create_tables.sql").write_text("".join(parts))

    parts = [head, "-- Fails (error 50003) if a table's column count differs from the generated design.\n",
             "SET NOCOUNT ON;\nDECLARE @n int;\n"]
    for t in TABLES:
        exp = len(table_cols[t])
        parts.append(
            f"SELECT @n = COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA = 'core' AND TABLE_NAME = '{t}';\n"
            f"PRINT CONCAT('core.{t}: ', @n, ' columns (expected {exp})');\n"
            f"IF @n <> {exp} THROW 50003, 'Column count for core.{t} differs from the design.', 1;\n")
    parts.append("IF SCHEMA_ID(N'mart') IS NULL THROW 50004, 'Schema mart is missing.', 1;\n"
                 "PRINT 'All core schema checks passed.';\nGO\n")
    (out / "03_check.sql").write_text("".join(parts))

    # Summary
    print("\ncolumns per table (mapped + design):")
    for t in TABLES:
        mapped = sum(1 for c in table_cols[t] if c[4])
        print(f"  {t}: {len(table_cols[t])} ({mapped} mapped, {len(table_cols[t]) - mapped} design)")
    print("\ntypes chosen for mapped columns:")
    for rule, n in sorted(Counter(r for c in table_cols.values() for _, _, _, r, s in c if s).items()):
        print(f"  {rule}: {n}")
    mixed = sorted(f"{t}.{c}" for (t, c), col in columns.items()
                   if col["stats"].not_number and col["stats"].not_number < col["stats"].n / 2)
    print(f"\ntext columns where most values are numbers (review these): {mixed}")
    empty = sorted(f"{t}.{c}" for (t, c), col in columns.items() if col["stats"].n == 0)
    print(f"columns with no non-blank values: {empty}")
    print(f"\nproblems found: 0. Wrote {args.types} and 3 SQL files to {out}")


if __name__ == "__main__":
    main()
