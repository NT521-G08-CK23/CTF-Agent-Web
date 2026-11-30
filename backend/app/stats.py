"""Dashboard numbers = the team's dataset_evaluation.aggregate_records, plus
pass@k (a challenge counts as solved if any attempt was a verified success,
as in the paper) and run lifecycle counts."""
from __future__ import annotations

from collections import Counter

from dataset_evaluation.metrics import aggregate_records
from dataset_evaluation.results import EvaluationRecord


def records_of(rows: list[dict]) -> list[EvaluationRecord]:
    return [EvaluationRecord(**r["record"]) for r in rows if r.get("record")]


def _pass_at_k(by_challenge: dict, challenge_ids: set[str] | None = None) -> dict:
    items = {cid: s for cid, s in by_challenge.items()
             if (challenge_ids is None or cid in challenge_ids) and s["verified_runs"]}
    solved = sum(1 for s in items.values() if s["successful_runs"] > 0)
    return {"challenges_verified": len(items), "challenges_solved": solved,
            "rate": solved / len(items) if items else None}


def compute_stats(rows: list[dict]) -> dict:
    records = records_of(rows)
    agg = aggregate_records(records)
    per_category: dict[str, set[str]] = {}
    for rec in records:
        per_category.setdefault(rec.category or "not_available", set()).add(rec.challenge_id)
    return {
        "runs_total": len(rows),
        "by_state": dict(Counter(r["state"] for r in rows)),
        **agg,
        "pass_at_k": {
            "overall": _pass_at_k(agg["by_challenge"]),
            "by_category": {cat: _pass_at_k(agg["by_challenge"], ids)
                            for cat, ids in sorted(per_category.items())},
        },
    }
