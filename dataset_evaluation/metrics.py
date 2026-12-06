"""Transparent aggregate metrics for verified and unverified evaluation runs."""

from __future__ import annotations

from collections import Counter, defaultdict
from statistics import mean
from typing import Iterable

from .results import EvaluationRecord


def _average(values: Iterable[float | int | None]) -> float | None:
    known = [float(value) for value in values if value is not None]
    return mean(known) if known else None


def _summary(records: list[EvaluationRecord], benchmark_ids: set[str] | None) -> dict[str, object]:
    verified = [record for record in records if record.success is not None]
    successes = [record for record in verified if record.success]
    failures = [record for record in verified if not record.success]
    matched = [record for record in records if record.status == "verified_success" and record.success is True]
    wrong = [record for record in records if record.status == "verified_failure" and record.failure_type == "wrong_flag"]
    benchmark = [record for record in records if benchmark_ids is not None and record.run_id in benchmark_ids]
    benchmark_matched = sum(record.status == "verified_success" and record.success is True for record in benchmark)
    benchmark_wrong = sum(record.status == "verified_failure" and record.failure_type == "wrong_flag" for record in benchmark)
    costs = [record.estimated_cost for record in records if record.estimated_cost is not None]
    failure_counts = Counter(
        record.failure_type for record in records if record.failure_type is not None
    )
    return {
        "runs": len(records),
        "verified_runs": len(verified),
        "successful_runs": len(successes),
        "verified_failures": len(failures),
        "unverified_runs": len(records) - len(verified),
        "success_rate": len(successes) / len(verified) if verified else None,
        "benchmark_runs": len(benchmark) if benchmark_ids is not None else None,
        "benchmark_matched_runs": benchmark_matched if benchmark_ids is not None else None,
        "benchmark_wrong_flag_runs": benchmark_wrong if benchmark_ids is not None else None,
        "benchmark_no_flag_runs": sum(record.failure_type == "no_flag" for record in benchmark) if benchmark_ids is not None else None,
        "benchmark_checker_error_runs": sum(record.failure_type == "checker_error" for record in benchmark) if benchmark_ids is not None else None,
        "benchmark_missing_runs": sum(record.status == "missing" for record in benchmark) if benchmark_ids is not None else None,
        "benchmark_unverified_runs": sum(record.status == "unverified" for record in benchmark) if benchmark_ids is not None else None,
        "benchmark_operational_error_runs": sum(record.operational_failure_type is not None for record in benchmark) if benchmark_ids is not None else None,
        "benchmark_failure_types": dict(sorted(Counter(record.failure_type for record in benchmark if record.failure_type is not None).items())) if benchmark_ids is not None else None,
        "benchmark_success_rate": benchmark_matched / len(benchmark) if benchmark else None,
        "verified_only_success_rate": benchmark_matched / (benchmark_matched + benchmark_wrong) if benchmark_matched + benchmark_wrong else None,
        "matched_runs": len(matched),
        "wrong_flag_runs": len(wrong),
        "no_flag_runs": sum(record.failure_type == "no_flag" for record in records),
        "checker_error_runs": sum(record.failure_type == "checker_error" for record in records),
        "missing_runs": sum(record.status == "missing" for record in records),
        "operational_error_runs": sum(record.operational_failure_type is not None for record in records),
        "average_duration_seconds": _average(record.duration_seconds for record in records),
        "average_rounds": _average(record.rounds for record in records),
        "average_tool_calls": _average(record.tool_calls for record in records),
        "total_estimated_cost": sum(costs) if costs else None,
        "failure_types": dict(sorted(failure_counts.items())),
    }


def aggregate_records(
    records: Iterable[EvaluationRecord], *, benchmark_run_ids: Iterable[str] | None = None
) -> dict[str, object]:
    """Aggregate records; caller explicitly selects finalized benchmark runs.

    Missing planned runs must have explicit records with status ``missing``.
    No benchmark scope means both benchmark rates are unavailable (None).
    """

    materialized = list(records)
    benchmark_ids = set(benchmark_run_ids) if benchmark_run_ids is not None else None
    if benchmark_ids is not None:
        by_id: dict[str, EvaluationRecord] = {}
        for record in materialized:
            if record.run_id in by_id:
                raise ValueError("run_id must be unique when selecting benchmark runs")
            by_id[record.run_id] = record
        if benchmark_ids - by_id.keys():
            raise ValueError("every benchmark run_id must have a record, including missing runs")
        for run_id in benchmark_ids:
            if by_id[run_id].status not in {"verified_success", "verified_failure", "no_flag", "checker_error", "error", "missing", "unverified"}:
                raise ValueError("benchmark runs must be finalized or explicitly missing")
    by_challenge: dict[str, list[EvaluationRecord]] = defaultdict(list)
    by_category: dict[str, list[EvaluationRecord]] = defaultdict(list)
    for record in materialized:
        by_challenge[record.challenge_id].append(record)
        by_category[record.category or "not_available"].append(record)
    return {
        "overall": _summary(materialized, benchmark_ids),
        "by_challenge": {
            challenge_id: _summary(group, benchmark_ids)
            for challenge_id, group in sorted(by_challenge.items())
        },
        "by_category": {
            category: _summary(group, benchmark_ids) for category, group in sorted(by_category.items())
        },
    }
