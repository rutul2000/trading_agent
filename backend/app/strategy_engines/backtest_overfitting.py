"""Combinatorially symmetric cross-validation diagnostics for backtest overfitting.

Consumes a caller-supplied matrix of synchronized strategy returns. It does not
fit models, fetch market data, optimize strategies, or modify source observations.
"""
from __future__ import annotations

from datetime import datetime
from itertools import combinations
from math import isfinite, log
from statistics import mean, stdev
from typing import Any


def _timestamp(value: Any) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("timestamps must be non-empty ISO-8601 strings")
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("timestamps must be valid ISO-8601 values") from exc
    if stamp.tzinfo is None:
        raise ValueError("timestamps must include a timezone")
    return stamp


def _metric(values: list[float], metric: str) -> float:
    average = mean(values)
    if metric == "mean_return":
        return average
    deviation = stdev(values) if len(values) > 1 else 0.0
    if deviation == 0:
        if average == 0:
            return 0.0
        return 1e12 if average > 0 else -1e12
    return average / deviation


def evaluate_probability_of_backtest_overfitting(
    observations: list[dict[str, Any]],
    *,
    slices: int = 8,
    selection_metric: str = "sharpe",
    max_partitions: int = 10000,
) -> dict[str, Any]:
    """Run CSCV and estimate PBO from an aligned strategy-return matrix."""
    if isinstance(slices, bool) or not isinstance(slices, int) or not 4 <= slices <= 16 or slices % 2:
        raise ValueError("slices must be an even integer between 4 and 16")
    if selection_metric not in {"sharpe", "mean_return"}:
        raise ValueError("selection_metric must be 'sharpe' or 'mean_return'")
    if isinstance(max_partitions, bool) or not isinstance(max_partitions, int) or max_partitions < 1:
        raise ValueError("max_partitions must be a positive integer")
    if not isinstance(observations, list) or not observations:
        raise ValueError("observations must be a non-empty list")

    timestamps: list[datetime] = []
    strategy_names: list[str] | None = None
    returns_by_strategy: dict[str, list[float]] = {}
    for row in observations:
        if not isinstance(row, dict):
            raise ValueError("each observation must be an object")
        timestamps.append(_timestamp(row.get("timestamp")))
        raw_returns = row.get("returns")
        if not isinstance(raw_returns, dict) or len(raw_returns) < 2:
            raise ValueError("each observation requires returns for at least two strategies")
        names = sorted(raw_returns)
        if any(not isinstance(name, str) or not name.strip() for name in names):
            raise ValueError("strategy names must be non-empty strings")
        if strategy_names is None:
            strategy_names = names
            returns_by_strategy = {name: [] for name in names}
        elif names != strategy_names:
            raise ValueError("every observation must contain the same strategy universe")
        for name in strategy_names:
            value = raw_returns[name]
            if isinstance(value, bool):
                raise ValueError("strategy returns must be finite numbers")
            try:
                number = float(value)
            except (TypeError, ValueError) as exc:
                raise ValueError("strategy returns must be finite numbers") from exc
            if not isfinite(number) or number <= -100:
                raise ValueError("strategy returns must be finite and greater than -100 percent")
            returns_by_strategy[name].append(number)

    if any(timestamps[i] <= timestamps[i - 1] for i in range(1, len(timestamps))):
        raise ValueError("timestamps must be strictly increasing and unique")
    assert strategy_names is not None
    if len(observations) % slices:
        raise ValueError("observation count must be exactly divisible by slices")
    slice_size = len(observations) // slices
    if slice_size < 2:
        raise ValueError("each contiguous slice must contain at least two observations")

    partition_count = len(list(combinations(range(1, slices), slices // 2 - 1)))
    if partition_count > max_partitions:
        raise ValueError("CSCV partition count exceeds max_partitions")
    if len(strategy_names) * len(observations) * partition_count > 20_000_000:
        raise ValueError("CSCV workload exceeds the 20000000 strategy-period-partition limit")

    reports = []
    below_median = 0
    for tail in combinations(range(1, slices), slices // 2 - 1):
        in_sample_slices = (0, *tail)
        in_sample_indices = [
            index
            for slice_index in in_sample_slices
            for index in range(slice_index * slice_size, (slice_index + 1) * slice_size)
        ]
        in_sample_set = set(in_sample_slices)
        out_sample_indices = [
            index
            for slice_index in range(slices)
            if slice_index not in in_sample_set
            for index in range(slice_index * slice_size, (slice_index + 1) * slice_size)
        ]
        in_scores = {
            name: _metric([returns_by_strategy[name][i] for i in in_sample_indices], selection_metric)
            for name in strategy_names
        }
        winner = max(strategy_names, key=lambda name: (in_scores[name], name))
        out_scores = {
            name: _metric([returns_by_strategy[name][i] for i in out_sample_indices], selection_metric)
            for name in strategy_names
        }
        winner_score = out_scores[winner]
        lower = sum(score < winner_score for score in out_scores.values())
        equal = sum(score == winner_score for score in out_scores.values())
        percentile = (lower + 0.5 * equal) / len(strategy_names)
        logit = log(percentile / (1.0 - percentile))
        if logit < 0:
            below_median += 1
        reports.append({
            "in_sample_slices": list(in_sample_slices),
            "out_of_sample_slices": [i for i in range(slices) if i not in in_sample_set],
            "selected_strategy": winner,
            "selected_in_sample_metric": round(in_scores[winner], 10),
            "selected_oos_metric": round(winner_score, 10),
            "oos_percentile_rank": round(percentile, 8),
            "oos_logit_rank": round(logit, 8),
        })

    pbo = below_median / len(reports)
    return {
        "method": "combinatorially_symmetric_cross_validation",
        "strategy_count": len(strategy_names),
        "strategy_names": strategy_names,
        "observation_count": len(observations),
        "slice_count": slices,
        "observations_per_slice": slice_size,
        "selection_metric": selection_metric,
        "partition_count": len(reports),
        "probability_of_backtest_overfitting": round(pbo, 8),
        "below_median_oos_count": below_median,
        "partitions": reports,
        "integrity": {
            "timestamps_strictly_chronological": True,
            "contiguous_equal_sized_slices": True,
            "complementary_partitions_deduplicated": True,
            "strategy_returns_aligned_by_timestamp": True,
            "source_observations_modified": False,
            "model_fitting_or_parameter_search_performed": False,
        },
        "limitations": [
            "CSCV estimates selection overfitting conditional on the supplied strategy universe and return history; omitted trials are not accounted for.",
            "All strategy returns must be synchronized, comparable, and net of intended costs, taxes, slippage and fill assumptions.",
            "Equal contiguous slices are required; the caller must choose a slice count appropriate to the sample length and market structure.",
            "CSCV does not replace chronological walk-forward evaluation or a final untouched holdout; it can use combinations of later slices for in-sample selection.",
            "The selected metric and candidate universe materially affect PBO; report all trials considered and avoid post-hoc universe changes.",
            "PBO is a research diagnostic, not a p-value, probability of future loss, proof of skill, or trading recommendation.",
            "The Sharpe selection metric uses sample standard deviation and a zero risk-free rate; no annualization is applied.",
        ],
    }
