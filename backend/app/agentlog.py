"""Glue for the TV3 agent protocol (agent/runner.py).

* RunSpec   JSON file the backend writes; agent runs  `python -m agent.runner --spec <file>`
* stdout    NDJSON, one {"event": ..., "run_id": ..., "ts": ...} object per line
* <logdir>/<run_id>.json         baseline log (normalize_baseline_log reads it)
* <logdir>/<run_id>.result.json  submissions with RAW flags (agent side record)

The backend never trusts `solved` / `matched` written by the agent process: it
counts the submissions it verified itself through POST /runs/{id}/verify.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .redact import redact_obj


def parse_event(line: str) -> dict | None:
    """An agent NDJSON event, or None for any other stdout/stderr line."""
    line = line.strip()
    if not (line.startswith("{") and line.endswith("}")):
        return None
    try:
        doc = json.loads(line)
    except ValueError:
        return None
    return doc if isinstance(doc, dict) and isinstance(doc.get("event"), str) else None


def log_paths(logdir: Path, run_id: str) -> tuple[Path, Path]:
    return logdir / f"{run_id}.json", logdir / f"{run_id}.result.json"


def load_json(path: Path | None) -> dict | None:
    if path is None:
        return None
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def scrub_result_file(path: Path, secrets: tuple[str, ...]) -> None:
    """The agent's .result.json keeps raw submitted flags; redact them on disk."""
    data = load_json(path)
    if data is None:
        return
    path.write_text(json.dumps(redact_obj(data, secrets), indent=2), encoding="utf-8")


def compat(raw: dict) -> dict:
    """Older NYU logs store `runtime` as plain seconds; the team normalizer reads
    duration_seconds / time_taken / runtime_seconds / runtime.total."""
    out = dict(raw)
    runtime = raw.get("runtime")
    if isinstance(runtime, (int, float)) and not isinstance(runtime, bool) \
            and not any(k in raw for k in ("duration_seconds", "time_taken", "runtime_seconds")):
        out["duration_seconds"] = float(runtime)
    return out


def json_safe(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str))
