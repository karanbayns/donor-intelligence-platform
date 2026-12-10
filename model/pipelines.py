"""The four propensity model pipelines and their tuning spaces (M3-01).

- logistic: log1p for skewed amounts and counts, median filling with an indicator for each
  filled value, scaling, one-hot encoding with rare categories grouped, and logistic
  regression. This is the baseline.
- lightgbm and xgboost: rare categories grouped into one "infrequent" category, with
  missing values and categories handled natively by the library, and early stopping on the
  number of trees.
- neural: the same encoded input as logistic regression, and a feed-forward network in
  PyTorch (model/neural.py), with early stopping on the number of epochs.

Each pipeline holds every step that learns from the data, so cross-validation fits those
steps inside each fold, and the saved model applies exactly what was learned.

On macOS, PyTorch and LightGBM cannot share one process (docs/decisions.md, D10), so
LightGBM, XGBoost, and PyTorch are imported only inside the code of their own model, and
model/train.py trains each model in its own process.

Every model has a setting "balanced": False trains on the data as it is, and True gives
the responders the weight of the non-responders (class_weight, scale_pos_weight, or
pos_weight). Optuna chooses it; a model trained with True is calibrated afterwards.
"""

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, ClassifierMixin, TransformerMixin
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer, OneHotEncoder, StandardScaler

from model.features import names_of_kind

RANDOM_SEED = 1998
MODEL_KINDS = ("logistic", "lightgbm", "xgboost", "neural")
# A category with fewer donors than this in the training data is grouped as "infrequent".
MIN_CATEGORY_DONORS = 50
# At most this many categories per feature are kept, including the infrequent group.
MAX_CATEGORIES = 250
# The share of the training data held back for early stopping (tree models and network).
EARLY_STOPPING_FRACTION = 0.1
EARLY_STOPPING_ROUNDS = 100
MAX_TREES = 5000

NUMERIC = names_of_kind("numeric")
FLAGS = names_of_kind("flag")
CATEGORICAL = names_of_kind("categorical")
# Non-negative amounts and counts with long right tails: log1p for the logistic and neural models.
LOG_COLUMNS = [name for name in NUMERIC
               if "amount" in name or name.startswith("gifts_") or name in ("hit", "promotions_received")]
OTHER_NUMERIC = [name for name in NUMERIC if name not in LOG_COLUMNS]

# Trials and time limit for each model's Optuna study.
TRIALS = {"logistic": 30, "lightgbm": 40, "xgboost": 40, "neural": 20}
TIME_LIMIT_MINUTES = 20

# Version of each model's search space. Version 2 widened the ranges in which the first
# search chose a value at or near the edge: LightGBM learning_rate (from 0.005 down to 0.001)
# and colsample_bytree (from 0.4 down to 0.1), XGBoost reg_alpha (from 10 up to 100), and the
# neural network's weight_decay (from 0.01 up to 0.1); MAX_TREES rose from 2000 to 5000, so
# that a smaller learning rate is not cut short. A new version starts a new Optuna study.
SEARCH_VERSION = {"logistic": 1, "lightgbm": 2, "xgboost": 2, "neural": 2}


def responder_weight(target) -> float:
    """The weight that makes the responders count as much as the non-responders."""
    target = np.asarray(target)
    return float((target == 0).sum() / (target == 1).sum())


class RareCategoryGrouper(BaseEstimator, TransformerMixin):
    """Group rare categories, and return the categorical columns as pandas categories.

    Learns the categories with at least MIN_CATEGORY_DONORS donors (at most MAX_CATEGORIES - 1)
    from the training data. Any other value, including one never seen in training, becomes
    "infrequent"; a missing value stays missing. Numeric and flag columns pass through as
    floats. The category list is fixed at fit time, so the codes the tree libraries see are
    the same in training and scoring.
    """

    def __init__(self, columns=CATEGORICAL, min_count=MIN_CATEGORY_DONORS, max_categories=MAX_CATEGORIES):
        self.columns = columns
        self.min_count = min_count
        self.max_categories = max_categories

    def fit(self, features: pd.DataFrame, target=None):
        self.kept_ = {}
        for name in self.columns:
            counts = features[name].dropna().value_counts()
            frequent = counts[counts >= self.min_count].index[: self.max_categories - 1]
            self.kept_[name] = sorted(str(value) for value in frequent)
        self.feature_names_in_ = np.asarray(features.columns, dtype=object)
        return self

    def transform(self, features: pd.DataFrame) -> pd.DataFrame:
        result = features.copy()
        for name in features.columns:
            if name in self.kept_:
                kept = self.kept_[name]
                values = features[name].map(
                    lambda value: value if not isinstance(value, str) else (value if value in kept else "infrequent"))
                result[name] = pd.Categorical(values, categories=kept + ["infrequent"])
            else:
                result[name] = features[name].astype("float64")
        return result

    def get_feature_names_out(self, input_features=None):
        return self.feature_names_in_


