"""Fold-aware moving-block bootstrap for paired out-of-sample active returns.

Resamples contiguous paired observations within each supplied fold, preserving
serial dependence locally and each fold's original sample count. This is a
descriptive uncertainty diagnostic, not a model-selection or significance test.
"""
from __future__ import annotations

from datetime import datetime
from math import isfinite, sqrt
from random import Random
from statistics import mean, stdev
from typing import Any, Iterable


def _timestamp(value: Any) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("timestamps must be non-empty ISO-8601 strings")
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("timestamps must be valid ISO-8601 values") from exc
    if result.tzinfo is None:
        raise ValueError("timestamps must include a timezone")
    return result


def _finite_return(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a finite number")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a finite number") from exc
    if not isfinite(result):
        raise ValueError(f"{field} must be a finite number")
    if result <= -100:
        raise ValueError(f"{field} must be greater than -100 percent")
    return result


def _percentile(sorted_values: list[float], probability: float) -> float:
    position = (len(sorted_values) - 1) * probability
    lower = int(position)
    upper = min(lower + 1, len(sorted_values) - 1)
    fraction = position - lower
    return sorted_values[lower] * (1 - fraction) + sorted_values[upper] * fraction


def evaluate_active_return_bootstrap(
    folds: Iterable[dict[str, Any]],
    *,
    block_length: int = 5,
    bootstrap_samples: int = 2000,
    confidence_level: float = 0.95,
    seed: int = 7,
) -> dict[str, Any]:
    """Estimate percentile uncertainty interval for mean paired active return.

    Each observation supplies timestamp, strategy_return_pct and
    benchmark_return_pct. Moving blocks are sampled independently within each
    fold; block fragments are truncated to preserve each fold's original size.
    """
    if isinstance(block_length, bool) or not isinstance(block_length, int) or block_length < 1:
        raise ValueError("block_length must be a positive integer")
    if isinstance(bootstrap_samples, bool) or not isinstance(bootstrap_samples, int) or not 500 <= bootstrap_samples <= 20000:
        raise ValueError("bootstrap_samples must be an integer between 500 and 20000")
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= 2**32 - 1:
        raise ValueError("seed must be an integer between 0 and 2**32 - 1")
    if isinstance(confidence_level, bool) or not isinstance(confidence_level, (int, float)) or not isfinite(float(confidence_level)) or not 0.8 <= float(confidence_level) <= 0.99:
        raise ValueError("confidence_level must be between 0.80 and 0.99")

    raw_folds = list(folds)
    if not raw_folds:
        raise ValueError("at least one out-of-sample fold is required")
    parsed_folds: list[list[float]] = []
    fold_reports = []
    previous_end: datetime | None = None
    seen_ids: set[int] = set()
    total = 0
    active_sum = 0.0
    for index, fold in enumerate(raw_folds, start=1):
        if not isinstance(fold, dict):
            raise ValueError("each fold must be an object")
        fold_id = fold.get("fold", index)
        if isinstance(fold_id, bool) or not isinstance(fold_id, int) or fold_id < 1 or fold_id in seen_ids:
            raise ValueError("fold identifiers must be unique positive integers")
        seen_ids.add(fold_id)
        observations = fold.get("observations")
        if not isinstance(observations, list) or not observations:
            raise ValueError(f"fold {fold_id} requires non-empty observations")
        stamps: list[datetime] = []
        active: list[float] = []
        for row in observations:
            if not isinstance(row, dict):
                raise ValueError("each paired observation must be an object")
            stamps.append(_timestamp(row.get("timestamp")))
            strategy = _finite_return(row.get("strategy_return_pct"), "strategy_return_pct")
            benchmark = _finite_return(row.get("benchmark_return_pct"), "benchmark_return_pct")
            active.append(strategy - benchmark)
        if any(stamps[i] <= stamps[i - 1] for i in range(1, len(stamps))):
            raise ValueError(f"fold {fold_id} timestamps must be strictly increasing and unique")
        if previous_end is not None and stamps[0] <= previous_end:
            raise ValueError("out-of-sample folds must be chronological and non-overlapping")
        previous_end = stamps[-1]
        if len(active) < block_length:
            raise ValueError(f"fold {fold_id} must contain at least block_length observations")
        parsed_folds.append(active)
        total += len(active)
        active_sum += sum(active)
        fold_reports.append({
            "fold": fold_id,
            "sample_count": len(active),
            "mean_active_return_pct": round(mean(active), 8),
        })

    observed_mean = active_sum / total
    rng = Random(seed)
    bootstrap_means: list[float] = []
    for _ in range(bootstrap_samples):
        replicate_sum = 0.0
        for active in parsed_folds:
            n = len(active)
            sampled: list[float] = []
            max_start = n - block_length
            while len(sampled) < n:
                start = rng.randint(0, max_start)
                sampled.extend(active[start:start + block_length])
            replicate_sum += sum(sampled[:n])
        bootstrap_means.append(replicate_sum / total)

    bootstrap_means.sort()
    alpha = (1.0 - float(confidence_level)) / 2.0
    lower = _percentile(bootstrap_means, alpha)
    upper = _percentile(bootstrap_means, 1.0 - alpha)
    standard_error = stdev(bootstrap_means) if len(bootstrap_means) > 1 else 0.0
    return {
        "fold_count": len(parsed_folds),
        "sample_count": total,
        "folds": fold_reports,
        "observed_mean_active_return_pct": round(observed_mean, 8),
        "bootstrap": {
            "method": "moving_block_percentile_bootstrap_within_each_oos_fold",
            "replications": bootstrap_samples,
            "block_length_observations": block_length,
            "confidence_level": float(confidence_level),
            "standard_error_pct": round(standard_error, 8),
            "confidence_interval_pct": {
                "lower": round(lower, 8),
                "upper": round(upper, 8),
            },
            "seed": seed,
        },
        "integrity": {
            "folds_resampled_independently": True,
            "within_fold_order_preserved_inside_blocks": True,
            "fold_sample_sizes_preserved": True,
            "strategy_benchmark_pairing_preserved": True,
            "source_observations_modified": False,
            "model_fitting_or_parameter_selection_performed": False,
        },
        "limitations": [
            "The interval quantifies sampling uncertainty under the chosen block-resampling scheme; it is not a proof of statistical significance or future performance.",
            "Block length is a research assumption and should be sensitivity-tested; too-short blocks may understate serial dependence and too-long blocks reduce effective resampling diversity.",
            "Resampling within folds assumes observations are sufficiently comparable within each fold; structural breaks inside a fold can invalidate the approximation.",
            "The interval is for the pooled arithmetic mean active period return, not compounded wealth, Sharpe ratio, alpha, or a regime-specific metric.",
            "Strategy and benchmark returns must be synchronized and strategy returns should already include intended costs, taxes, slippage and fill assumptions.",
            "The bootstrap does not correct for multiple strategy trials, parameter searches, data snooping, survivorship bias or leakage upstream.",
        ],
    }
