"""Dashboard numbers, computed with the team's dataset_evaluation module.

Benchmark scope (team contract, docs/dataset-evaluation/README.md):
* the experiment plan is a batch: `GET /stats?batch_id=N` selects every
  finalized run of that batch as `benchmark_run_ids`;
* a finalized run without an EvaluationRecord (runtime failure before the
  agent started, or cancelled) gets an explicit record with status "missing",
  so it counts as a failure in benchmark_success_rate;
* runs still queued/running are never selected;
* without batch_id (debug / ad-hoc runs) no scope is selected and both
  benchmark rates are None, as the contract requires.

Extra views not in the module: per-model summaries and pass@k (a challenge is
solved when at least one attempt in scope is a verified success).
"""
from __future__ import annotations

from collections import Counter

from dataset_evaluation.metrics import aggregate_records
from dataset_evaluation.results import EvaluationRecord

from .db import FINAL_STATES
from .redact import redact


def _record(row: dict) -> EvaluationRecord:
    return EvaluationRecord(**row["record"])


def missing_record(row: dict, *, dataset_version: str, agent_version: str | None) -> EvaluationRecord:
    reason = "cancelled" if row["state"] == "cancelled" else (row.get("error") or "run did not produce a result")
    return EvaluationRecord(
        run_id=str(row["id"]), challenge_id=row["challenge_id"], dataset_version=dataset_version,
        agent_version=agent_version, model=row.get("model"), attempt=row["attempt"],
        status="missing", success=None, duration_seconds=None, rounds=None, tool_calls=None,
        token_usage=None, estimated_cost=None, failure_type=None,
        error_message=redact(reason.splitlines()[0])[:500], category=row.get("category"),
    )


def collect(rows: list[dict], *, scoped: bool, dataset_version: str,
            agent_version: str | None) -> tuple[list[EvaluationRecord], list[str] | None]:
    """Records to aggregate and, when scoped, the benchmark_run_ids."""
    records, scope = [], [] if scoped else None
    for row in rows:
        final = row["state"] in FINAL_STATES
        if row.get("record"):
            records.append(_record(row))
        elif scoped and final:
            records.append(missing_record(row, dataset_version=dataset_version, agent_version=agent_version))
        else:
            continue
        if scoped and final:
            scope.append(str(row["id"]))
    return records, scope


def _pass_at_k(records: list[EvaluationRecord], scope: set[str]) -> dict:
    solved: dict[str, bool] = {}
    for rec in records:
        if rec.run_id in scope:
            solved[rec.challenge_id] = solved.get(rec.challenge_id, False) or rec.status == "verified_success"
    n = sum(solved.values())
    return {"challenges": len(solved), "solved": n, "rate": n / len(solved) if solved else None}


def compute_stats(rows: list[dict], *, batch_id: int | None, dataset_version: str,
                  agent_version: str | None) -> dict:
    scoped = batch_id is not None
    records, scope = collect(rows, scoped=scoped, dataset_version=dataset_version,
                             agent_version=agent_version)
    scope_set = set(scope or ())

    by_model: dict[str, list[EvaluationRecord]] = {}
    for rec in records:
        by_model.setdefault(rec.model or "not_available", []).append(rec)
    by_category: dict[str, list[EvaluationRecord]] = {}
    for rec in records:
        by_category.setdefault(rec.category or "not_available", []).append(rec)

    def ids_of(group: list[EvaluationRecord]):
        return [r.run_id for r in group if r.run_id in scope_set] if scoped else None

    return {
        "runs_total": len(rows),
        "by_state": dict(Counter(r["state"] for r in rows)),
        "scope": {"batch_id": batch_id, "benchmark_runs": len(scope_set)} if scoped else None,
        "evaluation": aggregate_records(records, benchmark_run_ids=scope),
        "by_model": {model: aggregate_records(group, benchmark_run_ids=ids_of(group))["overall"]
                     for model, group in sorted(by_model.items())},
        "pass_at_k": ({"overall": _pass_at_k(records, scope_set),
                       "by_category": {c: _pass_at_k(g, scope_set) for c, g in sorted(by_category.items())}}
                      if scoped else None),
    }


def export_records(rows: list[dict], *, batch_id: int | None, dataset_version: str,
                   agent_version: str | None) -> list[EvaluationRecord]:
    records, _ = collect(rows, scoped=batch_id is not None, dataset_version=dataset_version,
                         agent_version=agent_version)
    return records