def encoded_input(dense: bool) -> ColumnTransformer:
    """The input of the logistic and neural models: log1p, filling, scaling, and one-hot encoding."""
    log_numbers = Pipeline([
        ("log1p", FunctionTransformer(np.log1p, feature_names_out="one-to-one")),
        ("fill", SimpleImputer(strategy="median", add_indicator=True)),
        ("scale", StandardScaler()),
    ])
    numbers = Pipeline([
        ("fill", SimpleImputer(strategy="median", add_indicator=True)),
        ("scale", StandardScaler()),
    ])
    categories = Pipeline([
        ("fill", SimpleImputer(strategy="constant", fill_value="missing")),
        ("encode", OneHotEncoder(handle_unknown="infrequent_if_exist", min_frequency=MIN_CATEGORY_DONORS,
                                 sparse_output=not dense)),
    ])
    return ColumnTransformer([
        ("log_numbers", log_numbers, LOG_COLUMNS),
        ("numbers", numbers, OTHER_NUMERIC),
        ("flags", "passthrough", FLAGS),
        ("categories", categories, CATEGORICAL),
    ], sparse_threshold=0.0 if dense else 0.3)


class EarlyStoppedBoosting(BaseEstimator, ClassifierMixin):
    """LightGBM or XGBoost, with early stopping on a stratified share of the training data.

    Without fixed_trees, fit() holds back EARLY_STOPPING_FRACTION of the data it is given,
    trains up to MAX_TREES trees on the rest, and stops when the held-back ROC AUC has not
    improved for EARLY_STOPPING_ROUNDS trees. This is how every fold model and every tuning
    trial is fitted.

    With fixed_trees, fit() trains exactly that many trees on all the data it is given, with
    no held-back split. model/train.py fits the final model this way, with the median number
    of trees chosen by the five fold models, so that the final model is sized like the models
    whose out-of-fold scores were evaluated and calibrated, rather than by one random split
    (docs/decisions.md, D16).
    """

    def __init__(self, library="lightgbm", settings=None, balanced=False, random_state=RANDOM_SEED,
                 fixed_trees=None):
        self.library = library
        self.settings = settings
        self.balanced = balanced
        self.random_state = random_state
        self.fixed_trees = fixed_trees

    def fit(self, features: pd.DataFrame, target):
        target = np.asarray(target)
        settings = dict(self.settings or {})
        if self.fixed_trees is not None:
            return self._fit_fixed(features, target, settings, int(self.fixed_trees))
        train_x, stop_x, train_y, stop_y = train_test_split(
            features, target, test_size=EARLY_STOPPING_FRACTION, stratify=target,
            random_state=self.random_state)
        if self.library == "lightgbm":
            import lightgbm
            self.model_ = lightgbm.LGBMClassifier(
                n_estimators=MAX_TREES, random_state=self.random_state, n_jobs=-1, verbose=-1,
                class_weight="balanced" if self.balanced else None, **settings)
            self.model_.fit(train_x, train_y, eval_X=(stop_x,), eval_y=(stop_y,), eval_metric="auc",
                            callbacks=[lightgbm.early_stopping(EARLY_STOPPING_ROUNDS, verbose=False)])
            self.trees_ = int(self.model_.best_iteration_)
        elif self.library == "xgboost":
            import xgboost
            self.model_ = xgboost.XGBClassifier(
                n_estimators=MAX_TREES, tree_method="hist", enable_categorical=True,
                eval_metric="auc", early_stopping_rounds=EARLY_STOPPING_ROUNDS,
                random_state=self.random_state, n_jobs=-1,
                scale_pos_weight=responder_weight(train_y) if self.balanced else 1.0, **settings)
            self.model_.fit(train_x, train_y, eval_set=[(stop_x, stop_y)], verbose=False)
            self.trees_ = int(self.model_.best_iteration) + 1
        else:
            raise ValueError(f"unknown library {self.library}")
        self.classes_ = self.model_.classes_
        return self

    def _fit_fixed(self, features: pd.DataFrame, target, settings: dict, trees: int):
        if trees < 1:
            raise ValueError(f"fixed_trees must be at least 1, not {trees}")
        if self.library == "lightgbm":
            import lightgbm
            self.model_ = lightgbm.LGBMClassifier(
                n_estimators=trees, random_state=self.random_state, n_jobs=-1, verbose=-1,
                class_weight="balanced" if self.balanced else None, **settings)
        elif self.library == "xgboost":
            import xgboost
            self.model_ = xgboost.XGBClassifier(
                n_estimators=trees, tree_method="hist", enable_categorical=True,
                random_state=self.random_state, n_jobs=-1,
                scale_pos_weight=responder_weight(target) if self.balanced else 1.0, **settings)
        else:
            raise ValueError(f"unknown library {self.library}")
        self.model_.fit(features, target)
        self.trees_ = trees
        self.classes_ = self.model_.classes_
        return self

    def predict_proba(self, features: pd.DataFrame) -> np.ndarray:
        return self.model_.predict_proba(features)


