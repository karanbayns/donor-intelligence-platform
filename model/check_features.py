"""Check the model features, and describe them in docs/model_features.md (M3-01).

Run from the repository root, with the database running:

    uv run --env-file .env python -m model.check_features

Reads the learning and validation donors as agent_reader, builds the features with
model/features.py, and checks them: one row per donor and no entered donors, exactly the
planned columns and no target, every month feature at least 1 where present (the leakage
rule), the expected parts of domain and rfa_2, and the flags. Then writes
docs/model_features.md, a generated description of each feature with its share of missing
values in the learning sample. Prints counts and PASS or FAIL only, never donor records.
Exits with 1 if a check fails, and does not write the description in that case.
"""

import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from agent.db import connect
from model.features import (FEATURE_NAMES, FEATURES, MONTH_FEATURES, as_category_text,
                            build_features, load_donors, names_of_kind)

EXPECTED_ROWS = {"learning": 95_412, "validation": 96_367}
HIGHEST_FILE_KEY = 191_779
DOCS_PATH = Path("docs/model_features.md")
LOAD_TIMEOUT_SECONDS = 300
results: list[tuple[str, bool, str]] = []


def record(name: str, passed: bool, detail: str = "") -> None:
    results.append((name, passed, detail))


def main() -> int:
    connection = connect(query_timeout_seconds=LOAD_TIMEOUT_SECONDS)
    try:
        raw = load_donors(connection)
    finally:
        connection.close()
    features = build_features(raw)
    sample = raw.set_index(raw["controln"].astype("int64"))["sample"]

    # 1. One row per donor, from the files only.
    counts = sample.value_counts().to_dict()
    record("One row per donor in each sample",
           counts == EXPECTED_ROWS and features.index.is_unique and len(features) == sum(EXPECTED_ROWS.values()),
           ", ".join(f"{name} {counts.get(name, 0):,}" for name in EXPECTED_ROWS))
    record("No entered donors", features.index.max() <= HIGHEST_FILE_KEY,
           f"highest key {features.index.max():,}")

    # 2. Exactly the planned columns, and no target.
    record("The columns are exactly the planned features", list(features.columns) == list(FEATURE_NAMES),
           f"{features.shape[1]} features")
    record("No target column", not {"target_b", "target_d"} & set(features.columns))
    numeric = names_of_kind("numeric") + names_of_kind("flag")
    record("Numeric and flag features are numbers",
           all(pd.api.types.is_numeric_dtype(features[name]) for name in numeric))

    # 3. The leakage rule: every date is before the 97NK mailing month.
    too_recent = {name: int((features[name] < 1).sum()) for name in MONTH_FEATURES}
    record("Every month feature is at least 1 where present", not any(too_recent.values()),
           ", ".join(f"{name} {count}" for name, count in too_recent.items() if count))

    # 4. domain and rfa_2 split into the expected parts.
    urbanicity, ses = features["domain_urbanicity"], features["domain_ses"]
    record("domain splits into urbanicity C, R, S, T, or U and status 1 to 4",
           set(urbanicity.dropna()) <= set("CRSTU") and set(ses.dropna()) <= set("1234")
           and urbanicity.isna().equals(ses.isna()),
           f"{int(urbanicity.isna().sum()):,} donors without a domain")
    rfa = as_category_text(raw["rfa_2"])
    recency = set(rfa.dropna().str[0])
    record("Every rfa_2 value has 3 characters", bool(rfa.notna().all() and (rfa.str.len() == 3).all()))
    record("The recency part of rfa_2 has a single value, so it is not a feature",
           len(recency) == 1, f"values: {', '.join(sorted(recency))}")
    record("rfa_2 splits into frequency 1 to 4 and an amount letter",
           set(features["rfa_2_frequency"]) <= set("1234")
           and all(len(value) == 1 and value.isalpha() for value in features["rfa_2_amount"]))

    # 5. The flags.
    zero = features["min_gift_amount"] == 0
    record("The zero flag marks exactly the donors whose min_gift_amount is 0",
           features["min_gift_amount_is_zero"].astype(bool).equals(zero), f"{int(zero.sum()):,} donors")
    record("Every flag is 0 or 1",
           all(set(features[name].unique()) <= {0, 1} for name in names_of_kind("flag")))
    record("mailcode is OK or B for every donor",
           set(features["mailcode"].dropna()) <= {"OK", "B"} and features["mailcode"].notna().all())

    failed = 0
    for name, passed, detail in results:
        failed += not passed
        print(f"{'PASS' if passed else 'FAIL'} {name}" + (f" ({detail})" if detail else ""))
    if failed:
        print(f"{failed} check(s) failed. {DOCS_PATH} was not written.", file=sys.stderr)
        return 1
    write_description(features[sample == "learning"])
    print(f"All feature checks passed. Wrote {DOCS_PATH} ({len(FEATURES)} features).")
    return 0


def write_description(learning: pd.DataFrame) -> None:
    run_time = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    kinds = {kind: len(names_of_kind(kind)) for kind in ("numeric", "flag", "categorical")}
    lines = [
        "# Model features",
        "",
        f"Generated by `model/check_features.py` on {run_time}; do not edit by hand. The features "
        "are built by `model/features.py` from `mart.donor_profile` and `mart.donor_rfa_asof`, "
        "and the decisions behind them are D9 in `docs/decisions.md`.",
        "",
        f"{len(FEATURES)} features: {kinds['numeric']} numeric, {kinds['flag']} flags, and "
        f"{kinds['categorical']} categorical. Missing values, rare categories, and encoding are "
        "handled inside the model pipeline, which is fitted on the learning sample. The last "
        f"column is the share of the {len(learning):,} learning donors for whom the feature is missing.",
        "",
        "| Feature | Kind | Source column | Description | Missing (learning) |",
        "|---|---|---|---|---|",
    ]
    for feature in FEATURES:
        missing = learning[feature.name].isna().mean() * 100
        lines.append(f"| `{feature.name}` | {feature.kind} | `{feature.source}` | "
                     f"{feature.description} | {missing:.1f}% |")
    DOCS_PATH.parent.mkdir(parents=True, exist_ok=True)
    DOCS_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
