from datetime import datetime, timedelta, timezone

import pytest

from app.strategy_engines.regime_performance import evaluate_regime_conditioned_performance


REGIMES = ["bull_trend", "bear_trend", "range"]


def _fold(fold, day, rows):
    start = datetime(2026, 1, day, tzinfo=timezone.utc)
    return {
        "fold": fold,
        "observations": [
            {
                "timestamp": (start + timedelta(days=index)).isoformat(),
                "regime": regime,
                "return_pct": value,
            }
            for index, (regime, value) in enumerate(rows)
        ],
    }


def test_regime_performance_reports_fold_pooled_and_stability_metrics():
    result = evaluate_regime_conditioned_performance([
        _fold(1, 1, [
            ("bull_trend", 1.0), ("bull_trend", -0.5),
            ("range", 0.2), ("bear_trend", -1.0),
        ]),
        _fold(2, 5, [
            ("bull_trend", 0.8), ("range", -0.4),
            ("bear_trend", -0.2), ("bull_trend", 0.6),
        ]),
    ], regimes=REGIMES)

    assert result["fold_count"] == 2
    assert result["pooled_out_of_sample"]["overall"]["sample_count"] == 8
    bull = result["pooled_out_of_sample"]["by_regime"]["bull_trend"]
    assert bull["sample_count"] == 4
    assert bull["mean_return_pct"] == pytest.approx(0.475)
    assert bull["profit_factor"] is not None
    assert result["cross_fold_stability_by_regime"]["bull_trend"]["positive_mean_fold_fraction_pct"] == 100
    assert result["folds"][0]["by_regime"]["range"]["sample_count"] == 1
    assert result["integrity"]["model_fitting_or_regime_inference_performed"] is False


def test_regime_performance_keeps_absent_regime_visible_and_handles_no_losses():
    result = evaluate_regime_conditioned_performance([
        _fold(1, 1, [("bull_trend", 0.5), ("bull_trend", 1.0)])
    ], regimes=REGIMES)
    bear = result["pooled_out_of_sample"]["by_regime"]["bear_trend"]
    assert bear["sample_count"] == 0
    assert bear["mean_return_pct"] is None
    assert result["pooled_out_of_sample"]["by_regime"]["bull_trend"]["profit_factor"] is None
    assert result["cross_fold_stability_by_regime"]["range"]["folds_with_observations"] == 0


def test_regime_performance_rejects_bad_labels_timestamps_and_non_finite_returns():
    with pytest.raises(ValueError, match="belong to regimes"):
        evaluate_regime_conditioned_performance([
            _fold(1, 1, [("unknown", 1.0)])
        ], regimes=REGIMES)
    with pytest.raises(ValueError, match="timezone"):
        evaluate_regime_conditioned_performance([{
            "observations": [{
                "timestamp": "2026-01-01T00:00:00",
                "regime": "bull_trend",
                "return_pct": 1.0,
            }]
        }], regimes=REGIMES)
    with pytest.raises(ValueError, match="finite"):
        evaluate_regime_conditioned_performance([
            _fold(1, 1, [("bull_trend", float("nan"))])
        ], regimes=REGIMES)


def test_regime_performance_rejects_overlapping_folds_and_total_loss_period():
    with pytest.raises(ValueError, match="non-overlapping"):
        evaluate_regime_conditioned_performance([
            _fold(1, 1, [("bull_trend", 1.0), ("range", 0.5)]),
            _fold(2, 2, [("range", 0.2)]),
        ], regimes=REGIMES)
    with pytest.raises(ValueError, match="greater than -100"):
        evaluate_regime_conditioned_performance([
            _fold(1, 1, [("bull_trend", -100)])
        ], regimes=REGIMES)


def test_regime_performance_rejects_duplicate_regimes_and_duplicate_timestamps():
    with pytest.raises(ValueError, match="unique"):
        evaluate_regime_conditioned_performance([
            _fold(1, 1, [("bull_trend", 1.0)])
        ], regimes=["bull_trend", "bull_trend"])
    duplicate = _fold(1, 1, [("bull_trend", 1.0), ("range", 0.5)])
    duplicate["observations"][1]["timestamp"] = duplicate["observations"][0]["timestamp"]
    with pytest.raises(ValueError, match="strictly increasing"):
        evaluate_regime_conditioned_performance([duplicate], regimes=REGIMES)
