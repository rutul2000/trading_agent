"""Out-of-fold market-regime classification diagnostics.

Consumes caller-supplied labels only; it does not infer regimes, train models,
fetch market data, optimize thresholds, or modify observations.
"""
from __future__ import annotations

from datetime import datetime
from math import isfinite
from statistics import mean
from typing import Any, Iterable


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


def _classification_metrics(rows: list[tuple[str, str]], labels: list[str]) -> dict[str, Any]:
    matrix = {actual: {predicted: 0 for predicted in labels} for actual in labels}
    for actual, predicted in rows:
        matrix[actual][predicted] += 1

    per_class = []
    recalls = []
    f1_values = []
    for label in labels:
        tp = matrix[label][label]
        support = sum(matrix[label].values())
        predicted_count = sum(matrix[actual][label] for actual in labels)
        fp = predicted_count - tp
        fn = support - tp
        precision = tp / predicted_count if predicted_count else 0.0
        recall = tp / support if support else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        if support:
            recalls.append(recall)
            f1_values.append(f1)
        per_class.append({
            "regime": label,
            "support": support,
            "predicted_count": predicted_count,
            "precision": round(precision, 6),
            "recall": round(recall, 6) if support else None,
            "f1": round(f1, 6) if support else None,
        })

    count = len(rows)
    correct = sum(matrix[label][label] for label in labels)
    return {
        "sample_count": count,
        "accuracy": round(correct / count, 6),
        "balanced_accuracy": round(mean(recalls), 6) if recalls else None,
        "macro_f1": round(mean(f1_values), 6) if f1_values else None,
        "confusion_matrix": matrix,
        "per_regime": per_class,
        "actual_regime_distribution": {
            label: round(sum(matrix[label].values()) / count, 6) for label in labels
        },
        "predicted_regime_distribution": {
            label: round(sum(matrix[actual][label] for actual in labels) / count, 6)
            for label in labels
        },
    }


def _transition_metrics(rows: list[tuple[str, str]]) -> dict[str, Any]:
    """Evaluate detection of a regime change between adjacent observations in a fold."""
    pairs = list(zip(rows, rows[1:]))
    if not pairs:
        return {
            "transition_count": 0, "actual_transition_count": 0,
            "predicted_transition_count": 0, "precision": None, "recall": None,
            "f1": None, "agreement": None,
        }
    actual_flags = [left[0] != right[0] for left, right in pairs]
    predicted_flags = [left[1] != right[1] for left, right in pairs]
    tp = sum(a and p for a, p in zip(actual_flags, predicted_flags))
    fp = sum((not a) and p for a, p in zip(actual_flags, predicted_flags))
    fn = sum(a and (not p) for a, p in zip(actual_flags, predicted_flags))
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = 2 * precision * recall / (precision + recall) if precision is not None and recall is not None and precision + recall else None
    return {
        "transition_count": len(pairs),
        "actual_transition_count": sum(actual_flags),
        "predicted_transition_count": sum(predicted_flags),
        "precision": round(precision, 6) if precision is not None else None,
        "recall": round(recall, 6) if recall is not None else None,
        "f1": round(f1, 6) if f1 is not None else None,
        "agreement": round(mean(a == p for a, p in zip(actual_flags, predicted_flags)), 6),
    }


