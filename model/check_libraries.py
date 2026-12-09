"""Check that the modelling libraries work together in one process (M3-01).

Run from the repository root:

    uv run python -m model.check_libraries

scikit-learn, PyTorch, LightGBM, and XGBoost each use an OpenMP library for threading, and
on macOS they can load different copies of it (scikit-learn and PyTorch bundle their own;
LightGBM and XGBoost use Homebrew's libomp). Two copies in one process can conflict. This
script imports the libraries in the order the training script will, fits a small model with
each on synthetic data with threading switched on, and runs a two-trial Optuna study. It
then lists every OpenMP library loaded in the process.

No database access and no donor data. Prints progress before each step, so that if the
process is stopped by a native error, the last line shows which step caused it. Exits with
1 if a step fails.
"""

import platform
import sys
import time

import numpy as np

results: list[tuple[str, bool, str]] = []


def step(name: str, action) -> None:
    print(f"running: {name}", flush=True)
    started = time.perf_counter()
    try:
        detail = action()
        results.append((name, True, f"{detail}, {time.perf_counter() - started:.1f} s"))
    except Exception as error:  # report the failure and go on to the next step
        results.append((name, False, f"{type(error).__name__}: {error}"))


def synthetic_data(rows: int = 5000, columns: int = 20, seed: int = 0):
    """Random features and a rare positive class, about 5% as in the learning sample."""
    generator = np.random.default_rng(seed)
    features = generator.normal(size=(rows, columns)).astype("float32")
    logits = features[:, 0] + 0.5 * features[:, 1] - 3.2
    target = (generator.random(rows) < 1 / (1 + np.exp(-logits))).astype("int64")
    return features, target


def main() -> int:
    features, target = synthetic_data()
    print(f"Python {platform.python_version()} on {platform.machine()}; synthetic data: "
          f"{len(target):,} rows, {target.mean():.1%} positive.", flush=True)

    # 1. scikit-learn: logistic regression, and histogram gradient boosting, which uses
    #    scikit-learn's own OpenMP copy.
    import sklearn
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import roc_auc_score

    def fit_sklearn():
        logistic = LogisticRegression(class_weight="balanced", max_iter=1000).fit(features, target)
        boosting = HistGradientBoostingClassifier(max_iter=50).fit(features, target)
        auc = roc_auc_score(target, logistic.predict_proba(features)[:, 1])
        boosting.predict_proba(features)
        return f"version {sklearn.__version__}, logistic training AUC {auc:.3f}"
    step("scikit-learn", fit_sklearn)

    # 2. LightGBM, with Homebrew's OpenMP.
    import lightgbm

    def fit_lightgbm():
        model = lightgbm.LGBMClassifier(n_estimators=50, class_weight="balanced", n_jobs=-1,
                                        verbose=-1).fit(features, target)
        model.predict_proba(features)
        return f"version {lightgbm.__version__}"
    step("LightGBM", fit_lightgbm)

    # 3. XGBoost, with Homebrew's OpenMP. XGBoost weights classes with scale_pos_weight.
    import xgboost

    def fit_xgboost():
        weight = float((target == 0).sum() / (target == 1).sum())
        model = xgboost.XGBClassifier(n_estimators=50, tree_method="hist", n_jobs=-1,
                                      scale_pos_weight=weight).fit(features, target)
        model.predict_proba(features)
        return f"version {xgboost.__version__}"
    step("XGBoost", fit_xgboost)

    # 4. PyTorch: a small feed-forward network on the CPU, with a weighted loss.
    import torch

    def fit_torch():
        torch.manual_seed(0)
        inputs = torch.from_numpy(features)
        labels = torch.from_numpy(target.astype("float32"))
        network = torch.nn.Sequential(torch.nn.Linear(features.shape[1], 32), torch.nn.ReLU(),
                                      torch.nn.Linear(32, 1))
        positive_weight = torch.tensor((target == 0).sum() / (target == 1).sum())
        loss_function = torch.nn.BCEWithLogitsLoss(pos_weight=positive_weight)
        optimizer = torch.optim.Adam(network.parameters(), lr=0.01)
        for _ in range(50):
            optimizer.zero_grad()
            loss = loss_function(network(inputs).squeeze(1), labels)
            loss.backward()
            optimizer.step()
        return (f"version {torch.__version__}, {torch.get_num_threads()} CPU threads, "
                f"Apple GPU (MPS) available: {torch.backends.mps.is_available()}, "
                f"final loss {loss.item():.3f}")
    step("PyTorch", fit_torch)

    # 5. Optuna: two trials that tune LightGBM by cross-validated ROC AUC.
    import optuna
    from sklearn.model_selection import cross_val_score

    def run_optuna():
        optuna.logging.set_verbosity(optuna.logging.WARNING)

        def objective(trial):
            model = lightgbm.LGBMClassifier(
                n_estimators=50, verbose=-1, n_jobs=-1,
                learning_rate=trial.suggest_float("learning_rate", 0.01, 0.2, log=True),
                class_weight=trial.suggest_categorical("class_weight", [None, "balanced"]))
            return cross_val_score(model, features, target, cv=3, scoring="roc_auc").mean()

        study = optuna.create_study(direction="maximize",
                                    sampler=optuna.samplers.TPESampler(seed=0))
        study.optimize(objective, n_trials=2)
        return f"version {optuna.__version__}, best cross-validated AUC {study.best_value:.3f}"
    step("Optuna", run_optuna)

    # 6. Every library again, now that all of them are loaded in the same process.
    step("All four libraries again in one process",
         lambda: "; ".join([fit_sklearn().split(",")[0], fit_lightgbm(), fit_xgboost(),
                            fit_torch().split(",")[0]]))

    # Which OpenMP libraries are loaded, according to threadpoolctl (a scikit-learn dependency).
    from threadpoolctl import threadpool_info
    openmp = sorted({entry["filepath"] for entry in threadpool_info()
                     if entry.get("user_api") == "openmp"})
    print(f"OpenMP libraries loaded: {len(openmp)}")
    for path in openmp:
        print(f"  {path}")

    failed = 0
    for name, passed, detail in results:
        failed += not passed
        print(f"{'PASS' if passed else 'FAIL'} {name} ({detail})")
    if failed:
        print(f"{failed} step(s) failed.", file=sys.stderr)
        return 1
    print("All modelling libraries work together in one process.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
