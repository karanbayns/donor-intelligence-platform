"""Model features for the propensity model (M3-01).

load_donors() reads mart.donor_profile and mart.donor_rfa_asof, joined on controln, for
the requested samples. build_features() turns those columns into one row of features per
donor. Both the training script and the scoring API (M3-02) call these two functions, so
they compute the features in exactly the same way.

build_features() applies only fixed steps, which learn nothing from the data: dates become
months before the donor's 97NK mailing, X-or-NULL flags become 1 or 0, domain and rfa_2 are
split into their parts, and a flag marks a min_gift_amount of 0. Steps that learn from the
data, such as filling missing values, grouping rare categories, and encoding, belong in the
model pipeline, so that they are fitted on the learning sample and saved with the model.

The features use only the mart views, so they follow the mart's leakage rules
(docs/data_profile.md, section 7). The decisions behind them are D9 in docs/decisions.md.
"""

from dataclasses import dataclass
from decimal import Decimal

import numpy as np
import pandas as pd

SAMPLES = ("learning", "validation")

# Columns read from the mart. prediction_date and rfa_2 are used only to derive features.
PROFILE_COLUMNS = (
    "origin_date", "osource", "tcode", "state", "mailcode", "chapter_region_code", "noexch",
    "recinhse", "recp3", "recpgvg", "recsweep", "mdmaud", "domain", "cluster", "age",
    "ageflag", "homeownr", "child03", "child07", "child12", "child18", "numchld", "income",
    "gender", "wealth1", "hit", "datasrce", "solp3", "solih", "major", "wealth2", "geocode",
    "pepstrfl", "hphone_d", "cluster2", "geocode2", "first_gift_date", "second_gift_date",
    "timelag", "last_gift_date", "last_gift_amount", "max_gift_date", "max_gift_amount",
    "min_gift_date", "min_gift_amount", "last_promotion_date", "cardpm12", "numprm12",
)
RFA_COLUMNS = (
    "prediction_date", "rfa_2", "gifts_total", "amount_total", "avg_gift_amount",
    "min_gift_amount_asof", "gifts_12m", "amount_12m", "gifts_24m", "amount_24m",
    "gifts_36m", "amount_36m", "last_gift_amount_asof", "months_since_last_gift",
    "avg_months_between_gifts", "promotions_received", "response_rate",
)
# Excluded from the features (D9): controln and sample are the key and the split; zip has
# about 20,000 values and state carries the geography; birth_date duplicates age;
# last_gift_date_asof is covered by months_since_last_gift.


@dataclass(frozen=True)
class Feature:
    name: str
    kind: str  # numeric, flag, or categorical
    source: str  # the mart column or columns it comes from
    description: str


