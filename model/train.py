"""Tune, cross-validate, and train the propensity models with Optuna (M3-01).

Run from the repository root, with the database running, either one model at a time:

    uv run --env-file .env python -m model.train --model logistic

or all four, each in its own process (docs/decisions.md, D10):

    uv run --env-file .env python -m model.train --model all

Uses the learning sample only; the validation sample is not read, and the script stops if
a validation donor appears. For each model:

1. Read the learning donors' features (model/features.py) and their responses (target_b
   in mart.training_labels) as agent_reader. The responses are read here, never in
   model/features.py, so the feature code cannot use a target.
2. Use the 5 stratified folds in models/learning_folds.csv, creating the file with a fixed
   seed if it does not exist, so that every model is evaluated on the same folds.
3. Run an Optuna study (TPE sampler, fixed seed) that maximizes the mean ROC AUC over the
   folds. A trial that is clearly worse than the median after its first folds is stopped
   early. Studies are stored in models/optuna.db, so a stopped run resumes.
4. With the best settings, compute out-of-fold scores and report ROC AUC, average
   precision, top-decile lift, and the Brier score per fold. If the best settings use
   balanced class weights, fit a sigmoid calibration on the out-of-fold scores.
5. Refit on all learning donors, and save the model to models/propensity_<model>.joblib
   with its metadata in models/propensity_<model>.json. LightGBM, XGBoost, and the neural
   network are refitted with a fixed size, the median number of trees or epochs chosen by
   early stopping in the five fold models, so that the final model is sized like the
   evaluated ones (docs/decisions.md, D16).
6. Rewrite docs/model_cv.md from the metadata of every model trained so far.

With --refit-only, step 3 is skipped: the study's best settings are reused as they are,
and steps 4 to 6 are run again.

Prints progress and summary figures only, never donor records.
"""

import argparse
import hashlib
import json
import math
import platform
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import optuna
import pandas as pd
from sklearn.base import clone
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.model_selection import StratifiedKFold

from agent.db import connect
from model.features import FEATURE_NAMES, build_features, load_donors
from model.pipelines import (MIN_CATEGORY_DONORS, MODEL_KINDS, RANDOM_SEED, SEARCH_VERSION,
                             TIME_LIMIT_MINUTES, TRIALS, PlattCalibrated, build_pipeline,
                             suggest_settings)

MODELS_DIR = Path("models")
FOLDS_PATH = MODELS_DIR / "learning_folds.csv"
STUDY_STORAGE = f"sqlite:///{MODELS_DIR / 'optuna.db'}"
REPORT_PATH = Path("docs/model_cv.md")
FOLD_COUNT = 5
EXPECTED_LEARNING_DONORS = 95_412
LOAD_TIMEOUT_SECONDS = 300
LABELS = {"logistic": "Logistic regression (baseline)", "lightgbm": "LightGBM",
          "xgboost": "XGBoost", "neural": "Deep neural network (PyTorch)"}
METRICS = {"roc_auc": "ROC AUC", "average_precision": "Average precision",
           "top_decile_lift": "Top-decile lift", "brier": "Brier score"}


def top_decile_lift(y_true, y_score) -> float:
    """Response rate among the 10% of donors with the highest scores, divided by the overall rate."""
    y_true = np.asarray(y_true)
    top = max(1, math.ceil(len(y_true) * 0.1))
    order = np.argsort(-np.asarray(y_score), kind="stable")[:top]
    return float(y_true[order].mean() / y_true.mean())


def fold_metrics(y_true, scores) -> dict:
    return {"roc_auc": roc_auc_score(y_true, scores),
            "average_precision": average_precision_score(y_true, scores),
            "top_decile_lift": top_decile_lift(y_true, scores),
            "brier": brier_score_loss(y_true, scores)}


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


def assign_folds(target: pd.Series) -> np.ndarray:
    """Return each donor's fold, reusing models/learning_folds.csv if it exists."""
    if FOLDS_PATH.exists():
        folds = pd.read_csv(FOLDS_PATH, index_col="controln")["fold"]
        if not folds.index.sort_values().equals(target.index.sort_values()):
            sys.exit(f"Stopping: {FOLDS_PATH} does not cover exactly the learning donors.")
        print(f"Using the folds in {FOLDS_PATH}.")
        return folds.loc[target.index].to_numpy()
    splitter = StratifiedKFold(n_splits=FOLD_COUNT, shuffle=True, random_state=RANDOM_SEED)
    folds = pd.Series(0, index=target.index, name="fold")
    for fold, (_, held_out) in enumerate(splitter.split(np.zeros(len(target)), target)):
        folds.iloc[held_out] = fold
    MODELS_DIR.mkdir(exist_ok=True)
    folds.sort_index().to_csv(FOLDS_PATH, index_label="controln")
    print(f"Wrote {FOLDS_PATH}: {FOLD_COUNT} stratified folds.")
    return folds.to_numpy()


