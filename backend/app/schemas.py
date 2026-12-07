"""Request bodies. Challenge IDs are checked against the team catalog, models
against AGENT_MODELS (main.py)."""
from __future__ import annotations

from pydantic import BaseModel, Field


class RunOptions(BaseModel):
    model: str | None = None                                  # default: DEFAULT_MODEL
    max_rounds: int | None = Field(default=None, ge=1, le=100)
    max_cost: float | None = Field(default=None, gt=0, le=100)
    label: str | None = Field(default=None, max_length=100)   # free text, e.g. "pilot-opus"


class RunCreate(RunOptions):
    challenge_id: str = Field(min_length=1, max_length=200)


class BatchCreate(RunOptions):
    challenge_ids: list[str] = Field(min_length=1, max_length=200)
    repeats: int = Field(default=1, ge=1, le=10)    # paper: 5 attempts per challenge
    note: str | None = Field(default=None, max_length=500)


class VerifyRequest(BaseModel):
    """Body the agent's RemoteVerifier POSTs: {"run_id": ..., "flag": ...}."""
    run_id: str | None = None
    flag: str = Field(max_length=4096)
