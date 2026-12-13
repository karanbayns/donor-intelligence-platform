"""Evaluate the propensity models once on the test set (M3-01).

The KDD Cup 1998 validation sample (96,367 donors) is this project's test set. Run from the
repository root, with the database running:

    uv run --env-file .env python -m model.evaluate --model all
    uv run --env-file .env python -m model.evaluate --verify

The work is split in two stages, because the saved LightGBM model and the saved neural
network cannot be loaded into one process on macOS (docs/decisions.md, D10):

1. Score, in one process per model: read the test donors' features as agent_reader, load
   the saved model after checking its feature list, and write each donor's predicted
   probability to models/test_predictions_<model>.csv (keys and scores only), with the
   model version in models/test_predictions_<model>.json. If predictions already exist
   for the same model version, they are reused; if they exist for a different version,
   the script stops rather than overwrite the record.
2. Report, in one process without any model library: compute the metrics of
   docs/decisions.md, D11, with 95% bootstrap intervals, the segment tables, and three
   charts, and write docs/model_evaluation.md and docs/figures/*.png.

--verify scores the test set again with each saved model, and checks that the predictions
are identical to the recorded ones. It fails if no saved model is found, and if a saved
model has no recorded predictions, so that a run with nothing to check cannot pass
(docs/decisions.md, D18). Prints summary figures only, never donor records.
"""

import argparse
import hashlib
import json
import math
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

from agent.db import connect
from model.features import FEATURE_NAMES, build_features, load_donors

MODELS_DIR = Path("models")
REPORT_PATH = Path("docs/model_evaluation.md")
FIGURES_DIR = Path("docs/figures")
MODEL_KINDS = ("logistic", "lightgbm", "xgboost", "neural")
LABELS = {"logistic": "Logistic regression (baseline)", "lightgbm": "LightGBM",
          "xgboost": "XGBoost", "neural": "Deep neural network"}
EXPECTED_TEST_DONORS = 96_367
MAILING_COST = 0.68  # dollars per mailing, as in the original KDD Cup 1998 task (D11)
BOOTSTRAP_SAMPLES = 1000
BOOTSTRAP_SEED = 1998
LOAD_TIMEOUT_SECONDS = 300
AGE_BANDS = [(0, 39, "Under 40"), (40, 59, "40 to 59"), (60, 79, "60 to 79"), (80, 200, "80 and over")]
MIN_SEGMENT_RESPONDERS = 20  # below this, a segment's ROC AUC is not reported


def predictions_path(kind: str) -> Path:
    return MODELS_DIR / f"test_predictions_{kind}.csv"


