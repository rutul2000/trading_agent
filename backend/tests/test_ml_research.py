from datetime import datetime, timedelta, timezone

import pytest

from app.strategy_engines.ml_research import (
    evaluate_attribution_stability,
    evaluate_probability_calibration,
)


def _stamp(day, minute=0):
    return (datetime(2026, 1, day, tzinfo=timezone.utc) + timedelta(minutes=minute)).isoformat()


def _prediction_fold(fold, start_day, values):
    return {
        "fold": fold,
        "predictions": [
            {"timestamp": _stamp(start_day, index), "probability": probability, "outcome": outcome}
            for index, (probability, outcome) in enumerate(values)
        ],
    }


def test_probability_calibration_reports_fold_and_pooled_brier_logloss_and_reliability():
    result = evaluate_probability_calibration([
        _prediction_fold(1, 1, [(0.9, 1), (0.8, 1), (0.2, 0), (0.1, 0)]),
        _prediction_fold(2, 2, [(0.7, 1), (0.4, 0), (0.6, 1), (0.3, 0)]),
    ], bins=5, threshold=0.5)

    pooled = result["pooled_out_of_fold"]
    assert result["fold_count"] == 2
    assert pooled["sample_count"] == 8
    assert pooled["positive_count"] == 4
    assert pooled["brier_score"] == pytest.approx(0.0875)
    assert pooled["log_loss"] > 0
    assert len(pooled["reliability_bins"]) == 5
    assert pooled["classification_at_fixed_threshold"]["accuracy"] == 1
    assert result["integrity"]["model_fitting_or_threshold_optimization_performed"] is False


def test_probability_calibration_rejects_invalid_probabilities_labels_and_timestamps():
    with pytest.raises(ValueError, match="between 0 and 1"):
        evaluate_probability_calibration([_prediction_fold(1, 1, [(1.1, 1)])])
    with pytest.raises(ValueError, match="binary"):
        evaluate_probability_calibration([_prediction_fold(1, 1, [(0.5, 2)])])
    with pytest.raises(ValueError, match="timezone"):
        evaluate_probability_calibration([{
            "predictions": [{"timestamp": "2026-01-01T00:00:00", "probability": 0.5, "outcome": 1}]
        }])


def test_probability_calibration_rejects_overlapping_folds_and_bad_configuration():
    with pytest.raises(ValueError, match="non-overlapping"):
        evaluate_probability_calibration([
            _prediction_fold(1, 1, [(0.8, 1), (0.2, 0)]),
            _prediction_fold(2, 1, [(0.7, 1)]),
        ])
    with pytest.raises(ValueError, match="bins"):
        evaluate_probability_calibration([_prediction_fold(1, 1, [(0.8, 1)])], bins=1)
    with pytest.raises(ValueError, match="threshold"):
        evaluate_probability_calibration([_prediction_fold(1, 1, [(0.8, 1)])], threshold=1)


def _attribution_fold(fold, day, values):
    return {
        "fold": fold,
        "start": _stamp(day),
        "end": _stamp(day, 30),
        "attributions": values,
    }


def test_attribution_stability_reports_rank_overlap_magnitude_and_sign_consistency():
    result = evaluate_attribution_stability([
        _attribution_fold(1, 1, {"ema": 0.8, "rsi": -0.4, "vwap": 0.2}),
        _attribution_fold(2, 2, {"ema": 0.7, "rsi": -0.3, "vwap": 0.1}),
        _attribution_fold(3, 3, {"ema": 0.9, "rsi": -0.5, "vwap": 0.2}),
    ], top_k=2)

    assert result["fold_count"] == 3
    assert result["rank_stability"]["mean_pairwise_spearman_abs_attribution"] == 1
    assert result["rank_stability"]["mean_pairwise_top_k_overlap"] == 1
    assert result["features"][0]["feature"] == "ema"
    rsi = next(row for row in result["features"] if row["feature"] == "rsi")
    assert rsi["sign_consistency"] == 1
    assert result["integrity"]["same_feature_universe_across_folds"] is True


def test_attribution_stability_rejects_mismatched_features_and_invalid_folds():
    with pytest.raises(ValueError, match="same feature set"):
        evaluate_attribution_stability([
            _attribution_fold(1, 1, {"ema": 0.5, "rsi": 0.2}),
            _attribution_fold(2, 2, {"ema": 0.4, "macd": 0.1}),
        ])
    with pytest.raises(ValueError, match="non-overlapping"):
        evaluate_attribution_stability([
            _attribution_fold(1, 1, {"ema": 0.5, "rsi": 0.2}),
            _attribution_fold(2, 1, {"ema": 0.4, "rsi": 0.1}),
        ])
    with pytest.raises(ValueError, match="at least two"):
        evaluate_attribution_stability([
            _attribution_fold(1, 1, {"ema": 0.5, "rsi": 0.2}),
        ])


def test_attribution_stability_handles_zero_attributions_without_nan():
    result = evaluate_attribution_stability([
        _attribution_fold(1, 1, {"ema": 0.0, "rsi": 0.0}),
        _attribution_fold(2, 2, {"ema": 0.0, "rsi": 0.0}),
    ])
    assert result["rank_stability"]["mean_pairwise_spearman_abs_attribution"] is None
    assert all(row["sign_consistency"] is None for row in result["features"])
