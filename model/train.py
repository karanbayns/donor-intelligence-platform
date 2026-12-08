"""Cross-validate, select, and train the two propensity models (M3-01).

Run from the repository root, with the database running:

    uv run --env-file .env python -m model.train

Uses the learning sample only; the validation sample is not read, and the script stops if
a validation donor appears. Steps:

1. Read the learning donors' features (model/features.py) and their responses
   (target_b in mart.training_labels) as agent_reader. The responses are read here, never
   in model/features.py, so the feature code cannot use a target.
2. Assign each donor to one of 5 stratified folds with a fixed seed, and save the folds to
   models/learning_folds.csv, keys only. If the file exists, it is reused, so every run and
   the graph neural network (M3-03) use the same folds.
3. Search 5 values of C for logistic regression and 20 random combinations for gradient
   boosting, on those folds. ROC AUC selects the settings; average precision, top-decile
   lift, and the Brier score are also reported.
4. Refit each selected pipeline on all learning donors, and save it to
   models/<name>.joblib with its metadata in models/<name>.json.
5. Write the cross-validation report to docs/model_cv.md.

Prints progress and summary figures only, never donor records.
"""

import hashlib
import json
import math
import platform
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.metrics import make_scorer
from sklearn.model_selection import (GridSearchCV, PredefinedSplit, RandomizedSearchCV,
                                     StratifiedKFold)

from agent.db import connect
from model.features import FEATURE_NAMES, build_features, load_donors
from model.pipelines import (BOOSTING_COMBINATIONS, BOOSTING_SPACE, LOGISTIC_GRID,
                             MIN_CATEGORY_DONORS, RANDOM_SEED, boosting_pipeline,
                             logistic_pipeline)

MODELS_DIR = Path("models")
FOLDS_PATH = MODELS_DIR / "learning_folds.csv"
REPORT_PATH = Path("docs/model_cv.md")
FOLD_COUNT = 5
EXPECTED_LEARNING_DONORS = 95_412
LOAD_TIMEOUT_SECONDS = 300
METRICS = {
    "roc_auc": "ROC AUC",
    "average_precision": "Average precision",
    "top_decile_lift": "Top-decile lift",
    "brier": "Brier score",
}


def top_decile_lift(y_true, y_score) -> float:
    """Response rate among the 10% of donors with the highest scores, divided by the overall rate."""
    y_true = np.asarray(y_true)
    top = max(1, math.ceil(len(y_true) * 0.1))
    order = np.argsort(-np.asarray(y_score), kind="stable")[:top]
    return float(y_true[order].mean() / y_true.mean())


SCORING = {
    "roc_auc": "roc_auc",
    "average_precision": "average_precision",
    "top_decile_lift": make_scorer(top_decile_lift, response_method="predict_proba"),
    "brier": "neg_brier_score",  # negated by scikit-learn so that higher is better
}


def load_learning() -> tuple[pd.DataFrame, pd.Series]:
    connection = connect(query_timeout_seconds=LOAD_TIMEOUT_SECONDS)
    try:
        raw = load_donors(connection, samples=("learning",))
        cursor = connection.cursor()
        cursor.execute("SELECT controln, sample, target_b FROM mart.training_labels "
                       "WHERE sample = 'learning';")
        labels = pd.DataFrame.from_records(cursor.fetchall(), columns=["controln", "sample", "target_b"])
    finally:
        connection.close()
    if set(raw["sample"]) != {"learning"} or set(labels["sample"]) != {"learning"}:
        sys.exit("Stopping: a donor from outside the learning sample was read.")
    features = build_features(raw)
    target = labels.set_index(labels["controln"].astype("int64"))["target_b"].astype("int64")
    if len(features) != EXPECTED_LEARNING_DONORS or not features.index.sort_values().equals(
            target.index.sort_values()):
        sys.exit(f"Stopping: expected {EXPECTED_LEARNING_DONORS:,} learning donors with one "
                 f"response each; found {len(features):,} donors and {len(target):,} responses.")
    return features, target.loc[features.index]


def assign_folds(target: pd.Series) -> pd.Series:
    """Return each donor's fold, reusing models/learning_folds.csv if it exists."""
    if FOLDS_PATH.exists():
        folds = pd.read_csv(FOLDS_PATH, index_col="controln")["fold"]
        if not folds.index.sort_values().equals(target.index.sort_values()):
            sys.exit(f"Stopping: {FOLDS_PATH} does not cover exactly the learning donors.")
        print(f"Reusing the folds in {FOLDS_PATH}.")
        return folds.loc[target.index]
    splitter = StratifiedKFold(n_splits=FOLD_COUNT, shuffle=True, random_state=RANDOM_SEED)
    folds = pd.Series(0, index=target.index, name="fold")
    for fold, (_, held_out) in enumerate(splitter.split(np.zeros(len(target)), target)):
        folds.iloc[held_out] = fold
    MODELS_DIR.mkdir(exist_ok=True)
    folds.sort_index().to_csv(FOLDS_PATH, index_label="controln")
    print(f"Wrote {FOLDS_PATH}: {FOLD_COUNT} stratified folds.")
    return folds


def summarize(search, top: int) -> tuple[dict, list[dict]]:
    """Return the selected settings' mean and spread per metric, and the best `top` rows."""
    results = pd.DataFrame(search.cv_results_)
    best = results.loc[search.best_index_]
    selected = {}
    for key in METRICS:
        sign = -1 if key == "brier" else 1
        selected[key] = {"mean": float(sign * best[f"mean_test_{key}"]),
                         "std": float(best[f"std_test_{key}"])}
    rows = []
    for _, row in results.sort_values("rank_test_roc_auc").head(top).iterrows():
        rows.append({"settings": {name.removeprefix("model__"): value
                                  for name, value in row["params"].items()},
                     "roc_auc": float(row["mean_test_roc_auc"]),
                     "roc_auc_std": float(row["std_test_roc_auc"]),
                     "fit_seconds": float(row["mean_fit_time"])})
    return selected, rows


