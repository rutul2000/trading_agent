"""Orchestrate chronological OOS folds and an isolated final holdout.

The orchestration consumes synchronized outputs from the unified research
runner. Strategy signals are already generated causally from completed bars;
this module partitions their realized return series and persists diagnostics.
It does not tune, fit, select, fetch market data, or place orders.
"""
from __future__ import annotations

from math import isfinite
from typing import Any

from . import experiment_registry


def _finite_return(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a finite number")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a finite number") from exc
    if not isfinite(result) or result <= -100:
        raise ValueError(f"{field} must be finite and greater than -100 percent")
    return result


def _partition(rows: list[dict[str, Any]], fold_count: int) -> list[list[dict[str, Any]]]:
    if fold_count < 2 or fold_count > 8:
        raise ValueError("fold_count must be between 2 and 8")
    if len(rows) < fold_count * 2:
        raise ValueError("development observations must provide at least two periods per fold")
    base, extra = divmod(len(rows), fold_count)
    folds: list[list[dict[str, Any]]] = []
    offset = 0
    for index in range(fold_count):
        size = base + (1 if index < extra else 0)
        folds.append(rows[offset:offset + size])
        offset += size
    return folds


def run_research_lifecycle(
    runner_result: dict[str, Any],
    *,
    holdout_fraction: float = 0.20,
    fold_count: int = 4,
    periods_per_year: int = 252,
    benchmark_returns: list[dict[str, Any]] | None = None,
    block_length: int = 5,
    bootstrap_samples: int = 1000,
    bootstrap_seed: int = 7,
) -> dict[str, Any]:
    """Persist per-trial walk-forward/holdout and optional benchmark diagnostics.

    PBO is recorded only when the current synchronized matrix exactly covers
    every registered experiment trial and has enough development observations.
    DSR is deliberately deferred until a human-governed selection decision.
    """
    if isinstance(holdout_fraction, bool) or not isinstance(holdout_fraction, (int, float)):
        raise ValueError("holdout_fraction must be between 0.10 and 0.40")
    if not 0.10 <= float(holdout_fraction) <= 0.40:
        raise ValueError("holdout_fraction must be between 0.10 and 0.40")
    if isinstance(periods_per_year, bool) or not isinstance(periods_per_year, int) or periods_per_year < 1:
        raise ValueError("periods_per_year must be a positive integer")
    if isinstance(block_length, bool) or not isinstance(block_length, int) or block_length < 1:
        raise ValueError("block_length must be a positive integer")
    if isinstance(bootstrap_samples, bool) or not isinstance(bootstrap_samples, int) or not 500 <= bootstrap_samples <= 20000:
        raise ValueError("bootstrap_samples must be between 500 and 20000")
    if isinstance(bootstrap_seed, bool) or not isinstance(bootstrap_seed, int) or not 0 <= bootstrap_seed <= 2**32 - 1:
        raise ValueError("bootstrap_seed must be between 0 and 2**32 - 1")

    matrix = runner_result.get("synchronized_return_matrix")
    if not isinstance(matrix, dict) or matrix.get("complete") is not True:
        raise ValueError("runner result must contain a complete synchronized return matrix")
    timestamps = matrix.get("timestamps")
    trial_returns = matrix.get("trial_returns_pct")
    if not isinstance(timestamps, list) or not isinstance(trial_returns, dict) or len(trial_returns) < 1:
        raise ValueError("runner result is missing timestamps or trial return series")
    if len(timestamps) < 12:
        raise ValueError("at least 12 synchronized return observations are required")
    trial_ids = sorted(trial_returns)
    normalized: dict[str, list[dict[str, Any]]] = {}
    for trial_id in trial_ids:
        if not isinstance(trial_id, str) or not trial_id.strip():
            raise ValueError("trial IDs must be non-empty strings")
        series = trial_returns[trial_id]
        if not isinstance(series, list) or len(series) != len(timestamps):
            raise ValueError("every trial series must match the common timestamp grid")
        rows = []
        for index, row in enumerate(series):
            if not isinstance(row, dict) or row.get("timestamp") != timestamps[index]:
                raise ValueError("trial series timestamps must exactly match the common grid")
            rows.append({
                "timestamp": timestamps[index],
                "return_pct": _finite_return(row.get("return_pct"), "return_pct"),
            })
        normalized[trial_id] = rows

    holdout_count = max(2, int(round(len(timestamps) * float(holdout_fraction))))
    development_count = len(timestamps) - holdout_count
    if development_count < fold_count * 2:
        raise ValueError("not enough development observations for the requested fold_count")
    if holdout_count >= len(timestamps):
        raise ValueError("holdout leaves no development observations")
    folds_by_trial: dict[str, list[list[dict[str, Any]]]] = {}
    holdout_by_trial: dict[str, list[dict[str, Any]]] = {}
    for trial_id, rows in normalized.items():
        folds_by_trial[trial_id] = _partition(rows[:development_count], fold_count)
        holdout_by_trial[trial_id] = rows[development_count:]

    benchmark_by_timestamp: dict[str, float] | None = None
    if benchmark_returns is not None:
        if not isinstance(benchmark_returns, list) or len(benchmark_returns) != len(timestamps):
            raise ValueError("benchmark_returns must exactly match the synchronized timestamp grid")
        benchmark_by_timestamp = {}
        for index, row in enumerate(benchmark_returns):
            if not isinstance(row, dict) or row.get("timestamp") != timestamps[index]:
                raise ValueError("benchmark timestamps must exactly match the strategy timestamp grid")
            benchmark_by_timestamp[timestamps[index]] = _finite_return(
                row.get("return_pct"), "benchmark return_pct"
            )

    experiment_id = runner_result.get("experiment_id")
    if not isinstance(experiment_id, str) or not experiment_id.strip():
        raise ValueError("runner result must contain experiment_id")

    per_trial: dict[str, Any] = {}
    for trial_id in trial_ids:
        folds = [
            {"fold": index + 1, "periods": rows}
            for index, rows in enumerate(folds_by_trial[trial_id])
        ]
        holdout = {"periods": holdout_by_trial[trial_id]}
        walk_forward = experiment_registry.evaluate_and_record_walk_forward(
            experiment_id, trial_id, folds, holdout=holdout,
            periods_per_year=periods_per_year,
        )
        item: dict[str, Any] = {"walk_forward": walk_forward}
        if benchmark_by_timestamp is not None:
            paired_folds = []
            for index, rows in enumerate(folds_by_trial[trial_id]):
                paired_folds.append({
                    "fold": index + 1,
                    "observations": [
                        {
                            "timestamp": row["timestamp"],
                            "strategy_return_pct": row["return_pct"],
                            "benchmark_return_pct": benchmark_by_timestamp[row["timestamp"]],
                        }
                        for row in rows
                    ],
                })
            if min(len(fold["observations"]) for fold in paired_folds) >= block_length:
                item["benchmark_relative"] = experiment_registry.evaluate_and_record_benchmark_relative(
                    experiment_id, trial_id, paired_folds,
                    periods_per_year=periods_per_year,
                )
                item["active_return_bootstrap"] = experiment_registry.evaluate_and_record_active_return_bootstrap(
                    experiment_id, trial_id, paired_folds,
                    block_length=block_length,
                    bootstrap_samples=bootstrap_samples,
                    seed=bootstrap_seed,
                )
            else:
                item["benchmark_diagnostics_skipped"] = (
                    "Each fold must contain at least block_length observations for bootstrap."
                )
        per_trial[trial_id] = item

    development_rows = timestamps[:development_count]
    pbo: dict[str, Any] | None = None
    pbo_skip_reason = None
    registered = experiment_registry._experiment_trials_with_status(experiment_id)
    registered_ids = {item["trial_id"] for item in registered}
    if len(trial_ids) < 2:
        pbo_skip_reason = "PBO requires at least two registered strategy trials."
    elif registered_ids != set(trial_ids):
        pbo_skip_reason = "Current matrix does not exactly cover the experiment's complete registered trial universe."
    elif any(item["status"] in {"registered", "running", "unknown"} for item in registered):
        pbo_skip_reason = "PBO requires every registered trial to have a terminal lifecycle status."
    else:
        pbo_slices = 8 if development_count % 8 == 0 and development_count // 8 >= 2 else (
            4 if development_count % 4 == 0 and development_count // 4 >= 2 else None
        )
        if pbo_slices is None:
            pbo_skip_reason = "Development sample cannot be divided into four or eight equal CSCV slices of at least two observations."
        else:
            observations = [
                {
                    "timestamp": timestamp,
                    "returns": {
                        trial_id: normalized[trial_id][index]["return_pct"]
                        for trial_id in trial_ids
                    },
                }
                for index, timestamp in enumerate(development_rows)
            ]
            pbo = experiment_registry.evaluate_and_record_backtest_overfitting(
                experiment_id, observations, slices=pbo_slices,
            )

    return {
        "experiment_id": experiment_id,
        "trial_count": len(trial_ids),
        "development_observations": development_count,
        "untouched_holdout_observations": holdout_count,
        "fold_count": fold_count,
        "per_trial": per_trial,
        "pbo": pbo,
        "pbo_skipped_reason": pbo_skip_reason,
        "dsr": {
            "status": "deferred",
            "reason": "DSR requires exactly one human-governed selected trial and terminal statuses for every other registered trial; no automatic selection is performed.",
        },
        "integrity": {
            "chronological_partition": True,
            "folds_non_overlapping": True,
            "holdout_excluded_from_development_diagnostics": True,
            "benchmark_grid_exactly_aligned": benchmark_by_timestamp is not None,
            "automatic_trial_selection": False,
            "source_returns_modified": False,
        },
        "paper_trading": True,
        "live_execution_enabled": False,
    }