class PlattCalibrated(BaseEstimator, ClassifierMixin):
    """A fitted model followed by a sigmoid (Platt) calibration of its scores.

    The calibration maps logit(score) to a probability with a one-feature logistic
    regression, fitted by model/train.py on out-of-fold scores, so it never sees a donor's
    own fold.
    """

    def __init__(self, model=None, slope=1.0, intercept=0.0):
        self.model = model
        self.slope = slope
        self.intercept = intercept

    @staticmethod
    def fit_calibration(scores, target) -> tuple[float, float]:
        logits = logit(scores).reshape(-1, 1)
        calibration = LogisticRegression(C=1e6, max_iter=1000).fit(logits, np.asarray(target))
        return float(calibration.coef_[0, 0]), float(calibration.intercept_[0])

    def calibrate(self, scores) -> np.ndarray:
        return 1.0 / (1.0 + np.exp(-(self.slope * logit(scores) + self.intercept)))

    def predict_proba(self, features) -> np.ndarray:
        positive = self.calibrate(self.model.predict_proba(features)[:, 1])
        return np.column_stack([1.0 - positive, positive])

    @property
    def classes_(self):
        return self.model.classes_


def logit(scores) -> np.ndarray:
    scores = np.clip(np.asarray(scores, dtype="float64"), 1e-7, 1 - 1e-7)
    return np.log(scores / (1 - scores))


def suggest_settings(kind: str, trial) -> dict:
    """Optuna's suggested settings for one trial of the given model."""
    settings = {"balanced": trial.suggest_categorical("balanced", [False, True])}
    if kind == "logistic":
        settings["C"] = trial.suggest_float("C", 1e-4, 10.0, log=True)
    elif kind == "lightgbm":
        settings.update(
            learning_rate=trial.suggest_float("learning_rate", 0.001, 0.2, log=True),
            num_leaves=trial.suggest_int("num_leaves", 8, 128, log=True),
            min_child_samples=trial.suggest_int("min_child_samples", 10, 400, log=True),
            colsample_bytree=trial.suggest_float("colsample_bytree", 0.1, 1.0),
            subsample=trial.suggest_float("subsample", 0.5, 1.0),
            subsample_freq=1,
            reg_alpha=trial.suggest_float("reg_alpha", 1e-3, 10.0, log=True),
            reg_lambda=trial.suggest_float("reg_lambda", 1e-3, 10.0, log=True),
        )
    elif kind == "xgboost":
        settings.update(
            learning_rate=trial.suggest_float("learning_rate", 0.005, 0.2, log=True),
            max_depth=trial.suggest_int("max_depth", 2, 8),
            min_child_weight=trial.suggest_float("min_child_weight", 1.0, 100.0, log=True),
            colsample_bytree=trial.suggest_float("colsample_bytree", 0.4, 1.0),
            subsample=trial.suggest_float("subsample", 0.5, 1.0),
            reg_alpha=trial.suggest_float("reg_alpha", 1e-3, 100.0, log=True),
            reg_lambda=trial.suggest_float("reg_lambda", 1e-3, 10.0, log=True),
        )
    elif kind == "neural":
        settings.update(
            hidden_layers=trial.suggest_int("hidden_layers", 1, 3),
            width=trial.suggest_int("width", 32, 256, log=True),
            dropout=trial.suggest_float("dropout", 0.0, 0.5),
            learning_rate=trial.suggest_float("learning_rate", 1e-4, 1e-2, log=True),
            weight_decay=trial.suggest_float("weight_decay", 1e-6, 1e-1, log=True),
        )
    else:
        raise ValueError(f"unknown model {kind}")
    return settings


def build_pipeline(kind: str, settings: dict, fixed_size: int | None = None) -> Pipeline:
    """The unfitted pipeline of the given model, with the given settings.

    fixed_size, if given, is the number of trees (LightGBM, XGBoost) or epochs (neural
    network) to train on all the data, without early stopping; logistic regression has no
    such size, so it must be None there.
    """
    settings = dict(settings)
    balanced = settings.pop("balanced")
    if kind == "logistic":
        if fixed_size is not None:
            raise ValueError("logistic regression has no number of trees or epochs to fix")
        model = LogisticRegression(C=settings["C"], class_weight="balanced" if balanced else None,
                                   max_iter=5000)
        return Pipeline([("prepare", encoded_input(dense=False)), ("model", model)])
    if kind in ("lightgbm", "xgboost"):
        return Pipeline([("prepare", RareCategoryGrouper()),
                         ("model", EarlyStoppedBoosting(library=kind, settings=settings, balanced=balanced,
                                                       fixed_trees=fixed_size))])
    if kind == "neural":
        from model.neural import NeuralNetworkClassifier  # imports PyTorch
        return Pipeline([("prepare", encoded_input(dense=True)),
                         ("model", NeuralNetworkClassifier(balanced=balanced, random_state=RANDOM_SEED,
                                                           fixed_epochs=fixed_size, **settings))])
    raise ValueError(f"unknown model {kind}")
