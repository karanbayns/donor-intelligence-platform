"""Score donors with the selected propensity model (M3-02).

ScoringService does all its work at startup:

1. Reads models/selected_model.json, written by model/train.py under the selection rule
   of docs/decisions.md, D13, and loads that model. It refuses to start if the model file's
   version differs from the selected version, which would mean the file was replaced after
   the selection.
2. Reads the features of every donor from the mart views (learning and validation samples) as
   agent_reader, with model/features.py, exactly as in training and evaluation.
3. Scores every donor once, in memory, and ranks the donors within each sample.
4. Computes the mailing rule of D11 from the average gift of learning-sample responders.

Requests are then answered from memory, so every score comes from the loaded model, and
nothing is written to the database (D14). Learning-sample donors were used to train the
model, so their scores are flagged as in the training data. Entered donors have no gift
history or 97NK mailing, so their features cannot be built, and they are declined.

The model's library (scikit-learn, LightGBM, XGBoost, or PyTorch) is loaded when the model
file is read, so a process that uses this service loads only the selected model's library
(D10).
"""

import json
import math
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from agent.db import connect
from model.evaluate import MAILING_COST
from model.features import FEATURE_NAMES, SAMPLES, build_features, load_donors

MODELS_DIR = Path("models")
LOAD_TIMEOUT_SECONDS = 300
MAX_RANKING = 1000


class ScoringUnavailable(Exception):
    """The service cannot start: no model is selected, or the model files disagree."""


class DonorNotFound(Exception):
    """No donor has this key."""


class DonorNotScorable(Exception):
    """The donor exists but cannot be scored; the message gives the reason."""


@dataclass(frozen=True)
class DonorScore:
    controln: int
    sample: str
    in_training_data: bool
    probability: float
    decile: int  # within the donor's sample; 1 holds the 10% with the highest scores
    mail: bool  # whether the mailing rule of D11 would mail this donor
    model: str
    model_version: str

    def to_dict(self) -> dict:
        return asdict(self)


class ScoringService:
    def __init__(self, models_dir: Path = MODELS_DIR):
        import joblib  # loading the model file imports the model's own library

        selection_path = models_dir / "selected_model.json"
        if not selection_path.exists():
            raise ScoringUnavailable(f"{selection_path} does not exist: no model has been selected. "
                                     "Train all four models with model/train.py first.")
        self.selection = json.loads(selection_path.read_text(encoding="utf-8"))
        kind = self.selection["model"]
        self.metadata = json.loads((models_dir / f"propensity_{kind}.json").read_text(encoding="utf-8"))
        if self.metadata["version"] != self.selection["version"]:
            raise ScoringUnavailable(
                f"The selected model is {kind} version {self.selection['version']}, but "
                f"models/propensity_{kind}.json is version {self.metadata['version']}: the model was "
                "replaced after the selection. Rerun model/train.py so that the selection is made again.")
        if self.metadata["features"] != list(FEATURE_NAMES):
            raise ScoringUnavailable("The selected model's feature list differs from model/features.py.")
        model = joblib.load(models_dir / f"propensity_{kind}.joblib")

        connection = connect(query_timeout_seconds=LOAD_TIMEOUT_SECONDS)
        try:
            raw = load_donors(connection, samples=SAMPLES)
            cursor = connection.cursor()
            cursor.execute("SELECT AVG(target_d) FROM mart.training_labels "
                           "WHERE sample = 'learning' AND target_b = 1;")
            self.average_gift = float(cursor.fetchone()[0])
        finally:
            connection.close()
        features = build_features(raw)
        samples = raw.set_index(raw["controln"].astype("int64"))["sample"].loc[features.index]

        scores = pd.DataFrame({"sample": samples, "probability": model.predict_proba(features)[:, 1]})
        scores["rank"] = scores.groupby("sample")["probability"].rank(method="first", ascending=False).astype("int64")
        sizes = scores["sample"].map(scores["sample"].value_counts())
        scores["decile"] = np.ceil(scores["rank"] * 10 / sizes).astype("int64")
        self.threshold = MAILING_COST / self.average_gift
        self.scores = scores
        self.loaded_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    def _result(self, controln: int, row) -> DonorScore:
        return DonorScore(controln=int(controln), sample=row["sample"], in_training_data=row["sample"] == "learning",
                          probability=float(row["probability"]), decile=int(row["decile"]),
                          mail=bool(row["probability"] >= self.threshold), model=self.selection["model"],
                          model_version=self.selection["version"])

    def score(self, controln: int) -> DonorScore:
        if controln in self.scores.index:
            return self._result(controln, self.scores.loc[controln])
        connection = connect()
        try:
            cursor = connection.cursor()
            cursor.execute("SELECT sample FROM mart.donor_profile WHERE controln = %s;", (int(controln),))
            row = cursor.fetchone()
        finally:
            connection.close()
        if row is None:
            raise DonorNotFound(f"No donor has the key {controln}.")
        if row[0] == "entered":
            raise DonorNotScorable(
                f"Donor {controln} was entered through the agent. The model needs a gift history and a "
                "97NK mailing, and entered donors have neither, so they cannot be scored.")
        raise DonorNotScorable(f"Donor {controln} is in the {row[0]} sample but has no score.")

    def rank(self, sample: str, top: int) -> list[DonorScore]:
        if sample not in SAMPLES:
            raise ValueError(f"sample must be one of {SAMPLES}")
        if not 1 <= top <= MAX_RANKING:
            raise ValueError(f"top must be between 1 and {MAX_RANKING}")
        chosen = self.scores[self.scores["sample"] == sample].sort_values(["rank"]).head(top)
        return [self._result(controln, row) for controln, row in chosen.iterrows()]

    def health(self) -> dict:
        counts = self.scores["sample"].value_counts().to_dict()
        return {"status": "ok", "model": self.selection["model"], "model_version": self.selection["version"],
                "selection_rule": self.selection["rule"], "selected_at": self.selection["selected_at"],
                "calibrated": self.metadata.get("calibration") is not None,
                "donors_scored": {sample: int(counts.get(sample, 0)) for sample in SAMPLES},
                "mailing_threshold": round(self.threshold, 6),
                "average_learning_gift": round(self.average_gift, 2), "loaded_at": self.loaded_at}


def is_valid_probability(value: float) -> bool:
    return isinstance(value, float) and math.isfinite(value) and 0.0 <= value <= 1.0
