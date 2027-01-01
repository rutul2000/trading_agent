"""Leakage-aware ML research diagnostics for out-of-fold predictions and attributions.

These functions consume caller-supplied fold outputs only. They do not fit models,
select features, tune thresholds, fetch market data, or modify observations.
"""
from __future__ import annotations

from datetime import datetime
from math import isfinite, log, sqrt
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


def _finite(value: Any, name: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a finite number")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a finite number") from exc
    if not isfinite(result):
        raise ValueError(f"{name} must be a finite number")
    return result


def _validate_fold_predictions(folds: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = list(folds)
    if not rows:
        raise ValueError("at least one out-of-fold prediction fold is required")
    seen: set[int] = set()
    previous_end: datetime | None = None
    validated = []
    for index, fold in enumerate(rows, start=1):
        if not isinstance(fold, dict):
            raise ValueError("each fold must be an object")
        fold_id = fold.get("fold", index)
        if isinstance(fold_id, bool) or not isinstance(fold_id, int) or fold_id < 1 or fold_id in seen:
            raise ValueError("fold identifiers must be unique positive integers")
        seen.add(fold_id)
        predictions = fold.get("predictions")
        if not isinstance(predictions, list) or not predictions:
            raise ValueError(f"fold {fold_id} requires non-empty predictions")
        parsed = []
        for row in predictions:
            if not isinstance(row, dict):
                raise ValueError("each prediction must be an object")
            stamp = _timestamp(row.get("timestamp"))
            probability = _finite(row.get("probability"), "probability")
            outcome = row.get("outcome")
            if not 0 <= probability <= 1:
                raise ValueError("probability must be between 0 and 1")
            if isinstance(outcome, bool):
                label = int(outcome)
            elif isinstance(outcome, int) and outcome in (0, 1):
                label = outcome
            else:
                raise ValueError("outcome must be a binary 0/1 label")
            parsed.append((stamp, probability, label))
        if any(parsed[i][0] <= parsed[i - 1][0] for i in range(1, len(parsed))):
            raise ValueError(f"fold {fold_id} timestamps must be strictly increasing and unique")
        if previous_end is not None and parsed[0][0] <= previous_end:
            raise ValueError("prediction folds must be chronological and non-overlapping")
        previous_end = parsed[-1][0]
        validated.append({"fold": fold_id, "rows": parsed})
    return validated


def _calibration_metrics(rows: list[tuple[datetime, float, int]], bins: int, threshold: float) -> dict[str, Any]:
    probabilities = [row[1] for row in rows]
    outcomes = [row[2] for row in rows]
    count = len(rows)
    brier = mean((prob - outcome) ** 2 for prob, outcome in zip(probabilities, outcomes))
    epsilon = 1e-15
    log_loss = -mean(
        outcome * log(max(epsilon, min(1 - epsilon, prob)))
        + (1 - outcome) * log(max(epsilon, min(1 - epsilon, 1 - prob)))
        for prob, outcome in zip(probabilities, outcomes)
    )
    buckets: list[list[tuple[float, int]]] = [[] for _ in range(bins)]
    for probability, outcome in zip(probabilities, outcomes):
        bucket = min(bins - 1, int(probability * bins))
        buckets[bucket].append((probability, outcome))
    reliability = []
    ece = 0.0
    mce = 0.0
    for index, bucket in enumerate(buckets):
        if not bucket:
            reliability.append({
                "bin": index, "lower_bound": index / bins,
                "upper_bound": (index + 1) / bins,
                "count": 0, "mean_probability": None, "observed_frequency": None,
                "absolute_calibration_error": None,
            })
            continue
        avg_probability = mean(item[0] for item in bucket)
        observed = mean(item[1] for item in bucket)
        error = abs(avg_probability - observed)
        ece += len(bucket) / count * error
        mce = max(mce, error)
        reliability.append({
            "bin": index, "lower_bound": index / bins,
            "upper_bound": (index + 1) / bins,
            "count": len(bucket), "mean_probability": round(avg_probability, 6),
            "observed_frequency": round(observed, 6),
            "absolute_calibration_error": round(error, 6),
        })
    predicted = [int(prob >= threshold) for prob in probabilities]
    tp = sum(p == 1 and y == 1 for p, y in zip(predicted, outcomes))
    tn = sum(p == 0 and y == 0 for p, y in zip(predicted, outcomes))
    fp = sum(p == 1 and y == 0 for p, y in zip(predicted, outcomes))
    fn = sum(p == 0 and y == 1 for p, y in zip(predicted, outcomes))
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = 2 * precision * recall / (precision + recall) if precision is not None and recall is not None and precision + recall else None
    return {
        "sample_count": count,
        "positive_count": sum(outcomes),
        "negative_count": count - sum(outcomes),
        "positive_rate": round(mean(outcomes), 6),
        "brier_score": round(brier, 8),
        "log_loss": round(log_loss, 8),
        "expected_calibration_error": round(ece, 8),
        "maximum_calibration_error": round(mce, 8),
        "reliability_bins": reliability,
        "classification_at_fixed_threshold": {
            "threshold": threshold, "accuracy": round((tp + tn) / count, 6),
            "precision": round(precision, 6) if precision is not None else None,
            "recall": round(recall, 6) if recall is not None else None,
            "f1": round(f1, 6) if f1 is not None else None,
            "true_positive": tp, "true_negative": tn,
            "false_positive": fp, "false_negative": fn,
        },
    }


def evaluate_probability_calibration(
    folds: Iterable[dict[str, Any]], *, bins: int = 10, threshold: float = 0.5
) -> dict[str, Any]:
    """Evaluate binary probabilities from chronological, out-of-fold predictions."""
    if isinstance(bins, bool) or not isinstance(bins, int) or not 2 <= bins <= 50:
        raise ValueError("bins must be an integer between 2 and 50")
    threshold = _finite(threshold, "threshold")
    if not 0 < threshold < 1:
        raise ValueError("threshold must be strictly between 0 and 1")
    parsed = _validate_fold_predictions(folds)
    reports = []
    pooled = []
    for fold in parsed:
        pooled.extend(fold["rows"])
        reports.append({
            "fold": fold["fold"],
            "start": fold["rows"][0][0].isoformat(),
            "end": fold["rows"][-1][0].isoformat(),
            "metrics": _calibration_metrics(fold["rows"], bins, threshold),
        })
    return {
        "fold_count": len(reports),
        "folds": reports,
        "pooled_out_of_fold": _calibration_metrics(pooled, bins, threshold),
        "configuration": {"binning": "fixed-width probability bins", "bins": bins, "classification_threshold": threshold},
        "integrity": {
            "predictions_are_caller_supplied": True,
            "folds_chronological_and_non_overlapping": True,
            "model_fitting_or_threshold_optimization_performed": False,
            "input_observations_modified": False,
        },
        "limitations": [
            "Calibration is meaningful only when predictions are genuinely out-of-fold and labels were not used in model fitting or selection.",
            "This diagnostic cannot prove that upstream predictions are leakage-free or that a holdout remained untouched.",
            "Fixed-width bins can be noisy with small samples; inspect bin counts and report uncertainty before deployment.",
            "Binary classification only; multi-class and event-time/return-distribution calibration are not included.",
            "The supplied threshold is descriptive and is not optimized by this function.",
        ],
    }


def _average_ranks(values: dict[str, float]) -> dict[str, float]:
    ordered = sorted(values.items(), key=lambda item: item[1])
    ranks: dict[str, float] = {}
    index = 0
    while index < len(ordered):
        end = index + 1
        while end < len(ordered) and ordered[end][1] == ordered[index][1]:
            end += 1
        rank = (index + 1 + end) / 2
        for feature, _ in ordered[index:end]:
            ranks[feature] = rank
        index = end
    return ranks


def _spearman(left: dict[str, float], right: dict[str, float]) -> float | None:
    a, b = _average_ranks(left), _average_ranks(right)
    av, bv = mean(a.values()), mean(b.values())
    covariance = sum((a[key] - av) * (b[key] - bv) for key in a)
    denom_a = sqrt(sum((value - av) ** 2 for value in a.values()))
    denom_b = sqrt(sum((value - bv) ** 2 for value in b.values()))
    return covariance / (denom_a * denom_b) if denom_a and denom_b else None


def evaluate_attribution_stability(
    folds: Iterable[dict[str, Any]], *, top_k: int = 10
) -> dict[str, Any]:
    """Compare signed feature attributions across independent chronological folds."""
    rows = list(folds)
    if len(rows) < 2:
        raise ValueError("at least two attribution folds are required")
    if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 1:
        raise ValueError("top_k must be a positive integer")
    seen: set[int] = set()
    previous_end: datetime | None = None
    parsed = []
    feature_set: set[str] | None = None
    for index, fold in enumerate(rows, start=1):
        if not isinstance(fold, dict):
            raise ValueError("each attribution fold must be an object")
        fold_id = fold.get("fold", index)
        if isinstance(fold_id, bool) or not isinstance(fold_id, int) or fold_id < 1 or fold_id in seen:
            raise ValueError("fold identifiers must be unique positive integers")
        seen.add(fold_id)
        start, end = _timestamp(fold.get("start")), _timestamp(fold.get("end"))
        if start > end or (previous_end is not None and start <= previous_end):
            raise ValueError("attribution folds must be chronological and non-overlapping")
        previous_end = end
        raw = fold.get("attributions")
        if not isinstance(raw, dict) or not raw:
            raise ValueError("each fold requires a non-empty attributions object")
        values = {}
        for feature, value in raw.items():
            if not isinstance(feature, str) or not feature.strip():
                raise ValueError("feature names must be non-empty strings")
            values[feature.strip()] = _finite(value, f"attribution for {feature}")
        current = set(values)
        if feature_set is None:
            feature_set = current
        elif current != feature_set:
            raise ValueError("all folds must contain the same feature set")
        parsed.append({"fold": fold_id, "start": start, "end": end, "values": values})
    assert feature_set is not None
    features = sorted(feature_set)
    if len(features) < 2:
        raise ValueError("at least two features are required for rank stability")
    k = min(top_k, len(features))
    pair_correlations = []
    pair_overlaps = []
    for left_index in range(len(parsed)):
        for right_index in range(left_index + 1, len(parsed)):
            left, right = parsed[left_index]["values"], parsed[right_index]["values"]
            correlation = _spearman(
                {key: abs(value) for key, value in left.items()},
                {key: abs(value) for key, value in right.items()},
            )
            if correlation is not None:
                pair_correlations.append(correlation)
            left_top = set(sorted(features, key=lambda key: (-abs(left[key]), key))[:k])
            right_top = set(sorted(features, key=lambda key: (-abs(right[key]), key))[:k])
            pair_overlaps.append(len(left_top & right_top) / k)
    feature_reports = []
    for feature in features:
        values = [fold["values"][feature] for fold in parsed]
        magnitudes = [abs(value) for value in values]
        nonzero_signs = [1 if value > 0 else -1 for value in values if value != 0]
        positive = sum(value > 0 for value in values)
        negative = sum(value < 0 for value in values)
        nonzero = positive + negative
        feature_reports.append({
            "feature": feature,
            "mean_absolute_attribution": round(mean(magnitudes), 8),
            "mean_signed_attribution": round(mean(values), 8),
            "mean_absolute_share": round(
                mean(magnitudes) / mean(sum(abs(v) for v in fold["values"].values()) for fold in parsed), 8
            ) if any(sum(abs(v) for v in fold["values"].values()) > 0 for fold in parsed) else 0.0,
            "sign_consistency": round(max(positive, negative) / nonzero, 6) if nonzero else None,
            "nonzero_fold_count": nonzero,
        })
    feature_reports.sort(key=lambda item: (-item["mean_absolute_attribution"], item["feature"]))
    return {
        "fold_count": len(parsed),
        "feature_count": len(features),
        "top_k": k,
        "rank_stability": {
            "mean_pairwise_spearman_abs_attribution": round(mean(pair_correlations), 6) if pair_correlations else None,
            "mean_pairwise_top_k_overlap": round(mean(pair_overlaps), 6) if pair_overlaps else None,
            "pair_count": len(pair_overlaps),
        },
        "features": feature_reports,
        "integrity": {
            "folds_chronological_and_non_overlapping": True,
            "same_feature_universe_across_folds": True,
            "model_fitting_or_feature_selection_performed": False,
            "input_attributions_modified": False,
        },
        "limitations": [
            "Attributions must be computed independently using each fold's training-only fitted model and test-period observations.",
            "Attribution magnitudes are comparable only when feature scaling, model output, attribution method and background/reference policy are consistent across folds.",
            "Rank stability measures consistency, not causality or predictive value; correlated features can redistribute attribution.",
            "This function does not compute SHAP values or choose features.",
        ],
    }