def save_model(name: str, label: str, pipeline, settings: dict, selected: dict,
               target: pd.Series, version: str, seconds: float) -> None:
    joblib.dump(pipeline, MODELS_DIR / f"{name}.joblib")
    metadata = {
        "name": name,
        "description": label,
        "version": version,
        "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "training_sample": "learning",
        "training_donors": int(len(target)),
        "training_responders": int(target.sum()),
        "settings": settings,
        "features": list(FEATURE_NAMES),
        "min_category_donors": MIN_CATEGORY_DONORS,
        "random_seed": RANDOM_SEED,
        "folds_file": str(FOLDS_PATH),
        "folds_sha256": hashlib.sha256(FOLDS_PATH.read_bytes()).hexdigest(),
        "cross_validation": selected,
        "search_seconds": round(seconds, 1),
        "versions": {"python": platform.python_version(), "scikit-learn": sklearn.__version__,
                     "pandas": pd.__version__, "numpy": np.__version__,
                     "joblib": joblib.__version__},
    }
    (MODELS_DIR / f"{name}.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    print(f"Saved {MODELS_DIR / name}.joblib and its metadata.")


def main() -> int:
    started = time.perf_counter()
    features, target = load_learning()
    print(f"Learning donors: {len(target):,}, responders: {int(target.sum()):,} "
          f"({target.mean():.2%}). Features: {features.shape[1]}.")
    folds = assign_folds(target)
    split = PredefinedSplit(folds.to_numpy())
    version = datetime.now(timezone.utc).strftime("%Y%m%dT%H%MZ")

    print(f"Logistic regression: {len(LOGISTIC_GRID['model__C'])} values of C x {FOLD_COUNT} folds.")
    clock = time.perf_counter()
    logistic = GridSearchCV(logistic_pipeline(), LOGISTIC_GRID, scoring=SCORING,
                            refit="roc_auc", cv=split, n_jobs=-1, verbose=1)
    logistic.fit(features, target)
    logistic_seconds = time.perf_counter() - clock

    print(f"Gradient boosting: {BOOSTING_COMBINATIONS} combinations x {FOLD_COUNT} folds.")
    clock = time.perf_counter()
    boosting = RandomizedSearchCV(boosting_pipeline(), BOOSTING_SPACE, n_iter=BOOSTING_COMBINATIONS,
                                  scoring=SCORING, refit="roc_auc", cv=split,
                                  random_state=RANDOM_SEED, verbose=1)
    boosting.fit(features, target)
    boosting_seconds = time.perf_counter() - clock

    reports = []
    for name, label, search, top, seconds in (
            ("propensity_logistic", "Logistic regression (baseline)", logistic, 5, logistic_seconds),
            ("propensity_boosting", "Gradient boosting (main model)", boosting, 5, boosting_seconds)):
        selected, rows = summarize(search, top)
        settings = {key.removeprefix("model__"): value for key, value in search.best_params_.items()}
        if name == "propensity_boosting":
            settings["trees"] = int(search.best_estimator_.named_steps["model"].n_iter_)
        save_model(name, label, search.best_estimator_, settings, selected, target, version, seconds)
        reports.append((label, settings, selected, rows, len(search.cv_results_["params"]), seconds))
        print(f"{label}: ROC AUC {selected['roc_auc']['mean']:.4f} "
              f"(spread {selected['roc_auc']['std']:.4f}), settings {settings}")

    write_report(reports, target, version)
    print(f"Wrote {REPORT_PATH}. Total time {time.perf_counter() - started:.0f} s.")
    return 0


def write_report(reports, target: pd.Series, version: str) -> None:
    lines = [
        "# Cross-validation of the propensity models",
        "",
        f"Generated by `model/train.py` (model version {version}); do not edit by hand. "
        f"Learning sample only: {len(target):,} donors, of whom {int(target.sum()):,} "
        f"({target.mean():.2%}) responded to the 97NK mailing. The validation sample was not "
        f"used. {FOLD_COUNT} stratified folds (`{FOLDS_PATH}`); ROC AUC selects each model's "
        "settings. Each figure is the mean across the folds, with the standard deviation in "
        "brackets. Top-decile lift is the response rate among the 10% of donors with the "
        "highest scores, divided by the overall rate. A lower Brier score is better.",
        "",
        "## Selected settings",
        "",
        "| Model | " + " | ".join(METRICS.values()) + " | Settings |",
        "|---|" + "---|" * (len(METRICS) + 1),
    ]
    for label, settings, selected, _, _, _ in reports:
        figures = " | ".join(f"{selected[key]['mean']:.4f} ({selected[key]['std']:.4f})" for key in METRICS)
        shown = ", ".join(f"{key} = {value}" for key, value in settings.items())
        lines.append(f"| {label} | {figures} | {shown} |")
    for label, _, _, rows, tried, seconds in reports:
        lines += ["", f"## {label}: best settings tried", "",
                  f"{tried} settings tried, in {seconds:.0f} seconds.", "",
                  "| Rank | Settings | ROC AUC | Mean fit time (s) |", "|---|---|---|---|"]
        for rank, row in enumerate(rows, start=1):
            shown = ", ".join(f"{key} = {value}" for key, value in row["settings"].items())
            lines.append(f"| {rank} | {shown} | {row['roc_auc']:.4f} ({row['roc_auc_std']:.4f}) | "
                         f"{row['fit_seconds']:.1f} |")
    REPORT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