def evaluate_regime_classification(
    folds: Iterable[dict[str, Any]], *, regimes: Iterable[str]
) -> dict[str, Any]:
    """Evaluate supplied regime predictions on chronological, non-overlapping OOF folds.

    Each observation has timestamp, actual_regime and predicted_regime. Regime
    transitions are evaluated only between adjacent observations within a fold.
    """
    labels = list(regimes)
    if len(labels) < 2 or any(not isinstance(x, str) or not x.strip() for x in labels):
        raise ValueError("regimes must contain at least two non-empty string labels")
    if len(set(labels)) != len(labels):
        raise ValueError("regimes must be unique")
    rows = list(folds)
    if not rows:
        raise ValueError("at least one out-of-fold regime fold is required")

    seen: set[int] = set()
    previous_end: datetime | None = None
    parsed_folds = []
    pooled: list[tuple[str, str]] = []
    pooled_transition_pairs: list[tuple[tuple[str, str], tuple[str, str]]] = []
    for index, fold in enumerate(rows, start=1):
        if not isinstance(fold, dict):
            raise ValueError("each fold must be an object")
        fold_id = fold.get("fold", index)
        if isinstance(fold_id, bool) or not isinstance(fold_id, int) or fold_id < 1 or fold_id in seen:
            raise ValueError("fold identifiers must be unique positive integers")
        seen.add(fold_id)
        observations = fold.get("observations")
        if not isinstance(observations, list) or not observations:
            raise ValueError(f"fold {fold_id} requires non-empty observations")
        parsed = []
        for observation in observations:
            if not isinstance(observation, dict):
                raise ValueError("each regime observation must be an object")
            stamp = _timestamp(observation.get("timestamp"))
            actual = observation.get("actual_regime")
            predicted = observation.get("predicted_regime")
            if actual not in labels or predicted not in labels:
                raise ValueError("actual_regime and predicted_regime must belong to regimes")
            parsed.append((stamp, actual, predicted))
        if any(parsed[i][0] <= parsed[i - 1][0] for i in range(1, len(parsed))):
            raise ValueError(f"fold {fold_id} timestamps must be strictly increasing and unique")
        if previous_end is not None and parsed[0][0] <= previous_end:
            raise ValueError("regime folds must be chronological and non-overlapping")
        previous_end = parsed[-1][0]
        pairs = [(actual, predicted) for _, actual, predicted in parsed]
        pooled.extend(pairs)
        pooled_transition_pairs.extend(zip(pairs, pairs[1:]))
        parsed_folds.append({
            "fold": fold_id,
            "start": parsed[0][0].isoformat(),
            "end": parsed[-1][0].isoformat(),
            "rows": pairs,
        })

    fold_reports = []
    for fold in parsed_folds:
        fold_reports.append({
            "fold": fold["fold"],
            "start": fold["start"],
            "end": fold["end"],
            "metrics": _classification_metrics(fold["rows"], labels),
            "transitions": _transition_metrics(fold["rows"]),
        })

    pooled_transitions = _transition_metrics_from_pairs(pooled_transition_pairs)
    return {
        "fold_count": len(fold_reports),
        "regimes": labels,
        "folds": fold_reports,
        "pooled_out_of_fold": _classification_metrics(pooled, labels),
        "pooled_transitions": pooled_transitions,
        "integrity": {
            "predictions_are_caller_supplied": True,
            "folds_chronological_and_non_overlapping": True,
            "transition_metrics_reset_at_fold_boundaries": True,
            "model_fitting_or_regime_inference_performed": False,
            "input_observations_modified": False,
        },
        "limitations": [
            "Reference regime labels are caller-defined; inconsistent labeling policy makes metrics incomparable.",
            "Regime classification is only as reliable as the independently defined reference labels.",
            "Transition metrics evaluate change detection, not the economic cost or tradability of a delayed regime signal.",
            "This diagnostic cannot prove upstream training, feature engineering, or label generation was leakage-free.",
            "Pooled metrics can hide regime imbalance and fold degradation; inspect per-fold and per-regime support.",
        ],
    }


def _transition_metrics_from_pairs(
    pairs: list[tuple[tuple[str, str], tuple[str, str]]]
) -> dict[str, Any]:
    if not pairs:
        return _transition_metrics([])
    actual_flags = [left[0] != right[0] for left, right in pairs]
    predicted_flags = [left[1] != right[1] for left, right in pairs]
    tp = sum(a and p for a, p in zip(actual_flags, predicted_flags))
    fp = sum((not a) and p for a, p in zip(actual_flags, predicted_flags))
    fn = sum(a and (not p) for a, p in zip(actual_flags, predicted_flags))
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = 2 * precision * recall / (precision + recall) if precision is not None and recall is not None and precision + recall else None
    return {
        "transition_count": len(pairs),
        "actual_transition_count": sum(actual_flags),
        "predicted_transition_count": sum(predicted_flags),
        "precision": round(precision, 6) if precision is not None else None,
        "recall": round(recall, 6) if recall is not None else None,
        "f1": round(f1, 6) if f1 is not None else None,
        "agreement": round(mean(a == p for a, p in zip(actual_flags, predicted_flags)), 6),
    }
