"""The propensity scoring API (M3-02).

Run from the repository root, with the database running:

    uv run --env-file .env uvicorn api.main:app --host 127.0.0.1 --port 8000

At startup, api/scoring.py loads the model selected under docs/decisions.md, D13, and
scores every donor from the files in memory; this takes some seconds, mostly reading the
donors. The API listens on 127.0.0.1 only, so it is reachable from this computer alone
(D14). Interactive documentation is at http://127.0.0.1:8000/docs.

Endpoints:
- GET /health: the model and its version, when it was selected, and the donors scored.
- GET /donors/{controln}/score: one donor's score. 404 for an unknown key; 422 for a
  donor that cannot be scored, such as one entered through the agent.
- GET /rankings?sample=validation&top=100: the donors of one sample with the highest scores.
"""

from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request
from pydantic import BaseModel, Field

from api.scoring import MAX_RANKING, DonorNotFound, DonorNotScorable, ScoringService


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.service = ScoringService()
    yield


app = FastAPI(title="Donor propensity scoring", version="1.0",
              description="Scores from the propensity model selected under D13 (docs/decisions.md).",
              lifespan=lifespan)


class Score(BaseModel):
    controln: int
    sample: str = Field(description="learning or validation")
    in_training_data: bool = Field(description="True for learning-sample donors, whose scores are in-sample")
    probability: float = Field(description="Predicted probability of responding to the 97NK mailing")
    decile: int = Field(description="Decile within the donor's sample; 1 holds the 10% with the highest scores")
    mail: bool = Field(description="Whether the mailing rule of D11 would mail this donor")
    model: str
    model_version: str


class Ranking(BaseModel):
    sample: str
    top: int
    scores: list[Score]


@app.get("/health")
def health(request: Request) -> dict:
    return request.app.state.service.health()


@app.get("/donors/{controln}/score", response_model=Score)
def donor_score(controln: int, request: Request) -> Score:
    try:
        return Score(**request.app.state.service.score(controln).to_dict())
    except DonorNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from None
    except DonorNotScorable as error:
        raise HTTPException(status_code=422, detail=str(error)) from None


@app.get("/rankings", response_model=Ranking)
def rankings(request: Request, sample: Literal["learning", "validation"] = "validation",
             top: int = Query(100, ge=1, le=MAX_RANKING)) -> Ranking:
    scores = request.app.state.service.rank(sample, top)
    return Ranking(sample=sample, top=top, scores=[Score(**score.to_dict()) for score in scores])
