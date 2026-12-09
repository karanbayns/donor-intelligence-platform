#!/usr/bin/env python3
"""Generate the procedures that load the core tables from staging (M1-07).

Usage: uv run scripts/generate_load_sql.py [--raw data/raw]

Reads docs/field_mapping.csv, docs/core_types.csv, the data dictionary, and
the three raw files, and writes three SQL files to sql/load/:

  01_procedures.sql  a YYMM-to-date function, one load procedure per core
                     table, and core.load_all, which empties and reloads
                     every table in foreign-key order
  02_run.sql         runs core.load_all
  03_check.sql       compares every table's row count, and every column's
                     count of non-NULL values, with counts this script
                     computes independently from the raw files

Conversion rules (docs/decisions.md):
  - Every value is trimmed, and an empty result becomes NULL, except MAILCODE,
    which keeps its source value because the dictionary defines a space as
    "Address is OK".
  - A NUL character (byte 0) is removed before trimming, in the columns where
    the raw files contain one (GEOCODE2), so a value consisting only of NUL
    becomes NULL. The script finds these columns itself and reports them.
  - Numbers are converted with TRY_CAST to the type in docs/core_types.csv.
    A value that fails to convert would become NULL, and the column check in
    03_check.sql would then fail, so no value is lost silently.
  - YYMM values become the first day of the month, with years read as 19YY.
    A value of 0, or a month outside 01 to 12, becomes NULL.
  - donor_promotion has one row per non-blank ADATE_n, and gift has one row
    per non-blank RDATE_n.
core.load_all empties the tables first and then calls each load procedure in
its own transaction. If one procedure fails, the tables loaded before it keep
their new rows and the rest stay empty; rerunning core.load_all after fixing
the cause rebuilds every table from staging.
The script prints counts only, never record-level values.
"""
import argparse
import csv
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

csv.field_size_limit(sys.maxsize)
DATABASE = "donor_intelligence"
KEEP_RAW = {"MAILCODE"}
SOURCES = {"learning": ("stg.learning", "cup98LRN.txt"),
           "validation": ("stg.validation", "cup98VAL.txt")}
PER_DONOR = ["donor", "donor_neighbourhood", "donor_lifestyle", "donor_summary"]
# Short descriptions of the promotion types, written for this project from
# the dictionary's list of promotion types.
TYPE_DESCRIPTIONS = {
    "LL": "Labels only", "WL": "Labels only",
    "CC": "Calendar with stickers, no labels",
    "FS": "Blank card that folds into thirds, with labels",
    "NK": "Blank card with labels", "SK": "Blank card with labels",
    "TK": "Card printed with thank you, with labels",
    "GK": "Assorted greeting cards, with labels",
    "XK": "Christmas cards, with labels",
    "X1": "Labels and a notepad", "G1": "Labels and a notepad",
}


def yymm_to_date_ok(v):
    """Python version of core.yymm_to_date, used to compute expected counts."""
    try:
        n = int(v)
    except ValueError:
        return False
    return 0 < n <= 9999 and 1 <= n % 100 <= 12


