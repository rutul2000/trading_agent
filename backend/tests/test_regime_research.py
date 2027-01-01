from datetime import datetime, timedelta, timezone

import pytest

from app.strategy_engines.regime_research import evaluate_regime_classification


def _stamp(day, minute=0):
    return (datetime(2026, 1, day, tzinfo=timezone.utc) + timedelta(minutes=minute)).isoformat()


def _fold(fold, day, pairs):
    return {
        "fold": fold,
        "observations": [
            {"timestamp": _stamp(day, index), "actual_regime": actual, "predicted_regime": predicted}
            for index, (actual, predicted) in enumerate(pairs)
        ],
    }


REGIMES = ["bull_trend", "bear_trend", "range"]


def test_regime_classification_reports_confusion_macro_metrics_and_transitions():
    result = evaluate_regime_classification([
        _fold(1, 1, [
            ("bull_trend", "bull_trend"),
            ("bull_trend", "bull_trend"),
            ("range", "bull_trend"),
            ("range", "range"),
        ]),
        _fold(2, 2, [
            ("bear_trend", "bear_trend"),
            ("bear_trend", "range"),
            ("range", "range"),
        ]),
    ], regimes=REGIMES)

    pooled = result["pooled_out_of_fold"]
    assert result["fold_count"] == 2
    assert pooled["sample_count"] == 7
    assert pooled["confusion_matrix"]["range"]["bull_trend"] == 1
    assert pooled["accuracy"] == pytest.approx(5 / 7)
    assert pooled["balanced_accuracy"] is not None
    assert pooled["macro_f1"] is not None
    assert result["pooled_transitions"]["transition_count"] == 5
    assert result["integrity"]["transition_metrics_reset_at_fold_boundaries"] is True


def test_regime_classification_keeps_absent_regimes_visible():
    result = evaluate_regime_classification([
        _fold(1, 1, [("bull_trend", "bull_trend"), ("bull_trend", "range")])
    ], regimes=REGIMES)
    absent = next(row for row in result["pooled_out_of_fold"]["per_regime"] if row["regime"] == "bear_trend")
    assert absent["support"] == 0
    assert absent["recall"] is None
    assert result["pooled_out_of_fold"]["actual_regime_distribution"]["bear_trend"] == 0


def test_regime_classification_rejects_invalid_labels_timestamps_and_fold_overlap():
    with pytest.raises(ValueError, match="belong to regimes"):
        evaluate_regime_classification([
            _fold(1, 1, [("bull_trend", "unknown")])
        ], regimes=REGIMES)
    with pytest.raises(ValueError, match="timezone"):
        evaluate_regime_classification([{
            "observations": [{
                "timestamp": "2026-01-01T00:00:00",
                "actual_regime": "bull_trend",
                "predicted_regime": "bull_trend",
            }]
        }], regimes=REGIMES)
    with pytest.raises(ValueError, match="non-overlapping"):
        evaluate_regime_classification([
            _fold(1, 1, [("bull_trend", "bull_trend"), ("range", "range")]),
            _fold(2, 1, [("range", "range")]),
        ], regimes=REGIMES)


def test_regime_classification_rejects_duplicate_or_insufficient_regime_universe():
    with pytest.raises(ValueError, match="unique"):
        evaluate_regime_classification([
            _fold(1, 1, [("bull_trend", "bull_trend")])
        ], regimes=["bull_trend", "bull_trend"])
    with pytest.raises(ValueError, match="at least two"):
        evaluate_regime_classification([
            _fold(1, 1, [("bull_trend", "bull_trend")])
        ], regimes=["bull_trend"])