def fitted_size(pipeline) -> int | None:
    """The number of trees or epochs that a fitted pipeline's model used, if it has one."""
    model = pipeline.named_steps["model"]
    for name in ("trees_", "epochs_"):
        if hasattr(model, name):
            return int(getattr(model, name))
    return None


def out_of_fold(kind: str, settings: dict, features, target, folds, trial=None, sizes=None) -> np.ndarray:
    """Score every donor with a model trained on the other folds.

    With a trial, reports the running mean ROC AUC after each fold, and stops the trial if
    Optuna's pruner judges it clearly worse than the others. With a list as sizes, appends
    each fold model's number of trees or epochs to it.
    """
    scores = np.full(len(target), np.nan)
    aucs = []
    for fold in range(FOLD_COUNT):
        train, held_out = folds != fold, folds == fold
        pipeline = clone(build_pipeline(kind, settings))
        pipeline.fit(features[train], target[train])
        scores[held_out] = pipeline.predict_proba(features[held_out])[:, 1]
        if sizes is not None:
            sizes.append(fitted_size(pipeline))
        aucs.append(roc_auc_score(target[held_out], scores[held_out]))
        if trial is not None:
            trial.report(float(np.mean(aucs)), step=fold)
            if trial.should_prune():
                raise optuna.TrialPruned()
    return scores


def study_name(kind: str) -> str:
    """Version 1 keeps the original name, so that existing studies are found again."""
    version = SEARCH_VERSION[kind]
    return f"propensity_{kind}" if version == 1 else f"propensity_{kind}_v{version}"


def tune(kind: str, features, target, folds, trials: int, minutes: float) -> optuna.Study:
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    study = optuna.create_study(
        study_name=study_name(kind), storage=STUDY_STORAGE, load_if_exists=True,
        direction="maximize", sampler=optuna.samplers.TPESampler(seed=RANDOM_SEED),
        pruner=optuna.pruners.MedianPruner(n_startup_trials=5, n_warmup_steps=1))
    finished = [t for t in study.trials if t.state in (optuna.trial.TrialState.COMPLETE,
                                                       optuna.trial.TrialState.PRUNED)]
    remaining = max(0, trials - len(finished))
    print(f"{LABELS[kind]}: {len(finished)} trials already in the study; running up to "
          f"{remaining} more, for at most {minutes:.0f} minutes.", flush=True)

    def objective(trial):
        settings = suggest_settings(kind, trial)
        scores = out_of_fold(kind, settings, features, target, folds, trial)
        return float(np.mean([roc_auc_score(target[folds == fold], scores[folds == fold])
                              for fold in range(FOLD_COUNT)]))

    def progress(study, trial):
        outcome = (f"ROC AUC {trial.value:.4f}" if trial.state == optuna.trial.TrialState.COMPLETE
                   else trial.state.name.lower())
        best = f"best {study.best_value:.4f}" if any(
            t.state == optuna.trial.TrialState.COMPLETE for t in study.trials) else "no best yet"
        print(f"  trial {trial.number}: {outcome} ({best})", flush=True)

    if remaining:
        study.optimize(objective, n_trials=remaining, timeout=minutes * 60, callbacks=[progress])
    return study