def score(kind: str, verify: bool) -> int:
    """Stage 1, in its own process: score the test donors with one saved model."""
    import joblib  # loading the model imports its library, so this runs only in the child

    model_path = MODELS_DIR / f"propensity_{kind}.joblib"
    metadata = json.loads((MODELS_DIR / f"propensity_{kind}.json").read_text(encoding="utf-8"))
    record_path = predictions_path(kind).with_suffix(".json")
    if metadata["features"] != list(FEATURE_NAMES):
        print(f"FAIL {kind}: the saved model's feature list differs from model/features.py.")
        return 1
    record = json.loads(record_path.read_text(encoding="utf-8")) if record_path.exists() else None
    if record and record["model_version"] != metadata["version"] and not verify:
        print(f"Stopping: {predictions_path(kind)} holds predictions of model version "
              f"{record['model_version']}, but the saved model is version {metadata['version']}. "
              "The test set is evaluated once per model version; move the old files aside "
              "deliberately if a new version must be evaluated.")
        return 1
    if record and not verify:
        print(f"{LABELS[kind]}: predictions for version {metadata['version']} already exist; reusing them.")
        return 0

    connection = connect(query_timeout_seconds=LOAD_TIMEOUT_SECONDS)
    try:
        raw = load_donors(connection, samples=("validation",))
    finally:
        connection.close()
    features = build_features(raw)
    if len(features) != EXPECTED_TEST_DONORS:
        print(f"FAIL {kind}: expected {EXPECTED_TEST_DONORS:,} test donors, found {len(features):,}.")
        return 1
    model = joblib.load(model_path)
    scores = pd.Series(model.predict_proba(features)[:, 1], index=features.index, name="score")

    if verify:
        if record is None:
            print(f"FAIL {kind}: no recorded predictions to verify against.")
            return 1
        saved = pd.read_csv(predictions_path(kind), index_col="controln")["score"]
        same_version = record["model_version"] == metadata["version"]
        aligned = saved.reindex(scores.index)
        same_donors = len(saved) == len(scores) and not aligned.isna().any()
        identical = same_donors and np.array_equal(aligned.to_numpy(), scores.to_numpy())
        largest = float(np.nanmax(np.abs(aligned.to_numpy() - scores.to_numpy())))
        passed = same_version and identical
        print(f"{'PASS' if passed else 'FAIL'} {LABELS[kind]}: the saved model (version "
              f"{metadata['version']}) reproduces the recorded predictions"
              + ("" if passed else f" (largest difference {largest:.3g}; same version: {same_version})"))
        return 0 if passed else 1

    MODELS_DIR.mkdir(exist_ok=True)
    scores.sort_index().to_csv(predictions_path(kind), index_label="controln", float_format="%.17g")
    record = {"model": kind, "model_version": metadata["version"],
              "model_sha256": hashlib.sha256(model_path.read_bytes()).hexdigest(),
              "scored_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "test_donors": int(len(scores)), "calibrated": metadata["calibration"] is not None}
    record_path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(f"{LABELS[kind]}: scored {len(scores):,} test donors with version {metadata['version']}.")
    return 0


def run_children(kinds, verify: bool) -> list[str]:
    failed = []
    for kind in kinds:
        command = [sys.executable, "-m", "model.evaluate", "--score", kind] + (["--verify"] if verify else [])
        if subprocess.run(command).returncode != 0:
            failed.append(kind)
    return failed


# Stage 2: the report.

def top_decile_lift(target, scores) -> float:
    top = max(1, math.ceil(len(target) * 0.1))
    order = np.argsort(-scores, kind="stable")[:top]
    return float(target[order].mean() / target.mean())


def mailing(target_d, scores, threshold) -> dict:
    mailed = scores >= threshold
    count = int(mailed.sum())
    return {"mailed": count,
            "responders": int((target_d[mailed] > 0).sum()),
            "profit": float(target_d[mailed].sum() - MAILING_COST * count)}


def load_test_data():
    connection = connect(query_timeout_seconds=LOAD_TIMEOUT_SECONDS)
    try:
        cursor = connection.cursor()
        cursor.execute("SELECT t.controln, t.target_b, t.target_d, p.gender, p.age, p.state "
                       "FROM mart.training_labels AS t JOIN mart.donor_profile AS p "
                       "ON p.controln = t.controln WHERE t.sample = 'validation';")
        test = pd.DataFrame.from_records(cursor.fetchall(),
                                         columns=["controln", "target_b", "target_d", "gender", "age", "state"])
        cursor.execute("SELECT AVG(target_d) FROM mart.training_labels "
                       "WHERE sample = 'learning' AND target_b = 1;")
        average_gift = float(cursor.fetchone()[0])
    finally:
        connection.close()
    test["controln"] = test["controln"].astype("int64")
    test["target_d"] = test["target_d"].map(float)
    return test.set_index("controln").sort_index(), average_gift


def interval(values) -> tuple[float, float]:
    return float(np.percentile(values, 2.5)), float(np.percentile(values, 97.5))


def report() -> int:
    kinds = [kind for kind in MODEL_KINDS if predictions_path(kind).exists()]
    if not kinds:
        print("No predictions to report.")
        return 1
    test, average_gift = load_test_data()
    if len(test) != EXPECTED_TEST_DONORS:
        print(f"Stopping: expected {EXPECTED_TEST_DONORS:,} test donors with labels, found {len(test):,}.")
        return 1
    threshold = MAILING_COST / average_gift
    target = test["target_b"].to_numpy().astype("int64")
    target_d = test["target_d"].to_numpy()
    scores, records = {}, {}
    for kind in kinds:
        saved = pd.read_csv(predictions_path(kind), index_col="controln")["score"].sort_index()
        if not saved.index.equals(test.index):
            print(f"Stopping: the predictions of {kind} do not cover exactly the test donors.")
            return 1
        scores[kind] = saved.to_numpy()
        records[kind] = json.loads(predictions_path(kind).with_suffix(".json").read_text(encoding="utf-8"))

    results = {}
    for kind in kinds:
        s = scores[kind]
        results[kind] = {"roc_auc": roc_auc_score(target, s),
                         "average_precision": average_precision_score(target, s),
                         "top_decile_lift": top_decile_lift(target, s),
                         "brier": brier_score_loss(target, s),
                         **mailing(target_d, s, threshold)}
    everyone = mailing(target_d, np.ones(len(target)), 0.0)

    print(f"Bootstrapping {BOOTSTRAP_SAMPLES} resamples of the test donors.", flush=True)
    generator = np.random.default_rng(BOOTSTRAP_SEED)
    draws = {kind: {"roc_auc": [], "profit": []} for kind in kinds}
    for _ in range(BOOTSTRAP_SAMPLES):
        sample = generator.integers(0, len(target), len(target))
        for kind in kinds:
            draws[kind]["roc_auc"].append(roc_auc_score(target[sample], scores[kind][sample]))
            draws[kind]["profit"].append(mailing(target_d[sample], scores[kind][sample], threshold)["profit"])
    for kind in kinds:
        results[kind]["roc_auc_interval"] = interval(draws[kind]["roc_auc"])
        results[kind]["profit_interval"] = interval(draws[kind]["profit"])
        if kind != "logistic" and "logistic" in kinds:
            results[kind]["roc_auc_gain_interval"] = interval(
                np.subtract(draws[kind]["roc_auc"], draws["logistic"]["roc_auc"]))
            results[kind]["profit_gain_interval"] = interval(
                np.subtract(draws[kind]["profit"], draws["logistic"]["profit"]))

    segments = segment_tables(test, target, scores, kinds)
    draw_charts(target, target_d, scores, kinds, threshold)
    write_report(kinds, records, results, everyone, segments, average_gift, threshold, target)
    for kind in kinds:
        r = results[kind]
        print(f"{LABELS[kind]}: ROC AUC {r['roc_auc']:.4f}, top-decile lift {r['top_decile_lift']:.2f}, "
              f"net profit ${r['profit']:,.0f} ({r['mailed']:,} mailed)")
    print(f"Mailing everyone: net profit ${everyone['profit']:,.0f}. Wrote {REPORT_PATH} and {FIGURES_DIR}/.")
    return 0


def segment_tables(test, target, scores, kinds) -> dict[str, list[dict]]:
    gender = test["gender"].map(lambda value: value if value in ("F", "M") else "Other or missing")
    age = test["age"].map(lambda value: next((label for low, high, label in AGE_BANDS
                                              if value is not None and not pd.isna(value) and low <= value <= high),
                                             "Missing"))
    largest = test["state"].value_counts().index[:10]
    state = test["state"].map(lambda value: value if value in largest else "Other")
    tables = {}
    for name, groups, order in (("Gender", gender, ["F", "M", "Other or missing"]),
                                ("Age band", age, [label for _, _, label in AGE_BANDS] + ["Missing"]),
                                ("State (10 largest)", state, list(largest) + ["Other"])):
        rows = []
        for value in order:
            mask = (groups == value).to_numpy()
            if not mask.any():
                continue
            row = {"segment": value, "donors": int(mask.sum()), "responders": int(target[mask].sum())}
            for kind in kinds:
                enough = row["responders"] >= MIN_SEGMENT_RESPONDERS and row["responders"] < row["donors"]
                row[f"auc_{kind}"] = roc_auc_score(target[mask], scores[kind][mask]) if enough else None
                row[f"predicted_{kind}"] = float(scores[kind][mask].mean())
            rows.append(row)
        tables[name] = rows
    return tables


def draw_charts(target, target_d, scores, kinds, threshold) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    overall = target.mean()

    figure, axis = plt.subplots(figsize=(7, 4.5))
    for kind in kinds:
        order = np.argsort(-scores[kind], kind="stable")
        rates = [target[part].mean() * 100 for part in np.array_split(order, 10)]
        axis.plot(range(1, 11), rates, marker="o", label=LABELS[kind])
    axis.axhline(overall * 100, color="grey", linestyle="--", label="All test donors")
    axis.set(xlabel="Score decile (1 = highest scores)", ylabel="Response rate (%)",
             title="Response rate by score decile, test set", xticks=range(1, 11))
    axis.legend()
    figure.tight_layout()
    figure.savefig(FIGURES_DIR / "lift_by_decile.png", dpi=150)
    plt.close(figure)

    figure, axis = plt.subplots(figsize=(6, 5.5))
    largest = 0.0
    for kind in kinds:
        order = np.argsort(scores[kind], kind="stable")
        bins = np.array_split(order, 10)
        predicted = [scores[kind][part].mean() * 100 for part in bins]
        actual = [target[part].mean() * 100 for part in bins]
        largest = max(largest, *predicted, *actual)
        axis.plot(predicted, actual, marker="o", label=LABELS[kind])
    axis.plot([0, largest], [0, largest], color="grey", linestyle="--", label="Perfect calibration")
    axis.set(xlabel="Mean predicted response rate (%)", ylabel="Actual response rate (%)",
             title="Calibration in score deciles, test set")
    axis.legend()
    figure.tight_layout()
    figure.savefig(FIGURES_DIR / "calibration.png", dpi=150)
    plt.close(figure)

    figure, axis = plt.subplots(figsize=(7, 4.5))
    shares = np.arange(1, len(target) + 1) / len(target) * 100
    for kind in kinds:
        order = np.argsort(-scores[kind], kind="stable")
        cumulative = np.cumsum(target_d[order] - MAILING_COST)
        line = axis.plot(shares, cumulative, label=LABELS[kind])[0]
        cut = int((scores[kind] >= threshold).sum())
        if cut:
            axis.plot(shares[cut - 1], cumulative[cut - 1], marker="o", color=line.get_color())
    axis.set(xlabel="Share of test donors mailed, highest scores first (%)", ylabel="Cumulative net profit ($)",
             title="Net profit as more donors are mailed (dots: each model's mailing rule)")
    axis.legend()
    figure.tight_layout()
    figure.savefig(FIGURES_DIR / "profit_curve.png", dpi=150)
    plt.close(figure)


def dollars(amount: float) -> str:
    """A signed dollar amount, such as +$1,179 or -$68."""
    return f"{'-' if amount < 0 else '+'}${abs(amount):,.0f}"


def write_report(kinds, records, results, everyone, segments, average_gift, threshold, target) -> None:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    lines = [
        "# Evaluation of the propensity models on the test set",
        "",
        f"Generated by `model/evaluate.py` on {today}; do not edit by hand. The test set is the KDD Cup "
        f"1998 validation sample: {len(target):,} donors, of whom {int(target.sum()):,} "
        f"({target.mean():.2%}) responded to the 97NK mailing. It was not used in training or tuning. "
        "The metrics are those of `docs/decisions.md`, D11. The intervals are 95% bootstrap intervals "
        f"from {BOOTSTRAP_SAMPLES:,} resamples of the test donors.",
        "",
        "## Ranking and calibration",
        "",
        "| Model | ROC AUC (95% interval) | Average precision | Top-decile lift | Brier score | Version |",
        "|---|---|---|---|---|---|",
    ]
    for kind in kinds:
        r = results[kind]
        low, high = r["roc_auc_interval"]
        lines.append(f"| {LABELS[kind]} | {r['roc_auc']:.4f} ({low:.4f} to {high:.4f}) | "
                     f"{r['average_precision']:.4f} | {r['top_decile_lift']:.2f} | {r['brier']:.4f} | "
                     f"{records[kind]['model_version']} |")
    lines += [
        "",
        "## Net mailing profit",
        "",
        f"Each mailing costs ${MAILING_COST:.2f}. A donor is mailed when the predicted probability times "
        f"${average_gift:.2f}, the average gift of responders in the learning sample, is at least "
        f"${MAILING_COST:.2f}: a probability of at least {threshold:.2%}. The profit is the actual gifts "
        "of the mailed donors minus the cost of mailing them.",
        "",
        "| Model | Donors mailed | Responders among them | Response rate | Net profit (95% interval) |",
        "|---|---|---|---|---|",
    ]
    for kind in kinds:
        r = results[kind]
        low, high = r["profit_interval"]
        rate = r["responders"] / r["mailed"] if r["mailed"] else 0.0
        lines.append(f"| {LABELS[kind]} | {r['mailed']:,} | {r['responders']:,} | {rate:.2%} | "
                     f"${r['profit']:,.0f} (${low:,.0f} to ${high:,.0f}) |")
    lines.append(f"| Mailing every test donor | {everyone['mailed']:,} | {everyone['responders']:,} | "
                 f"{everyone['responders'] / everyone['mailed']:.2%} | ${everyone['profit']:,.0f} |")
    if any("roc_auc_gain_interval" in results[kind] for kind in kinds):
        lines += ["", "## Difference from the baseline", "",
                  "Paired over the same bootstrap resamples. An interval that excludes 0 indicates a real difference.",
                  "", "| Model | ROC AUC gain (95% interval) | Profit gain (95% interval) |", "|---|---|---|"]
        for kind in kinds:
            r = results[kind]
            if "roc_auc_gain_interval" in r:
                (a_low, a_high), (p_low, p_high) = r["roc_auc_gain_interval"], r["profit_gain_interval"]
                gain = r["roc_auc"] - results["logistic"]["roc_auc"]
                profit_gain = r["profit"] - results["logistic"]["profit"]
                lines.append(f"| {LABELS[kind]} | {gain:+.4f} ({a_low:+.4f} to {a_high:+.4f}) | "
                             f"{dollars(profit_gain)} ({dollars(p_low)} to {dollars(p_high)}) |")
    lines += ["", "## Charts", "",
              "![Response rate by score decile](figures/lift_by_decile.png)", "",
              "![Calibration](figures/calibration.png)", "",
              "![Net profit curve](figures/profit_curve.png)", "",
              "## Performance by segment", "",
              f"ROC AUC within each segment, and the mean predicted response rate against the actual rate. "
              f"ROC AUC is shown only for segments with at least {MIN_SEGMENT_RESPONDERS} responders."]
    for name, rows in segments.items():
        header = "| Segment | Donors | Actual rate | " + " | ".join(
            f"{LABELS[k]}: AUC | {LABELS[k]}: predicted" for k in kinds) + " |"
        lines += ["", f"### {name}", "", header, "|---|---|---|" + "---|---|" * len(kinds)]
        for row in rows:
            cells = []
            for kind in kinds:
                auc = row[f"auc_{kind}"]
                cells += ["n/a" if auc is None else f"{auc:.3f}", f"{row[f'predicted_{kind}']:.2%}"]
            lines.append(f"| {row['segment']} | {row['donors']:,} | {row['responders'] / row['donors']:.2%} | "
                         + " | ".join(cells) + " |")
    lines += ["", "## Models evaluated", ""]
    for kind in kinds:
        record = records[kind]
        lines.append(f"- {LABELS[kind]}: version {record['model_version']}, scored {record['scored_at']}, "
                     f"{'calibrated' if record['calibrated'] else 'not calibrated'}; model file SHA-256 "
                     f"`{record['model_sha256'][:12]}`.")
    REPORT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate the propensity models on the test set.")
    parser.add_argument("--model", choices=[*MODEL_KINDS, "all"], help="score these models, then report")
    parser.add_argument("--verify", action="store_true", help="check that the saved models reproduce the predictions")
    parser.add_argument("--score", choices=MODEL_KINDS, help=argparse.SUPPRESS)  # used by the child processes
    arguments = parser.parse_args()
    if arguments.score:
        return score(arguments.score, arguments.verify)
    if arguments.verify:
        # Selected by the saved model, not by the recorded predictions: a model whose
        # predictions are missing must fail, and an empty run must not pass (D18).
        kinds = [kind for kind in MODEL_KINDS if (MODELS_DIR / f"propensity_{kind}.joblib").exists()]
        if not kinds:
            print(f"FAIL: no saved models in {MODELS_DIR}/, so there is nothing to verify. "
                  "Train them first: uv run --env-file .env python -m model.train --model all")
            return 1
        failed = run_children(kinds, verify=True)
        if failed:
            print(f"Failed: {', '.join(failed)}.")
            return 1
        print("The saved model reproduces its recorded predictions." if len(kinds) == 1
              else f"All {len(kinds)} saved models reproduce their recorded predictions.")
        return 0
    if not arguments.model:
        parser.error("give --model or --verify")
    kinds = MODEL_KINDS if arguments.model == "all" else (arguments.model,)
    available = [kind for kind in kinds if (MODELS_DIR / f"propensity_{kind}.joblib").exists()]
    missing = sorted(set(kinds) - set(available))
    if missing:
        print(f"No saved model for: {', '.join(missing)}; train it first.")
    failed = run_children(available, verify=False)
    if failed:
        print(f"Scoring failed: {', '.join(failed)}.", file=sys.stderr)
        return 1
    return report()


if __name__ == "__main__":
    sys.exit(main())
