"""Check that each model's libraries work together in one process (M3-01).

Run from the repository root:

    uv run python -m model.check_libraries

scikit-learn, PyTorch, LightGBM, and XGBoost each use an OpenMP library for threading, and
on macOS they load different copies of it. PyTorch and LightGBM cannot share one process
(docs/decisions.md, D10), so each model is trained in its own process, which loads only the
libraries that model needs. This script checks each of those four combinations in a
separate child process: it fits a small model on synthetic data with threading switched on,
and runs a two-trial Optuna study. A crash or a hang in one combination becomes a FAIL line
for that combination, after a limit of TIME_LIMIT_SECONDS, instead of stopping the check.

No database access and no donor data. Exits with 1 if any combination fails.
"""

import json
import platform
import subprocess
import sys
import time

import numpy as np

TIME_LIMIT_SECONDS = 120
COMBINATIONS = {
    "logistic": "scikit-learn and Optuna (logistic regression)",
    "lightgbm": "scikit-learn, LightGBM, and Optuna",
    "xgboost": "scikit-learn, XGBoost, and Optuna",
    "neural": "scikit-learn, PyTorch, and Optuna (neural network)",
}


def synthetic_data(rows: int = 5000, columns: int = 20, seed: int = 0):
    """Random features and a rare positive class, about 5% as in the learning sample."""
    generator = np.random.default_rng(seed)
    features = generator.normal(size=(rows, columns)).astype("float32")
    logits = features[:, 0] + 0.5 * features[:, 1] - 3.2
    target = (generator.random(rows) < 1 / (1 + np.exp(-logits))).astype("int64")
    return features, target


def run_combination(name: str) -> dict:
    """Fit and tune one model with only its own libraries loaded; runs in a child process."""
    import optuna
    import sklearn
    from sklearn.model_selection import StratifiedKFold
    from sklearn.metrics import roc_auc_score
    from sklearn.preprocessing import StandardScaler

    features, target = synthetic_data()
    # Scaling exercises scikit-learn in every combination, as the pipelines will.
    features = StandardScaler().fit_transform(features).astype("float32")
    imbalance = float((target == 0).sum() / (target == 1).sum())
    versions = {"scikit-learn": sklearn.__version__, "optuna": optuna.__version__}

    if name == "logistic":
        from sklearn.linear_model import LogisticRegression

        def make_model(trial):
            return LogisticRegression(
                C=trial.suggest_float("C", 0.001, 10, log=True),
                class_weight=trial.suggest_categorical("class_weight", [None, "balanced"]),
                max_iter=1000)
    elif name == "lightgbm":
        import lightgbm
        versions["lightgbm"] = lightgbm.__version__

        def make_model(trial):
            return lightgbm.LGBMClassifier(
                n_estimators=50, n_jobs=-1, verbose=-1,
                learning_rate=trial.suggest_float("learning_rate", 0.01, 0.2, log=True),
                class_weight=trial.suggest_categorical("class_weight", [None, "balanced"]))
    elif name == "xgboost":
        import xgboost
        versions["xgboost"] = xgboost.__version__

        def make_model(trial):
            return xgboost.XGBClassifier(
                n_estimators=50, tree_method="hist", n_jobs=-1,
                learning_rate=trial.suggest_float("learning_rate", 0.01, 0.2, log=True),
                scale_pos_weight=trial.suggest_categorical("scale_pos_weight", [1.0, imbalance]))
    elif name == "neural":
        import torch
        versions["torch"] = torch.__version__
        versions["mps_available"] = bool(torch.backends.mps.is_available())
        versions["cpu_threads"] = torch.get_num_threads()

        class SmallNetwork:
            """A minimal fit/predict_proba wrapper, enough for this check."""

            def __init__(self, learning_rate, positive_weight):
                self.learning_rate, self.positive_weight = learning_rate, positive_weight

            def fit(self, x, y):
                torch.manual_seed(0)
                self.network = torch.nn.Sequential(torch.nn.Linear(x.shape[1], 32),
                                                   torch.nn.ReLU(), torch.nn.Linear(32, 1))
                loss_function = torch.nn.BCEWithLogitsLoss(
                    pos_weight=torch.tensor(self.positive_weight))
                optimizer = torch.optim.Adam(self.network.parameters(), lr=self.learning_rate)
                inputs, labels = torch.from_numpy(x), torch.from_numpy(y.astype("float32"))
                for _ in range(50):
                    optimizer.zero_grad()
                    loss_function(self.network(inputs).squeeze(1), labels).backward()
                    optimizer.step()
                return self

            def predict_proba(self, x):
                with torch.no_grad():
                    positive = torch.sigmoid(self.network(torch.from_numpy(x)).squeeze(1)).numpy()
                return np.column_stack([1 - positive, positive])

        def make_model(trial):
            return SmallNetwork(
                learning_rate=trial.suggest_float("learning_rate", 0.001, 0.05, log=True),
                positive_weight=trial.suggest_categorical("positive_weight", [1.0, imbalance]))
    else:
        raise ValueError(f"unknown combination {name}")

    def objective(trial):
        scores = []
        for train, held_out in StratifiedKFold(3, shuffle=True, random_state=0).split(features, target):
            model = make_model(trial).fit(features[train], target[train])
            scores.append(roc_auc_score(target[held_out], model.predict_proba(features[held_out])[:, 1]))
        return float(np.mean(scores))

    optuna.logging.set_verbosity(optuna.logging.WARNING)
    study = optuna.create_study(direction="maximize", sampler=optuna.samplers.TPESampler(seed=0))
    study.optimize(objective, n_trials=2)

    from threadpoolctl import threadpool_info
    openmp = sorted({entry["filepath"] for entry in threadpool_info() if entry.get("user_api") == "openmp"})
    return {"versions": versions, "best_auc": round(study.best_value, 3), "openmp": openmp}


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--combination":
        # Child process: run one combination and print its result as the last line.
        print(json.dumps(run_combination(sys.argv[2])), flush=True)
        return 0

    print(f"Python {platform.python_version()} on {platform.machine()}; each combination runs "
          f"in its own process, with a limit of {TIME_LIMIT_SECONDS} s.", flush=True)
    failed = 0
    for name, label in COMBINATIONS.items():
        print(f"running: {label}", flush=True)
        started = time.perf_counter()
        try:
            child = subprocess.run([sys.executable, "-m", "model.check_libraries", "--combination", name],
                                   capture_output=True, text=True, timeout=TIME_LIMIT_SECONDS)
        except subprocess.TimeoutExpired:
            failed += 1
            print(f"FAIL {label} (no result after {TIME_LIMIT_SECONDS} s: the process hung)")
            continue
        seconds = time.perf_counter() - started
        lines = child.stdout.strip().splitlines()
        if child.returncode != 0 or not lines:
            failed += 1
            reason = (f"stopped by signal {-child.returncode}" if child.returncode < 0
                      else f"exit code {child.returncode}")
            error = child.stderr.strip().splitlines()[-1:] or ["no error message"]
            print(f"FAIL {label} ({reason}; {error[0]})")
            continue
        result = json.loads(lines[-1])
        versions = ", ".join(f"{key} {value}" for key, value in result["versions"].items())
        print(f"PASS {label} ({versions}; best cross-validated AUC {result['best_auc']}; "
              f"{seconds:.1f} s)")
        for path in result["openmp"]:
            print(f"     OpenMP: {path}")
    if failed:
        print(f"{failed} combination(s) failed.", file=sys.stderr)
        return 1
    print("Each model's libraries work together in their own process.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
