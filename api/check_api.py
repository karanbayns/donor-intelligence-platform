"""Check the scoring API, without starting a server (M3-02).

Run from the repository root, with the database running:

    uv run --env-file .env python -m api.check_api

Starts the application in this process with FastAPI's test client, which runs the same
startup as the server, and checks every endpoint: the health report, the fields and value
ranges of a score, the training-data flag, the mailing rule, the order of a ranking, and
the error responses. If the test evaluation has run (model/evaluate.py), it also checks
that the API's scores for validation donors equal the recorded test predictions of the
same model version, which is the issue's "Done when" condition. A check that cannot run,
because no entered donor exists or the test evaluation has not run, is reported as SKIP.
Prints counts and PASS, FAIL, or SKIP only. Exits with 1 if a check fails.
"""

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from agent.db import connect
from api.main import app
from api.scoring import is_valid_probability

MODELS_DIR = Path("models")
results: list[tuple[str, str, str]] = []


def record(name: str, outcome, detail: str = "") -> None:
    if outcome is None:
        status = "SKIP"
    else:
        status = "PASS" if outcome else "FAIL"
    results.append((status, name, detail))


def entered_donor_key() -> int | None:
    connection = connect()
    try:
        cursor = connection.cursor()
        cursor.execute("SELECT TOP (1) controln FROM mart.donor_profile WHERE sample = 'entered' ORDER BY controln;")
        row = cursor.fetchone()
    finally:
        connection.close()
    return int(row[0]) if row else None


def main() -> int:
    with TestClient(app) as client:
        service = app.state.service
        health = client.get("/health")
        body = health.json()
        record("The health endpoint reports the selected model and the donors scored",
               health.status_code == 200 and body["model"] == service.selection["model"]
               and body["donors_scored"] == {"learning": 95_412, "validation": 96_367},
               f"{body.get('model')} version {body.get('model_version')}")

        validation = service.scores[service.scores["sample"] == "validation"].index[:5]
        learning = service.scores[service.scores["sample"] == "learning"].index[:5]
        replies = {int(key): client.get(f"/donors/{int(key)}/score") for key in [*validation, *learning]}
        scores = {key: reply.json() for key, reply in replies.items()}
        record("A donor's score has every field, a probability from 0 to 1, and a decile from 1 to 10",
               all(reply.status_code == 200 for reply in replies.values())
               and all(is_valid_probability(s["probability"]) and 1 <= s["decile"] <= 10 for s in scores.values()),
               f"{len(scores)} donors")
        record("The API returns the score computed at startup",
               all(scores[key]["probability"] == float(service.scores.loc[key, "probability"]) for key in scores))
        record("Learning donors are flagged as in the training data, validation donors are not",
               all(scores[int(key)]["in_training_data"] for key in learning)
               and not any(scores[int(key)]["in_training_data"] for key in validation))
        record("The mailing flag follows the rule of D11",
               all(s["mail"] == (s["probability"] >= service.threshold) for s in scores.values()),
               f"cut-off {service.threshold:.2%}")

        ranking = client.get("/rankings", params={"sample": "validation", "top": 25}).json()["scores"]
        probabilities = [entry["probability"] for entry in ranking]
        record("A ranking returns the requested number of donors, highest score first, all in decile 1",
               len(ranking) == 25 and probabilities == sorted(probabilities, reverse=True)
               and all(entry["decile"] == 1 and entry["sample"] == "validation" for entry in ranking))

        record("An unknown key returns 404", client.get("/donors/999999999/score").status_code == 404)
        key = entered_donor_key()
        if key is None:
            record("An entered donor is declined with 422 and a reason", None,
                   "no entered donor exists; run agent.check_donor_tool to add one")
        else:
            reply = client.get(f"/donors/{key}/score")
            record("An entered donor is declined with 422 and a reason",
                   reply.status_code == 422 and "gift history" in reply.json()["detail"], f"key {key}")
        record("An invalid sample or size returns 422",
               client.get("/rankings", params={"sample": "entered"}).status_code == 422
               and client.get("/rankings", params={"top": 0}).status_code == 422
               and client.get("/rankings", params={"top": 1001}).status_code == 422)

        kind = service.selection["model"]
        predictions = MODELS_DIR / f"test_predictions_{kind}.csv"
        if not predictions.exists():
            record("Validation scores equal the recorded test predictions", None,
                   "the test evaluation has not run yet (model/evaluate.py)")
        else:
            recorded_version = json.loads(predictions.with_suffix(".json").read_text(encoding="utf-8"))["model_version"]
            saved = pd.read_csv(predictions, index_col="controln")["score"]
            served = service.scores.loc[service.scores["sample"] == "validation", "probability"].reindex(saved.index)
            record("Validation scores equal the recorded test predictions",
                   recorded_version == service.selection["version"] and not served.isna().any()
                   and np.array_equal(served.to_numpy(), saved.to_numpy()),
                   f"{len(saved):,} donors, version {recorded_version}")

    failed = 0
    for status, name, detail in results:
        failed += status == "FAIL"
        print(f"{status} {name}" + (f" ({detail})" if detail else ""))
    if failed:
        print(f"{failed} check(s) failed.", file=sys.stderr)
        return 1
    print("The scoring API works.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
