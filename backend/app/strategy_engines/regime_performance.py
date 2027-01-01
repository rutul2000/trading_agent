"""Regime-conditioned strategy return diagnostics.

Consumes caller-supplied realized, net-of-cost period returns and independently
assigned regime labels. It does not infer regimes, fit models, fetch data, or
simulate execution.
"""
from __future__ import annotations

from datetime import datetime
from math import isfinite, sqrt
from statistics import mean, median, pstdev
from typing import Any, Iterable


def _aware_timestamp(value: Any) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("timestamps must be non-empty ISO-8601 strings")
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("timestamps must be valid ISO-8601 values") from exc
    if result.tzinfo is None:
        raise ValueError("timestamps must include a timezone")
    return result


def _finite_return(value: Any) -> float:
    if isinstance(value, bool):
        raise ValueError("return_pct must be a finite number")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("return_pct must be a finite number") from exc
    if not isfinite(result):
        raise ValueError("return_pct must be a finite number")
    if result <= -100:
        raise ValueError("return_pct must be greater than -100 percent")
    return result


def _return_summary(values: list[float]) -> dict[str, Any]:
    if not values:
        return {
            "sample_count": 0, "mean_return_pct": None, "median_return_pct": None,
            "volatility_pct": None, "win_rate_pct": None, "profit_factor": None,
            "average_win_pct": None, "average_loss_pct": None,
            "best_period_pct": None, "worst_period_pct": None,
            "downside_deviation_pct": None,
        }
    wins = [value for value in values if value > 0]
    losses = [value for value in values if value < 0]
    gross_profit = sum(wins)
    gross_loss = -sum(losses)
    downside = [min(value, 0.0) for value in values]
    return {
        "sample_count": len(values),
        "mean_return_pct": round(mean(values), 6),
        "median_return_pct": round(median(values), 6),
        "volatility_pct": round(pstdev(values), 6),
        "win_rate_pct": round(len(wins) / len(values) * 100, 4),
        "profit_factor": round(gross_profit / gross_loss, 6) if gross_loss > 0 else None,
        "average_win_pct": round(mean(wins), 6) if wins else None,
        "average_loss_pct": round(mean(losses), 6) if losses else None,
        "best_period_pct": round(max(values), 6),
        "worst_period_pct": round(min(values), 6),
        "downside_deviation_pct": round(sqrt(mean(value * value for value in downside)), 6),
    }


def evaluate_regime_conditioned_performance(
    folds: Iterable[dict[str, Any]], *, regimes: Iterable[str]
) -> dict[str, Any]:
    """Summarize net strategy returns by regime and across independent OOS folds.

    Every period has timestamp, regime, and return_pct. Fold boundaries are
    preserved; no compounded or annualized return is reported because periods
    within a regime may be intermittent and need not be equally spaced.
    """
    labels = list(regimes)
    if len(labels) < 2 or any(not isinstance(label, str) or not label.strip() for label in labels):
        raise ValueError("regimes must contain at least two non-empty string labels")
    if len(set(labels)) != len(labels):
        raise ValueError("regimes must be unique")
    raw_folds = list(folds)
    if not raw_folds:
        raise ValueError("at least one out-of-sample fold is required")

    seen_ids: set[int] = set()
    previous_end: datetime | None = None
    pooled_by_regime: dict[str, list[float]] = {label: [] for label in labels}
    fold_reports: list[dict[str, Any]] = []
    fold_means: dict[str, list[float]] = {label: [] for label in labels}
    fold_counts: dict[str, int] = {label: 0 for label in labels}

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
        by_regime = {label: [] for label in labels}
        for row in observations:
            if not isinstance(row, dict):
                raise ValueError("each period observation must be an object")
            stamp = _aware_timestamp(row.get("timestamp"))
            regime = row.get("regime")
            if regime not in labels:
                raise ValueError("each observation regime must belong to regimes")
            value = _finite_return(row.get("return_pct"))
            stamps.append(stamp)
            by_regime[regime].append(value)
        if any(stamps[i] <= stamps[i - 1] for i in range(1, len(stamps))):
            raise ValueError(f"fold {fold_id} timestamps must be strictly increasing and unique")
        if previous_end is not None and stamps[0] <= previous_end:
            raise ValueError("out-of-sample folds must be chronological and non-overlapping")
        previous_end = stamps[-1]

        per_regime = {}
        for label in labels:
            values = by_regime[label]
            pooled_by_regime[label].extend(values)
            if values:
                fold_counts[label] += 1
                fold_means[label].append(mean(values))
            per_regime[label] = _return_summary(values)
        all_values = [value for values in by_regime.values() for value in values]
        fold_reports.append({
            "fold": fold_id,
            "start": stamps[0].isoformat(),
            "end": stamps[-1].isoformat(),
            "overall": _return_summary(all_values),
            "by_regime": per_regime,
        })

    pooled = {}
    stability = {}
    for label in labels:
        values = pooled_by_regime[label]
        means = fold_means[label]
        pooled[label] = _return_summary(values)
        stability[label] = {
            "folds_with_observations": fold_counts[label],
            "positive_mean_fold_fraction_pct": round(
                sum(value > 0 for value in means) / len(means) * 100, 4
            ) if means else None,
            "mean_fold_return_pct": round(mean(means), 6) if means else None,
            "fold_mean_dispersion_pct": round(pstdev(means), 6) if len(means) > 1 else (0.0 if means else None),
            "worst_fold_mean_return_pct": round(min(means), 6) if means else None,
            "best_fold_mean_return_pct": round(max(means), 6) if means else None,
        }

    all_pooled = [value for values in pooled_by_regime.values() for value in values]
    return {
        "fold_count": len(fold_reports),
        "regimes": labels,
        "folds": fold_reports,
        "pooled_out_of_sample": {
            "overall": _return_summary(all_pooled),
            "by_regime": pooled,
        },
        "cross_fold_stability_by_regime": stability,
        "integrity": {
            "folds_chronological_and_non_overlapping": True,
            "returns_consumed_as_supplied": True,
            "regime_labels_consumed_as_supplied": True,
            "model_fitting_or_regime_inference_performed": False,
            "source_observations_modified": False,
        },
        "limitations": [
            "Returns must already reflect the intended fees, taxes, slippage, position sizing and fill assumptions.",
            "Regime labels must be generated independently and without future information; this endpoint cannot verify their provenance.",
            "Regime-conditioned samples may be sparse or imbalanced; inspect sample counts and fold-level dispersion before comparing regimes.",
            "No annualized or compounded regime return is reported because observations for a regime may be intermittent and unequally spaced.",
            "Profit factor is undefined when there are no losing observations; null does not imply zero risk.",
            "These descriptive metrics do not establish statistical significance, causality, or future profitability.",
        ],
    }