# Dates converted to whole months before the donor's 97NK mailing month (prediction_date).
MONTH_FEATURES = {
    "months_since_origin": ("origin_date", "Months from the origin date (ODATEDW) to the 97NK mailing"),
    "months_since_first_gift": ("first_gift_date", "Months from the first gift (FISTDATE) to the 97NK mailing"),
    "months_since_second_gift": ("second_gift_date", "Months from the second gift (NEXTDATE) to the 97NK mailing"),
    "months_since_last_gift_file": ("last_gift_date", "Months from the most recent gift in the files (LASTDATE) to the 97NK mailing"),
    "months_since_max_gift": ("max_gift_date", "Months from the largest gift (MAXRDATE) to the 97NK mailing"),
    "months_since_min_gift": ("min_gift_date", "Months from the smallest gift (MINRDATE) to the 97NK mailing"),
    "months_since_last_promotion": ("last_promotion_date", "Months from the most recent promotion received (MAXADATE) to the 97NK mailing"),
}
NUMERIC_COLUMNS = {
    "age": "Age in years",
    "numchld": "Number of children",
    "income": "Household income category, 1 to 7",
    "wealth1": "Wealth rating, 0 to 9",
    "wealth2": "Wealth rating within the donor's state, 0 to 9",
    "hit": "Number of known responses to other mail order offers",
    "timelag": "Months between the first and second gifts",
    "cardpm12": "Card promotions received from March 1996 to February 1997",
    "numprm12": "Promotions received from March 1996 to February 1997",
    "hphone_d": "1 if a published home phone number exists",
    "last_gift_amount": "Most recent gift amount in the files (LASTGIFT)",
    "max_gift_amount": "Largest gift amount in the files (MAXRAMNT)",
    "min_gift_amount": "Smallest gift amount in the files (MINRAMNT), kept as supplied",
    "gifts_total": "Gifts in mart.gift_history before the 97NK mailing",
    "amount_total": "Dollar total of those gifts",
    "avg_gift_amount": "Average of those gifts",
    "min_gift_amount_asof": "Smallest of those gifts",
    "gifts_12m": "Gifts in the 12 months before the 97NK mailing",
    "amount_12m": "Dollar total of gifts in the 12 months before the 97NK mailing",
    "gifts_24m": "Gifts in the 24 months before the 97NK mailing",
    "amount_24m": "Dollar total of gifts in the 24 months before the 97NK mailing",
    "gifts_36m": "Gifts in the 36 months before the 97NK mailing",
    "amount_36m": "Dollar total of gifts in the 36 months before the 97NK mailing",
    "last_gift_amount_asof": "Most recent gift amount in mart.gift_history",
    "months_since_last_gift": "Months from the most recent gift in mart.gift_history to the 97NK mailing",
    "avg_months_between_gifts": "Average months between consecutive gifts",
    "promotions_received": "Promotions with field suffix 3 or higher mailed before the 97NK mailing",
    "response_rate": "Gifts divided by promotions received",
}
FLAG_COLUMNS = {
    "recinhse": "1 if the donor has given to the in-house program",
    "recp3": "1 if the donor has given to the P3 program",
    "recpgvg": "1 if a planned giving record",
    "recsweep": "1 if a sweepstakes record",
    "major": "1 if a major donor",
    "pepstrfl": "1 if the donor has PEP Star RFA status",
}
CATEGORICAL_COLUMNS = {
    "state": "State abbreviation",
    "gender": "Gender code",
    "homeownr": "Home owner flag (H or U)",
    "ageflag": "How age was obtained (E or I)",
    "mailcode": "Mail code: OK, or B for a bad address",
    "chapter_region_code": "PVA or EPVA state (P or E)",
    "noexch": "Do-not-exchange flag (X, 0, or 1)",
    "tcode": "Donor title code",
    "cluster": "Cluster group code, 1 to 53",
    "cluster2": "Classic cluster code, 1 to 62",
    "datasrce": "Source of the overlay data, 1 to 3",
    "geocode": "Level of geography matched to the census data",
    "geocode2": "County size code, A to D",
    "solp3": "Solicitation limit for the P3 program",
    "solih": "Solicitation limit for the in-house program",
    "child03": "Presence of children aged 0 to 3 (B, F, or M)",
    "child07": "Presence of children aged 4 to 7 (B, F, or M)",
    "child12": "Presence of children aged 8 to 12 (B, F, or M)",
    "child18": "Presence of children aged 13 to 18 (B, F, or M)",
    "mdmaud": "Major Donor Matrix code",
    "osource": "Code of the list the donor was acquired from",
}

FEATURES: tuple[Feature, ...] = (
    *(Feature(name, "numeric", source, text) for name, (source, text) in MONTH_FEATURES.items()),
    *(Feature(name, "numeric", name, text) for name, text in NUMERIC_COLUMNS.items()),
    Feature("min_gift_amount_is_zero", "flag", "min_gift_amount",
            "1 if min_gift_amount is 0, a value whose meaning is unresolved"),
    *(Feature(name, "flag", name, text) for name, text in FLAG_COLUMNS.items()),
    *(Feature(name, "categorical", name, text) for name, text in CATEGORICAL_COLUMNS.items()),
    Feature("domain_urbanicity", "categorical", "domain",
            "First character of domain: U urban, C city, S suburban, T town, R rural"),
    Feature("domain_ses", "categorical", "domain",
            "Second character of domain: socio-economic status, 1 highest"),
    Feature("rfa_2_frequency", "categorical", "rfa_2",
            "Second character of rfa_2: frequency code as of the 97NK mailing"),
    Feature("rfa_2_amount", "categorical", "rfa_2",
            "Third character of rfa_2: amount code as of the 97NK mailing"),
)
# The first character of rfa_2 (recency) is the same for every donor in the files, so it
# is not a feature; model/check_features.py confirms that it has a single value.