def read_promotions(path):
    codes = {}
    for line in open(path, encoding="utf-8", errors="replace"):
        m = re.search(r"'(\d\d[A-Z0-9]{2})'\s*==>\s*xxxx_(\d+)", line)
        if m:
            codes[int(m.group(2))] = m.group(1)
    return codes


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--raw", type=Path, default=Path("data/raw"))
    ap.add_argument("--mapping", type=Path, default=Path("docs/field_mapping.csv"))
    ap.add_argument("--types", type=Path, default=Path("docs/core_types.csv"))
    ap.add_argument("--out", type=Path, default=Path("sql/load"))
    args = ap.parse_args()
    problems = 0

    mapping = [r for r in csv.DictReader(open(args.mapping, newline="", encoding="utf-8"))
               if r["destination_table"] != "not loaded to core"]
    types = {(r["table"], r["column"]): r["sql_type"]
             for r in csv.DictReader(open(args.types, newline="", encoding="utf-8"))}
    codes = read_promotions(args.raw / "docs" / "cup98dic.txt")
    print(f"promotion codes in the dictionary: {len(codes)}")
    unknown_types = sorted({c[2:] for c in codes.values()} - set(TYPE_DESCRIPTIONS))
    if len(codes) != 23 or unknown_types:
        print(f"PROBLEM: expected 23 codes with known types; unknown types: {unknown_types}")
        problems += 1

    # Columns per table: (core column, source field, sql type)
    cols = defaultdict(list)
    wide = defaultdict(dict)  # table -> suffix -> {core column: source field}
    for r in mapping:
        t, c, f = r["destination_table"], r["destination_column"], r["source_field"]
        m = re.fullmatch(r"[A-Z]+_(\d+)", f)
        if t in ("donor_promotion", "gift") and m:
            wide[t].setdefault(int(m.group(1)), {})[c] = f
        else:
            cols[t].append((c, f, types[(t, c)]))

    nul_fields = set()  # filled while reading the raw files, before any SQL is written

    def conv(expr, field, sql_type):
        if field in KEEP_RAW:
            return expr
        if field in nul_fields:
            # A binary collation is needed for REPLACE to find CHAR(0) reliably.
            expr = f"REPLACE({expr} COLLATE Latin1_General_BIN, CHAR(0), '')"
        if sql_type == "date":
            return f"core.yymm_to_date({expr})"
        if sql_type.startswith("varchar"):
            return f"NULLIF(TRIM({expr}), '')"
        return f"TRY_CAST(NULLIF(TRIM({expr}), '') AS {sql_type})"

    def blank(v):
        # SQL Server's TRIM removes spaces only, so the Python check does the same,
        # after removing NUL characters as the generated SQL does.
        return v.replace("\x00", "").strip(" ") == ""

    # Expected counts, computed independently in Python from the raw files.
    expected = Counter()        # (table, column) -> non-NULL values expected
    rows = Counter()            # table -> rows expected
    deliberate = Counter()      # (table, column) -> non-blank values deliberately made NULL
    nul_values = Counter()      # (table, column) -> values containing a NUL character
    for role, (_, fname) in SOURCES.items():
        with open(args.raw / fname, newline="", encoding="utf-8-sig", errors="replace") as fh:
            for row in csv.DictReader(fh):
                for t in PER_DONOR:
                    rows[t] += 1
                    for c, f, ty in cols[t]:
                        v = row[f]
                        if "\x00" in v:
                            nul_fields.add(f)
                            nul_values[(t, c)] += 1
                        if f in KEEP_RAW:
                            ok = v != ""
                        elif ty == "date":
                            ok = not blank(v) and yymm_to_date_ok(v.replace("\x00", "").strip(" "))
                            if not blank(v) and not ok:
                                deliberate[(t, c)] += 1
                        else:
                            ok = not blank(v)
                        expected[(t, c)] += ok
                expected[("donor", "sample")] += 1
                if role == "learning":
                    rows["donor_target"] += 1
                    for c, f, ty in cols["donor_target"]:
                        expected[("donor_target", c)] += not blank(row[f])
                for t in ("donor_promotion", "gift"):
                    for suffix, fields in wide[t].items():
                        date_field = fields["mail_date" if t == "donor_promotion" else "gift_date"]
                        if blank(row[date_field]):
                            continue
                        rows[t] += 1
                        for c, f in fields.items():
                            expected[(t, c)] += not blank(row[f])
    with open(args.raw / "valtargt.txt", newline="", encoding="utf-8-sig", errors="replace") as fh:
        for row in csv.DictReader(fh):
            rows["donor_target"] += 1
            for c, f, ty in cols["donor_target"]:
                expected[("donor_target", c)] += not blank(row[f])
    rows["promotion"] = len(codes)
    for t in PER_DONOR + ["donor_target", "donor_promotion", "gift"]:
        if t != "donor":
            expected[(t, "controln")] = rows[t]
    for t in ("donor_promotion", "gift"):
        expected[(t, "promotion_code")] = rows[t]

    # SQL
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    head = f"-- Generated by scripts/generate_load_sql.py. Do not edit by hand.\nUSE [{DATABASE}];\nGO\n"
    p = [head,
         "CREATE OR ALTER FUNCTION core.yymm_to_date (@value varchar(12))\nRETURNS date\nAS\nBEGIN\n"
         "    -- YYMM text to the first day of the month, years read as 19YY.\n"
         "    -- 0, non-numbers, and months outside 01 to 12 return NULL (docs/decisions.md).\n"
         "    DECLARE @n int = TRY_CAST(NULLIF(TRIM(@value), '') AS int);\n"
         "    RETURN CASE WHEN @n IS NULL OR @n <= 0 OR @n > 9999 OR @n % 100 NOT BETWEEN 1 AND 12 THEN NULL\n"
         "                ELSE DATEFROMPARTS(1900 + @n / 100, @n % 100, 1) END;\nEND;\nGO\n"]

    def procedure(table, source_desc, body):
        return (f"CREATE OR ALTER PROCEDURE core.load_{table}\nAS\nBEGIN\n    SET NOCOUNT ON;\n"
                f"    SET XACT_ABORT ON;\n    BEGIN TRY\n        BEGIN TRANSACTION;\n{body}"
                f"        DECLARE @n int = @@ROWCOUNT;\n"
                f"        INSERT INTO core.load_log (table_name, source_file, row_count)\n"
                f"        VALUES ('core.{table}', '{source_desc}', @n);\n"
                f"        COMMIT TRANSACTION;\n    END TRY\n    BEGIN CATCH\n"
                f"        IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;\n        THROW;\n    END CATCH\nEND;\nGO\n")

    # promotion
    values = ",\n".join(
        f"            ('{code}', {suffix}, {1900 + int(code[:2])}, '{code[2:]}', '{TYPE_DESCRIPTIONS[code[2:]]}')"
        for suffix, code in sorted(codes.items()))
    p.append(procedure("promotion", "data dictionary",
        "        INSERT INTO core.promotion (promotion_code, field_suffix, promotion_year, promotion_type, promotion_type_description)\n"
        f"        VALUES\n{values};\n"))

    # per-donor tables
    for t in PER_DONOR:
        target_cols = ([("controln", "CONTROLN", types[("donor", "controln")])] if t != "donor" else []) + cols[t]
        names = [c for c, _, _ in target_cols] + (["sample"] if t == "donor" else [])
        selects = []
        for role, (stg, _) in SOURCES.items():
            exprs = [conv(f"s.[{f}]", f, ty) for _, f, ty in target_cols]
            if t == "donor":
                exprs.append(f"'{role}'")
            selects.append("        SELECT " + ",\n               ".join(exprs) + f"\n        FROM {stg} AS s")
        body = (f"        INSERT INTO core.{t} (" + ", ".join(f"[{n}]" for n in names) + ")\n"
                + "\n        UNION ALL\n".join(selects) + ";\n")
        p.append(procedure(t, "stg.learning, stg.validation", body))

    # donor_target
    tc = cols["donor_target"]
    key = conv("s.[CONTROLN]", "CONTROLN", types[("donor", "controln")])
    def sel(stg):
        return ("        SELECT " + ",\n               ".join([key] + [conv(f"s.[{f}]", f, ty) for _, f, ty in tc])
                + f"\n        FROM {stg} AS s")
    p.append(procedure("donor_target", "stg.learning, stg.validation_targets",
        "        INSERT INTO core.donor_target (controln, " + ", ".join(c for c, _, _ in tc) + ")\n"
        + sel("stg.learning") + "\n        UNION ALL\n" + sel("stg.validation_targets") + ";\n"))

    # donor_promotion and gift (wide to long)
    for t, date_col in (("donor_promotion", "mail_date"), ("gift", "gift_date")):
        other = [c for c in next(iter(wide[t].values())) if c != date_col][0]
        other_type = types[(t, other)]
        src_cols = sorted({f for fields in wide[t].values() for f in fields.values()})
        inner = "\n            UNION ALL\n".join(
            "            SELECT s.[CONTROLN], " + ", ".join(f"s.[{f}]" for f in src_cols) + f" FROM {stg} AS s"
            for stg, _ in SOURCES.values())
        vals = ",\n".join(
            f"            ('{codes[sfx]}', s.[{fields[date_col]}], s.[{fields[other]}])"
            for sfx, fields in sorted(wide[t].items()))
        body = (f"        INSERT INTO core.{t} (controln, promotion_code, {date_col}, {other})\n"
                f"        SELECT {conv('s.[CONTROLN]', 'CONTROLN', types[('donor', 'controln')])}, v.promotion_code,\n"
                f"               {conv('v.date_value', '', 'date')}, {conv('v.other_value', '', other_type)}\n"
                f"        FROM (\n{inner}\n        ) AS s\n        CROSS APPLY (VALUES\n{vals}\n"
                f"        ) AS v (promotion_code, date_value, other_value)\n"
                f"        WHERE NULLIF(TRIM(v.date_value), '') IS NOT NULL;\n")
        p.append(procedure(t, "stg.learning, stg.validation", body))

    order = ["promotion", "donor", "donor_neighbourhood", "donor_lifestyle", "donor_summary",
             "donor_target", "donor_promotion", "gift"]
    p.append("CREATE OR ALTER PROCEDURE core.load_all\nAS\nBEGIN\n    SET NOCOUNT ON;\n"
             "    -- Empty the tables that refer to others first, so foreign keys never block the deletes.\n"
             + "".join(f"    TRUNCATE TABLE core.{t};\n" for t in reversed(order) if t not in ("donor", "promotion"))
             + "    DELETE FROM core.donor;\n    DELETE FROM core.promotion;\n"
             "    -- Load parents before the tables that refer to them.\n"
             + "".join(f"    EXEC core.load_{t};\n" for t in order) + "END;\nGO\n")
    (out / "01_procedures.sql").write_text("".join(p))
    (out / "02_run.sql").write_text(head + "EXEC core.load_all;\nGO\n")

    # Checks
    c = [head, "-- Fails (error 50005 or 50006) if any count differs from the counts computed from the raw files.\n",
         "SET NOCOUNT ON;\n",
         "CREATE TABLE #expected (table_name sysname, column_name sysname, expected int);\n",
         "CREATE TABLE #actual (table_name sysname, column_name sysname, actual int);\n"]
    exp_rows = [(t, "*", n) for t, n in rows.items()] + [(t, col, n) for (t, col), n in expected.items()]
    for i in range(0, len(exp_rows), 500):
        chunk = exp_rows[i:i + 500]
        c.append("INSERT INTO #expected VALUES\n" + ",\n".join(f"    ('{t}', '{col}', {n})" for t, col, n in chunk) + ";\n")
    for t in order:
        tcols = [col for (tt, col) in expected if tt == t]
        sel = ", ".join(["COUNT(*) AS [*]"] + [f"COUNT([{col}]) AS [{col}]" for col in tcols])
        unp = ", ".join(["('*', x.[*])"] + [f"('{col}', x.[{col}])" for col in tcols])
        c.append(f"INSERT INTO #actual SELECT '{t}', v.c, v.n FROM (SELECT {sel} FROM core.{t}) AS x\n"
                 f"CROSS APPLY (VALUES {unp}) AS v (c, n);\n")
    c.append("SELECT e.table_name, e.column_name, e.expected, a.actual\nINTO #mismatch\n"
             "FROM #expected AS e LEFT JOIN #actual AS a\n"
             "  ON a.table_name = e.table_name AND a.column_name = e.column_name\n"
             "WHERE a.actual IS NULL OR a.actual <> e.expected;\n"
             "SELECT table_name, column_name AS rows_or_column, actual AS row_count FROM #actual WHERE column_name = '*' ORDER BY table_name;\n"
             "-- PRINT does not accept subqueries, so the counts go into variables first.\n"
             "DECLARE @m int = (SELECT COUNT(*) FROM #mismatch);\n"
             "DECLARE @e int = (SELECT COUNT(*) FROM #expected);\n"
             "PRINT CONCAT('table and column counts checked: ', @e, '; mismatches: ', @m);\n"
             "IF @m > 0 BEGIN SELECT * FROM #mismatch ORDER BY table_name, column_name;\n"
             "    THROW 50005, 'Loaded counts differ from the counts computed from the raw files.', 1; END;\n"
             "-- The latest load_log row for each table must record the table's current row count.\n"
             "DECLARE @bad int;\n"
             "WITH latest AS (SELECT table_name, row_count,\n"
             "    ROW_NUMBER() OVER (PARTITION BY table_name ORDER BY load_id DESC) AS rn FROM core.load_log)\n"
             "SELECT @bad = COUNT(*) FROM #actual AS a\n"
             "LEFT JOIN latest AS l ON l.table_name = CONCAT('core.', a.table_name) AND l.rn = 1\n"
             "WHERE a.column_name = '*' AND (l.row_count IS NULL OR l.row_count <> a.actual);\n"
             "IF @bad > 0 THROW 50006, 'load_log does not record the loaded row count for every table.', 1;\n"
             "PRINT 'All core load checks passed.';\nGO\n")
    (out / "03_check.sql").write_text("".join(c))

    print("\nexpected rows per table:")
    for t in order:
        print(f"  core.{t}: {rows[t]}")
    print("\nnon-blank values deliberately stored as NULL (invalid dates):")
    for (t, col), n in sorted(deliberate.items()):
        print(f"  {t}.{col}: {n}")
    print("\nvalues containing a NUL character (removed; a value of only NUL becomes NULL):")
    for (t, col), n in sorted(nul_values.items()):
        print(f"  {t}.{col}: {n}")
    if not nul_values:
        print("  none")
    print(f"\ncolumn checks generated: {len(expected)}")
    if problems:
        print(f"\nproblems found: {problems}. Paste this output for review.")
        sys.exit(1)
    print(f"problems found: 0. Wrote 3 SQL files to {out}")


if __name__ == "__main__":
    main()
