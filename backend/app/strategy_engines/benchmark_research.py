"""Paired benchmark-relative out-of-sample strategy diagnostics.

Consumes caller-supplied synchronized strategy and benchmark period returns.
It does not fetch data, fit trading models, infer factors, or alter observations.
"""
from __future__ import annotations

from datetime import datetime
from math import isfinite, sqrt
from statistics import mean, stdev
from typing import Any, Iterable


def _timestamp(value: Any) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("timestamps must be non-empty ISO-8601 strings")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("timestamps must be valid ISO-8601 values") from exc
    if parsed.tzinfo is None:
        raise ValueError("timestamps must include a timezone")
    return parsed


def _return(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a finite number")
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a finite number") from exc
    if not isfinite(parsed):
        raise ValueError(f"{field} must be a finite number")
    if parsed <= -100:
        raise ValueError(f"{field} must be greater than -100 percent")
    return parsed


def _metrics(rows: list[tuple[float, float]], periods_per_year: int) -> dict[str, Any]:
    count = len(rows)
    if not count:
        return {
            "sample_count": 0, "strategy_mean_return_pct": None,
            "benchmark_mean_return_pct": None, "mean_active_return_pct": None,
            "beta": None, "correlation": None, "annualized_alpha_pct": None,
            "annualized_tracking_error_pct": None, "information_ratio": None,
            "upside_capture_pct": None, "downside_capture_pct": None,
        }
    strategy = [row[0] for row in rows]
    benchmark = [row[1] for row in rows]
    active = [s - b for s, b in rows]
    s_mean, b_mean, a_mean = mean(strategy), mean(benchmark), mean(active)
    b_variance = sum((value - b_mean) ** 2 for value in benchmark) / (count - 1) if count > 1 else 0.0
    covariance = sum((s - s_mean) * (b - b_mean) for s, b in rows) / (count - 1) if count > 1 else 0.0
    s_variance = sum((value - s_mean) ** 2 for value in strategy) / (count - 1) if count > 1 else 0.0
    beta = covariance / b_variance if b_variance > 0 else None
    correlation = covariance / sqrt(s_variance * b_variance) if s_variance > 0 and b_variance > 0 else None
    active_volatility = stdev(active) if count > 1 else 0.0
    alpha = s_mean - beta * b_mean if beta is not None else None
    up = [(s, b) for s, b in rows if b > 0]
    down = [(s, b) for s, b in rows if b < 0]
    upside_capture = mean(s for s, _ in up) / mean(b for _, b in up) * 100 if up and mean(b for _, b in up) != 0 else None
    downside_capture = mean(s for s, _ in down) / mean(b for _, b in down) * 100 if down and mean(b for _, b in down) != 0 else None
    return {
        "sample_count": count,
        "strategy_mean_return_pct": round(s_mean, 6),
        "benchmark_mean_return_pct": round(b_mean, 6),
        "mean_active_return_pct": round(a_mean, 6),
        "beta": round(beta, 6) if beta is not None else None,
        "correlation": round(correlation, 6) if correlation is not None else None,
        "annualized_alpha_pct": round(alpha * periods_per_year, 6) if alpha is not None else None,
        "annualized_tracking_error_pct": round(active_volatility * sqrt(periods_per_year), 6) if count > 1 else None,
        "information_ratio": round(a_mean / active_volatility * sqrt(periods_per_year), 6) if active_volatility > 0 else None,
        "upside_capture_pct": round(upside_capture, 6) if upside_capture is not None else None,
        "downside_capture_pct": round(downside_capture, 6) if downside_capture is not None else None,
    }


def evaluate_benchmark_relative_performance(
    folds: Iterable[dict[str, Any]], *, periods_per_year: int = 252
) -> dict[str, Any]:
    """Evaluate paired OOS returns with fold-level and pooled benchmark metrics.

    Each fold has observations with timestamp, strategy_return_pct and
    benchmark_return_pct. Timestamps must match by row and folds cannot overlap.
    """
    if isinstance(periods_per_year, bool) or not isinstance(periods_per_year, int) or not 1 <= periods_per_year <= 10000:
        raise ValueError("periods_per_year must be an integer between 1 and 10000")
    raw_folds = list(folds)
    if not raw_folds:
        raise ValueError("at least one out-of-sample fold is required")
    seen: set[int] = set()
    previous_end: datetime | None = None
    pooled: list[tuple[float, float]] = []
    reports = []
    for index, fold in enumerate(raw_folds, start=1):
        if not isinstance(fold, dict):
            raise ValueError("each fold must be an object")
        fold_id = fold.get("fold", index)
        if isinstance(fold_id, bool) or not isinstance(fold_id, int) or fold_id < 1 or fold_id in seen:
            raise ValueError("fold identifiers must be unique positive integers")
        seen.add(fold_id)
        observations = fold.get("observations")
        if not isinstance(observations, list) or not observations:
            raise ValueError(f"fold {fold_id} requires non-empty observations")
        stamps: list[datetime] = []
        paired: list[tuple[float, float]] = []
        for row in observations:
            if not isinstance(row, dict):
                raise ValueError("each paired observation must be an object")
            stamps.append(_timestamp(row.get("timestamp")))
            paired.append((
                _return(row.get("strategy_return_pct"), "strategy_return_pct"),
                _return(row.get("benchmark_return_pct"), "benchmark_return_pct"),
            ))
        if any(stamps[i] <= stamps[i - 1] for i in range(1, len(stamps))):
            raise ValueError(f"fold {fold_id} timestamps must be strictly increasing and unique")
        if previous_end is not None and stamps[0] <= previous_end:
            raise ValueError("out-of-sample folds must be chronological and non-overlapping")
        previous_end = stamps[-1]
        pooled.extend(paired)
        reports.append({
            "fold": fold_id,
            "start": stamps[0].isoformat(),
            "end": stamps[-1].isoformat(),
            "metrics": _metrics(paired, periods_per_year),
        })
    return {
        "fold_count": len(reports),
        "folds": reports,
        "pooled_out_of_sample": _metrics(pooled, periods_per_year),
        "methodology": {
            "active_return": "strategy period return minus synchronized benchmark period return",
            "beta": "sample covariance(strategy, benchmark) divided by sample variance(benchmark)",
            "alpha": "arithmetic per-period intercept (strategy mean minus beta times benchmark mean), multiplied by periods_per_year",
            "tracking_error": "sample standard deviation of active period returns, annualized with square-root scaling",
            "capture": "ratio of arithmetic mean strategy return to arithmetic mean benchmark return in positive or negative benchmark periods",
        },
        "integrity": {
            "paired_timestamps_required": True,
            "folds_chronological_and_non_overlapping": True,
            "source_observations_modified": False,
            "market_data_fetched_or_model_fitted": False,
        },
        "limitations": [
            "Strategy and benchmark returns must be synchronized to identical period boundaries and currency.",
            "Strategy returns should be net of the intended fees, taxes, slippage, sizing and fill assumptions; benchmark return convention must be stated by the caller.",
            "Annualization assumes equally spaced observations and the caller-supplied periods_per_year.",
            "Alpha is a single-benchmark arithmetic intercept, not risk-free-adjusted Jensen alpha or proof of skill.",
            "Capture ratios can be unstable or undefined when the benchmark subset is small or its mean is zero.",
            "Pooled metrics concatenate paired observations; no compounded equity curve is constructed across fold boundaries.",
            "These descriptive metrics do not establish statistical significance or future profitability.",
        ],
    }