def train_one(kind: str, trials: int, minutes: float, refit_only: bool = False) -> None:
    started = time.perf_counter()
    features, target_series = load_learning()
    target = target_series.to_numpy()
    print(f"Learning donors: {len(target):,}, responders: {int(target.sum()):,} "
          f"({target.mean():.2%}). Features: {features.shape[1]}.", flush=True)
    folds = assign_folds(target_series)

    study = tune(kind, features, target, folds, 0 if refit_only else trials, minutes)
    complete = [t for t in study.trials if t.state == optuna.trial.TrialState.COMPLETE]
    if not complete:
        sys.exit(f"Stopping: no trial of {kind} completed.")
    best = study.best_trial
    settings = dict(best.params)
    if kind == "lightgbm":
        settings["subsample_freq"] = 1

    print("Scoring the learning donors out of fold with the best settings.", flush=True)
    fold_sizes: list = []
    scores = out_of_fold(kind, settings, features, target, folds, sizes=fold_sizes)
    calibration = None
    if settings["balanced"]:
        slope, intercept = PlattCalibrated.fit_calibration(scores, target)
        calibration = {"method": "sigmoid (Platt), fitted on out-of-fold scores",
                       "slope": slope, "intercept": intercept}
        calibrated = PlattCalibrated(slope=slope, intercept=intercept).calibrate(scores)
    per_fold = []
    for fold in range(FOLD_COUNT):
        held_out = folds == fold
        figures = fold_metrics(target[held_out], scores[held_out])
        if calibration:
            figures["brier_uncalibrated"] = figures["brier"]
            figures["brier"] = brier_score_loss(target[held_out], calibrated[held_out])
        per_fold.append(figures)
    summary = {key: {"mean": float(np.mean([f[key] for f in per_fold])),
                     "std": float(np.std([f[key] for f in per_fold]))} for key in per_fold[0]}

    detail = {}
    refit_size = None
    if fold_sizes[0] is not None:
        refit_size = int(round(float(np.median(fold_sizes))))
        unit = "epochs" if kind == "neural" else "trees"
        detail[unit] = refit_size
        detail[f"fold_{unit}"] = [int(size) for size in fold_sizes]
        print(f"Fold models chose {fold_sizes} {unit}; refitting with the median, {refit_size}.", flush=True)
    print("Refitting on all learning donors.", flush=True)
    final = clone(build_pipeline(kind, settings, fixed_size=refit_size)).fit(features, target)
    if refit_size is not None and fitted_size(final) != refit_size:
        sys.exit(f"Stopping: the refitted model has {fitted_size(final)} trees or epochs, not {refit_size}.")
    if calibration:
        final = PlattCalibrated(model=final, slope=calibration["slope"], intercept=calibration["intercept"])
    save(kind, final, settings, detail, calibration, summary, study, target, time.perf_counter() - started)
    print(f"{LABELS[kind]}: ROC AUC {summary['roc_auc']['mean']:.4f} (spread "
          f"{summary['roc_auc']['std']:.4f}); settings {settings}", flush=True)
    write_report()
    print(f"Wrote {REPORT_PATH}. Time for {kind}: {time.perf_counter() - started:.0f} s.", flush=True)


