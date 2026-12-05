"""Dashboard numbers.

* team block: dataset_evaluation.aggregate_records over the stored EvaluationRecords
* benchmark block (team decision, 2026-12-05), from the backend's own verification:
    attempts                 runs where the agent was launched (have a record)
    benchmark_success_rate   matched / attempts   (no_flag, wrong_flag, checker_error,
                             crash, timeout, connection failure all count as failures)
    verified_success_rate    matched / (matched + wrong_flag)
    outcomes                 matched / wrong_flag / no_flag / checker_error / <failure_type>
    pass_at_k                challenges with >=1 matched attempt / challenges attempted
"""
from __future__ import annotations

from collections import Counter

from dataset_evaluation.metrics import aggregate_records
from dataset_evaluation.results import EvaluationRecord


def records_of(rows: list[dict]) -> list[EvaluationRecord]:
    return [EvaluationRecord(**r["record"]) for r in rows if r.get("record")]


def _outcome(row: dict) -> str:
    if row["verification"]:
        return row["verification"]
    return (row["record"] or {}).get("failure_type") or "error"


def _benchmark(rows: list[dict]) -> dict:
    matched = sum(1 for r in rows if r["verification"] == "matched")
    wrong = sum(1 for r in rows if r["verification"] == "wrong_flag")
    by_challenge: dict[str, bool] = {}
    for r in rows:
        by_challenge[r["challenge_id"]] = by_challenge.get(r["challenge_id"], False) \
            or r["verification"] == "matched"
    solved = sum(by_challenge.values())
    return {
        "attempts": len(rows),
        "matched": matched,
        "benchmark_success_rate": matched / len(rows) if rows else None,
        "verified_success_rate": matched / (matched + wrong) if (matched + wrong) else None,
        "outcomes": dict(Counter(_outcome(r) for r in rows)),
        "pass_at_k": {"challenges": len(by_challenge), "solved": solved,
                      "rate": solved / len(by_challenge) if by_challenge else None},
    }


def compute_stats(rows: list[dict]) -> dict:
    attempted = [r for r in rows if r.get("record")]
    per_category: dict[str, list[dict]] = {}
    per_model: dict[str, list[dict]] = {}
    for r in attempted:
        per_category.setdefault(r["category"] or "not_available", []).append(r)
        per_model.setdefault(r["model"], []).append(r)
    return {
        "runs_total": len(rows),
        "by_state": dict(Counter(r["state"] for r in rows)),
        "benchmark": {
            "overall": _benchmark(attempted),
            "by_category": {k: _benchmark(v) for k, v in sorted(per_category.items())},
            "by_model": {k: _benchmark(v) for k, v in sorted(per_model.items())},
        },
        "evaluation": aggregate_records(records_of(attempted)),
    }