FEATURE_NAMES = tuple(feature.name for feature in FEATURES)


def names_of_kind(kind: str) -> list[str]:
    return [feature.name for feature in FEATURES if feature.kind == kind]


def load_donors(connection, samples=SAMPLES) -> pd.DataFrame:
    """Read the mart columns for the donors in the given samples, one row per donor.

    The join with mart.donor_rfa_asof keeps only donors with a 97NK mailing, so donors
    entered through the agent are never included.
    """
    samples = tuple(samples)
    unknown = set(samples) - set(SAMPLES)
    if not samples or unknown:
        raise ValueError(f"samples must be taken from {SAMPLES}; got {samples}")
    columns = (["p.controln", "p.sample"] + [f"p.{name}" for name in PROFILE_COLUMNS]
               + [f"r.{name}" for name in RFA_COLUMNS])
    placeholders = ", ".join(["%s"] * len(samples))
    sql = (f"SELECT {', '.join(columns)} FROM mart.donor_profile AS p "
           "JOIN mart.donor_rfa_asof AS r ON r.controln = p.controln "
           f"WHERE p.sample IN ({placeholders}) ORDER BY p.controln;")
    cursor = connection.cursor()
    cursor.execute(sql, samples)
    names = [description[0] for description in cursor.description]
    rows = cursor.fetchall()
    raw = pd.DataFrame.from_records(rows, columns=names)
    # Decimal amounts become floats; the model works in floating point.
    for name in raw.columns:
        if raw[name].map(lambda value: isinstance(value, Decimal)).any():
            raw[name] = raw[name].map(lambda value: float(value) if value is not None else np.nan)
    return raw


def months_before(dates: pd.Series, prediction: pd.Series) -> pd.Series:
    """Whole calendar months from each date to the prediction month; NaN when missing."""
    dates = pd.to_datetime(dates, errors="raise")
    prediction = pd.to_datetime(prediction, errors="raise")
    months = (prediction.dt.year - dates.dt.year) * 12 + (prediction.dt.month - dates.dt.month)
    return months.astype("float64")


def category_text(value):
    """Return a value as text without surrounding spaces, or NaN if it is missing or empty.

    Whole numbers stored as floats (a column of integers with NULLs) become "13", not "13.0".
    """
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return np.nan
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value).strip()
    return text if text else np.nan


def as_category_text(values: pd.Series) -> pd.Series:
    return values.map(category_text).astype(object)


def build_features(raw: pd.DataFrame) -> pd.DataFrame:
    """Return one row of features per donor, indexed by controln, in FEATURE_NAMES order."""
    features = pd.DataFrame(index=pd.Index(raw["controln"].astype("int64"), name="controln"))
    raw = raw.set_index(features.index)

    for name, (source, _) in MONTH_FEATURES.items():
        features[name] = months_before(raw[source], raw["prediction_date"])
    for name in NUMERIC_COLUMNS:
        features[name] = pd.to_numeric(raw[name], errors="raise").astype("float64")
    features["min_gift_amount_is_zero"] = (features["min_gift_amount"] == 0).astype("int64")
    for name in FLAG_COLUMNS:
        features[name] = (as_category_text(raw[name]) == "X").astype("int64")

    for name in CATEGORICAL_COLUMNS:
        features[name] = as_category_text(raw[name])
    # A single space in mailcode means the address is OK (D4), so it is a value, not missing.
    features["mailcode"] = raw["mailcode"].map(
        lambda value: "OK" if value is not None and str(value).strip() == "" else value).astype(object)

    domain = as_category_text(raw["domain"])
    features["domain_urbanicity"] = domain.str[0].astype(object)
    features["domain_ses"] = domain.str[1].astype(object)
    rfa = as_category_text(raw["rfa_2"])
    features["rfa_2_frequency"] = rfa.str[1].astype(object)
    features["rfa_2_amount"] = rfa.str[2].astype(object)

    for name in names_of_kind("categorical"):
        features[name] = features[name].where(features[name].notna(), np.nan).astype(object)
    return features[list(FEATURE_NAMES)]
