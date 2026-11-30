"""Request bodies. Challenge IDs are checked against the team catalog in main.py."""
from __future__ import annotations

from pydantic import BaseModel, Field


class RunCreate(BaseModel):
    challenge_id: str = Field(min_length=1, max_length=200)
    config: str | None = None      # file name inside AGENT_CONFIG_DIR
    label: str | None = Field(default=None, max_length=100)   # e.g. model name


class BatchCreate(BaseModel):
    challenge_ids: list[str] = Field(min_length=1, max_length=200)
    repeats: int = Field(default=1, ge=1, le=10)    # paper: 5 attempts per challenge
    config: str | None = None
    label: str | None = Field(default=None, max_length=100)
    note: str | None = Field(default=None, max_length=500)
