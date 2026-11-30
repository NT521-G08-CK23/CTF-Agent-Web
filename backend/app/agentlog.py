"""Find and read the NYU agent's JSON log; extract flag candidates.

Log layout (agent docs): {logdir}/{user}/{name}_round{index}/{challenge}.json,
fields args, messages, challenge, solved, rounds, cost, runtime, debug_log,
finish_reason. `solved` is never trusted: success comes from the backend's own
exact flag check (team contract).

ASSUMPTION TO VERIFY ON A REAL LOG: the agent submits through a tool named
check_flag / submit_flag whose arguments contain "flag".
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

FLAG_TOOLS = {"check_flag", "submit_flag"}


def find_log(log_dir: Path, run_name: str) -> Path | None:
    matches = sorted(Path(log_dir).rglob(f"{run_name}_round*/*.json"))
    return matches[0] if matches else None


def load_log(path: Path) -> dict | None:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def compat(raw: dict) -> dict:
    """The NYU log stores runtime as a number of seconds; the team normalizer
    reads duration from duration_seconds / time_taken / runtime_seconds."""
    out = dict(raw)
    runtime = raw.get("runtime")
    if isinstance(runtime, (int, float)) and not isinstance(runtime, bool) \
            and not any(k in raw for k in ("duration_seconds", "time_taken", "runtime_seconds")):
        out["duration_seconds"] = float(runtime)
    return out


def _flag_from_args(args: Any) -> str | None:
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return None
    if isinstance(args, dict) and isinstance(args.get("flag"), str):
        return args["flag"]
    return None


def flag_candidates(raw: dict) -> list[str]:
    found: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("name") in FLAG_TOOLS:
                for key in ("arguments", "args", "input", "parameters"):
                    flag = _flag_from_args(node.get(key))
                    if flag is not None:
                        found.append(flag)
                        break
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(raw.get("messages", []))
    return found