def save(kind, model, settings, detail, calibration, summary, study, target, seconds) -> None:
    import importlib.metadata as metadata
    name = f"propensity_{kind}"
    joblib.dump(model, MODELS_DIR / f"{name}.joblib")
    states = pd.Series([t.state.name for t in study.trials]).value_counts().to_dict()
    libraries = {"python": platform.python_version()}
    for package in ("scikit-learn", "pandas", "numpy", "joblib", "optuna", "lightgbm", "xgboost", "torch"):
        try:
            libraries[package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            pass
    record = {
        "name": name,
        "model": kind,
        "description": LABELS[kind],
        "version": datetime.now(timezone.utc).strftime("%Y%m%dT%H%MZ"),
        "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "training_sample": "learning",
        "training_donors": int(len(target)),
        "training_responders": int(target.sum()),
        "settings": settings,
        "fitted": detail,
        "calibration": calibration,
        "features": list(FEATURE_NAMES),
        "min_category_donors": MIN_CATEGORY_DONORS,
        "random_seed": RANDOM_SEED,
        "folds_file": str(FOLDS_PATH),
        "folds_sha256": hashlib.sha256(FOLDS_PATH.read_bytes()).hexdigest(),
        "cross_validation": summary,
        "optuna": {"study": study.study_name, "search_version": SEARCH_VERSION[kind],
                   "trials": {k.lower(): int(v) for k, v in states.items()},
                   "best_trial": study.best_trial.number},
        "seconds": round(seconds, 1),
        "versions": libraries,
    }
    (MODELS_DIR / f"{name}.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(f"Saved {MODELS_DIR / name}.joblib and its metadata.", flush=True)


def select_model(records: list[dict]) -> dict:
    """Apply the selection rule of docs/decisions.md, D13: the highest mean cross-validated ROC AUC.

    The rule uses cross-validation only, so the model is chosen before the test set is
    scored. The choice is written to models/selected_model.json for the scoring API.
    """
    best = max(records, key=lambda record: record["cross_validation"]["roc_auc"]["mean"])
    selection = {"model": best["model"], "version": best["version"],
                 "rule": "highest mean cross-validated ROC AUC (docs/decisions.md, D13)",
                 "cross_validated_roc_auc": best["cross_validation"]["roc_auc"]["mean"],
                 "models_compared": {record["model"]: record["version"] for record in records},
                 "selected_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    (MODELS_DIR / "selected_model.json").write_text(json.dumps(selection, indent=2) + "\n", encoding="utf-8")
    return selection


def write_report() -> None:
    records = [json.loads((MODELS_DIR / f"propensity_{kind}.json").read_text(encoding="utf-8"))
               for kind in MODEL_KINDS if (MODELS_DIR / f"propensity_{kind}.json").exists()]
    first = records[0]
    selection = select_model(records) if len(records) == len(MODEL_KINDS) else None
    lines = [
        "# Cross-validation of the propensity models",
        "",
        "Generated by `model/train.py`; do not edit by hand. Learning sample only: "
        f"{first['training_donors']:,} donors, of whom {first['training_responders']:,} responded to "
        f"the 97NK mailing. The validation sample was not used. {FOLD_COUNT} stratified folds "
        f"(`{FOLDS_PATH}`). Optuna chose each model's settings by mean ROC AUC over the folds. "
        "Each figure is the mean across the folds of out-of-fold scores, with the standard "
        "deviation in brackets. Top-decile lift is the response rate among the 10% of donors with "
        "the highest scores, divided by the overall rate. A lower Brier score is better; for a "
        "calibrated model it is measured after calibration.",
        "",
        "| Model | " + " | ".join(METRICS.values()) + " | Balanced weights | Trials (complete, pruned) | Version |",
        "|---|" + "---|" * (len(METRICS) + 3),
    ]
    for record in records:
        cv = record["cross_validation"]
        figures = " | ".join(f"{cv[key]['mean']:.4f} ({cv[key]['std']:.4f})" for key in METRICS)
        trials = record["optuna"]["trials"]
        balanced = "yes, calibrated" if record["calibration"] else "no"
        lines.append(f"| {record['description']} | {figures} | {balanced} | "
                     f"{trials.get('complete', 0)}, {trials.get('pruned', 0)} | {record['version']} |")
    if selection:
        chosen = next(record for record in records if record["model"] == selection["model"])
        lines += ["", f"**Selected for the scoring API: {chosen['description']}** (version {selection['version']}), "
                  f"by the rule fixed before the test set was scored: the {selection['rule']}. "
                  "The choice is recorded in `models/selected_model.json`."]
    else:
        lines += ["", "No model is selected until all four have been trained."]
    lines += ["", "## Selected settings", ""]
    for record in records:
        shown = ", ".join(f"{key} = {value:.4g}" if isinstance(value, float) else f"{key} = {value}"
                          for key, value in record["settings"].items())
        fitted = ", ".join(
            f"{key} = {value:,}" + (f" (median of the folds: {', '.join(f'{v:,}' for v in record['fitted']['fold_' + key])})"
                                    if "fold_" + key in record["fitted"] else "")
            for key, value in record["fitted"].items() if not key.startswith("fold_"))
        lines.append(f"- **{record['description']}**: {shown}" + (f"; {fitted}" if fitted else "")
                     + f". Search space version {record['optuna'].get('search_version', 1)}; "
                     f"training time {record['seconds'] / 60:.1f} minutes.")
    REPORT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Tune and train the propensity models.")
    parser.add_argument("--model", required=True, choices=[*MODEL_KINDS, "all"])
    parser.add_argument("--trials", type=int, help="override the number of trials")
    parser.add_argument("--minutes", type=float, default=TIME_LIMIT_MINUTES,
                        help=f"time limit per model (default {TIME_LIMIT_MINUTES})")
    parser.add_argument("--refit-only", action="store_true",
                        help="skip tuning: reuse the study's best settings, then cross-validate and refit")
    arguments = parser.parse_args()
    if arguments.model != "all":
        train_one(arguments.model, arguments.trials or TRIALS[arguments.model], arguments.minutes,
                  arguments.refit_only)
        return 0
    # Each model in its own process, so PyTorch and LightGBM never share one (D10).
    failed = []
    for kind in MODEL_KINDS:
        command = [sys.executable, "-m", "model.train", "--model", kind, "--minutes", str(arguments.minutes)]
        if arguments.trials:
            command += ["--trials", str(arguments.trials)]
        if arguments.refit_only:
            command.append("--refit-only")
        print(f"=== {LABELS[kind]}", flush=True)
        if subprocess.run(command).returncode != 0:
            failed.append(kind)
    if failed:
        print(f"Failed: {', '.join(failed)}.", file=sys.stderr)
        return 1
    print(f"All four models trained. See {REPORT_PATH}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
