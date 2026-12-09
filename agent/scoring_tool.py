"""The agent's scoring tools, which call the scoring API (M3-02).

get_donor_scores returns the scores of up to MAX_KEYS donors, and rank_donors returns the
donors of one sample with the highest scores. Both call the scoring API over HTTP
(api/main.py), so the agent's own process never loads a model library (docs/decisions.md,
D10 and D14). The API's address is SCORING_API_URL, by default http://127.0.0.1:8000. If
the API is not running, the tools return a clear error, and the agent's other tools keep
working.
"""

import os

import httpx

DEFAULT_URL = "http://127.0.0.1:8000"
TIMEOUT_SECONDS = 10
MAX_KEYS = 20
MAX_RANKING = 50
START_COMMAND = "uv run --env-file .env uvicorn api.main:app --host 127.0.0.1 --port 8000"

SCORES_TOOL = {
    "name": "get_donor_scores",
    "description": (
        "Get the propensity scores of specific donors from the scoring API: the predicted probability "
        "of responding to the 97NK mailing, the decile within the donor's sample (1 = the 10% with the "
        "highest scores), whether the mailing rule would mail the donor, and the model and its version. "
        f"At most {MAX_KEYS} donor keys (controln) per call."
    ),
    "input_schema": {
        "type": "object",
        "properties": {"controlns": {"type": "array", "items": {"type": "integer"},
                                     "minItems": 1, "maxItems": MAX_KEYS}},
        "required": ["controlns"],
        "additionalProperties": False,
    },
}
RANK_TOOL = {
    "name": "rank_donors",
    "description": (
        "Get the donors of one sample with the highest propensity scores from the scoring API, best first, "
        "with the same fields as get_donor_scores. Use sample 'validation' for scores the model did not "
        f"train on. At most {MAX_RANKING} donors per call."
    ),
    "input_schema": {
        "type": "object",
        "properties": {"sample": {"type": "string", "enum": ["learning", "validation"]},
                       "top": {"type": "integer", "minimum": 1, "maximum": MAX_RANKING}},
        "required": ["sample", "top"],
        "additionalProperties": False,
    },
}
TOOL_NAMES = {SCORES_TOOL["name"], RANK_TOOL["name"]}


class ScoringUnavailable(Exception):
    """The scoring API could not be reached or answered with an unexpected error."""


class ScoringClient:
    def __init__(self, base_url: str | None = None):
        self.base_url = (base_url or os.environ.get("SCORING_API_URL") or DEFAULT_URL).rstrip("/")

    def _get(self, path: str, params: dict | None = None) -> httpx.Response:
        try:
            return httpx.get(f"{self.base_url}{path}", params=params, timeout=TIMEOUT_SECONDS)
        except httpx.HTTPError as error:
            raise ScoringUnavailable(f"The scoring API at {self.base_url} is not reachable ({type(error).__name__}). "
                                     f"Start it with: {START_COMMAND}") from None

    def scores(self, controlns: list[int]) -> list[dict]:
        """One entry per key: the score, or the API's reason for not scoring the donor."""
        entries = []
        for controln in controlns:
            reply = self._get(f"/donors/{int(controln)}/score")
            if reply.status_code == 200:
                entries.append(reply.json())
            elif reply.status_code in (404, 422):
                entries.append({"controln": int(controln), "error": reply.json().get("detail")})
            else:
                raise ScoringUnavailable(f"The scoring API answered {reply.status_code}.")
        return entries

    def rank(self, sample: str, top: int) -> list[dict]:
        reply = self._get("/rankings", params={"sample": sample, "top": int(top)})
        if reply.status_code != 200:
            raise ScoringUnavailable(f"The scoring API answered {reply.status_code}: {reply.text[:200]}")
        return reply.json()["scores"]

    def run(self, name: str, arguments: dict) -> tuple[dict, list[str]]:
        """Run one tool call; return the result for the model and the model versions that scored it."""
        if name == SCORES_TOOL["name"]:
            keys = arguments.get("controlns") or []
            if not isinstance(keys, list) or not 1 <= len(keys) <= MAX_KEYS:
                raise ValueError(f"controlns must list 1 to {MAX_KEYS} donor keys.")
            entries = self.scores(keys)
        else:
            sample, top = arguments.get("sample"), arguments.get("top")
            if sample not in ("learning", "validation") or not isinstance(top, int) or not 1 <= top <= MAX_RANKING:
                raise ValueError(f"sample must be learning or validation, and top from 1 to {MAX_RANKING}.")
            entries = self.rank(sample, top)
        versions = sorted({entry["model_version"] for entry in entries if "model_version" in entry})
        return {"scores": entries,
                "note": ("Scores are predicted probabilities of responding to the 97NK mailing. Scores of "
                         "learning-sample donors are in-sample, because the model was trained on them.")}, versions
