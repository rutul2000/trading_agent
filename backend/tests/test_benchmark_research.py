from datetime import datetime, timedelta, timezone

import pytest

from app.strategy_engines.benchmark_research import evaluate_benchmark_relative_performance


def _fold(fold, day, pairs):
    start = datetime(2026, 1, day, tzinfo=timezone.utc)
    return {
        "fold": fold,
        "observations": [
            {
                "timestamp": (start + timedelta(days=i)).isoformat(),
                "strategy_return_pct": strategy,
                "benchmark_return_pct": benchmark,
            }
            for i, (strategy, benchmark) in enumerate(pairs)
        ],
    }


def test_benchmark_research_reports_paired_metrics_per_fold_and_pooled():
    result = evaluate_benchmark_relative_performance([
        _fold(1, 1, [(1.2, 1.0), (-0.4, -0.5), (0.8, 0.5), (-0.2, -0.3)]),
        _fold(2, 6, [(1.0, 0.8), (-0.1, -0.2), (0.5, 0.4), (-0.3, -0.4)]),
    ])
    metrics = result["pooled_out_of_sample"]
    assert result["fold_count"] == 2
    assert metrics["sample_count"] == 8
    assert metrics["mean_active_return_pct"] > 0
    assert metrics["beta"] is not None
    assert metrics["correlation"] is not None
    assert metrics["annualized_tracking_error_pct"] is not None
    assert metrics["information_ratio"] is not None
    assert metrics["upside_capture_pct"] is not None
    assert metrics["downside_capture_pct"] is not None
    assert result["folds"][0]["metrics"]["sample_count"] == 4


def test_benchmark_research_handles_zero_benchmark_variance_and_single_sample():
    result = evaluate_benchmark_relative_performance([
        _fold(1, 1, [(0.5, 0.0)])
    ])
    metrics = result["pooled_out_of_sample"]
    assert metrics["beta"] is None
    assert metrics["correlation"] is None
    assert metrics["annualized_alpha_pct"] is None
    assert metrics["annualized_tracking_error_pct"] is None
    assert metrics["information_ratio"] is None


def test_benchmark_research_rejects_bad_timestamps_returns_and_fold_overlap():
    with pytest.raises(ValueError, match="timezone"):
        evaluate_benchmark_relative_performance([{"observations": [{
            "timestamp": "2026-01-01T00:00:00",
            "strategy_return_pct": 1,
            "benchmark_return_pct": 1,
        }]}])
    with pytest.raises(ValueError, match="greater than -100"):
        evaluate_benchmark_relative_performance([
            _fold(1, 1, [(-100, 0)])
        ])
    with pytest.raises(ValueError, match="non-overlapping"):
        evaluate_benchmark_relative_performance([
            _fold(1, 1, [(1, 0.5), (1, 0.5)]),
            _fold(2, 2, [(1, 0.5)]),
        ])


def test_benchmark_research_requires_valid_periodicity_and_nonempty_folds():
    with pytest.raises(ValueError, match="periods_per_year"):
        evaluate_benchmark_relative_performance([_fold(1, 1, [(1, 0.5)])], periods_per_year=0)
    with pytest.raises(ValueError, match="at least one"):
        evaluate_benchmark_relative_performance([], periods_per_year=252)
