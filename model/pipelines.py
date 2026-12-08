"""The two propensity model pipelines (M3-01).

Each pipeline holds every step that learns from the data, so cross-validation fits those
steps inside each fold, and the saved model applies exactly what was learned:

- logistic_pipeline(): log1p for skewed amounts and counts, median filling with an
  indicator column for each filled value, scaling, one-hot encoding with rare categories
  grouped, and logistic regression. This is the baseline.
- boosting_pipeline(): rare categories grouped and encoded as integers, then scikit-learn's
  histogram gradient boosting, which handles missing values and categories natively, with
  early stopping on the number of trees. This is the main model.

Both take the output of model/features.py build_features(). The decisions are D8 and D9
in docs/decisions.md.
"""

import numpy as np
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer, OneHotEncoder, OrdinalEncoder, StandardScaler

from model.features import names_of_kind

RANDOM_SEED = 1998
# A category with fewer donors than this in the training data is grouped as "infrequent".
MIN_CATEGORY_DONORS = 50
# Histogram gradient boosting accepts at most 255 categories per feature; this keeps a
# margin, and also covers the infrequent group.
MAX_CATEGORIES = 250

NUMERIC = names_of_kind("numeric")
FLAGS = names_of_kind("flag")
CATEGORICAL = names_of_kind("categorical")
# Non-negative amounts and counts with long right tails: log1p for the linear model only.
LOG_COLUMNS = [name for name in NUMERIC
               if "amount" in name or name.startswith("gifts_") or name in ("hit", "promotions_received")]
OTHER_NUMERIC = [name for name in NUMERIC if name not in LOG_COLUMNS]


def logistic_pipeline(C: float = 1.0) -> Pipeline:
    """The baseline: regularized logistic regression on encoded, scaled features."""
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
        ("encode", OneHotEncoder(handle_unknown="infrequent_if_exist",
                                 min_frequency=MIN_CATEGORY_DONORS)),
    ])
    prepare = ColumnTransformer([
        ("log_numbers", log_numbers, LOG_COLUMNS),
        ("numbers", numbers, OTHER_NUMERIC),
        ("flags", "passthrough", FLAGS),
        ("categories", categories, CATEGORICAL),
    ])
    return Pipeline([
        ("prepare", prepare),
        ("model", LogisticRegression(C=C, max_iter=5000)),
    ])


def boosting_pipeline(**settings) -> Pipeline:
    """The main model: histogram gradient boosting with native missing values and categories."""
    prepare = ColumnTransformer(
        [("categories",
          OrdinalEncoder(min_frequency=MIN_CATEGORY_DONORS, max_categories=MAX_CATEGORIES,
                         handle_unknown="use_encoded_value", unknown_value=np.nan,
                         encoded_missing_value=np.nan),
          CATEGORICAL)],
        remainder="passthrough",
        verbose_feature_names_out=False,
    ).set_output(transform="pandas")
    model = HistGradientBoostingClassifier(
        categorical_features=CATEGORICAL,
        early_stopping=True,
        max_iter=1000,
        random_state=RANDOM_SEED,
        **settings,
    )
    return Pipeline([("prepare", prepare), ("model", model)])


# The settings searched by model/train.py.
LOGISTIC_GRID = {"model__C": [0.001, 0.01, 0.1, 1.0, 10.0]}
BOOSTING_SPACE = {
    "model__learning_rate": [0.02, 0.05, 0.1],
    "model__max_leaf_nodes": [15, 31, 63],
    "model__min_samples_leaf": [20, 50, 100, 200],
    "model__l2_regularization": [0.0, 0.1, 1.0, 10.0],
}
BOOSTING_COMBINATIONS = 20
