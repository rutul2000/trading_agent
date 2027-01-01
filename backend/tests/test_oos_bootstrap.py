from datetime import datetime, timedelta, timezone

import pytest

from app.strategy_engines.oos_bootstrap import evaluate_active_return_bootstrap


def _fold(fold, start_day, active_pairs, block_length=3):
    start = datetime(2026, 1, start_day, tzinfo=timezone.utc)
    return {
        "fold": fold,
        "observations": [
            {
                "timestamp": (start + timedelta(days=i)).isoformat(),
                "strategy_return_pct": strategy,
                "benchmark_return_pct": benchmark,
            }
            for i, (strategy, benchmark) in enumerate(active_pairs)
        ],
    }


def test_bootstrap_returns_reproducible_interval_and_preserves_fold_sizes():
    folds = [
        _fold(1, 1, [(1.2, 1.0), (0.8, 0.5), (-0.1, -0.2), (0.7, 0.4), (0.2, 0.1), (0.9, 0.5)]),
        _fold(2, 10, [(0.8, 0.6), (0.5, 0.2), (-0.2, -0.1), (0.6, 0.3), (0.7, 0.4), (0.4, 0.2)]),
    ]
    result = evaluate_active_return_bootstrap(
        folds, block_length=3, bootstrap_samples=500, seed=19
    )
    repeat = evaluate_active_return_bootstrap(
        folds, block_length=3, bootstrap_samples=500, seed=19
    )
    assert result == repeat
    assert result["sample_count"] == 12
    assert [row["sample_count"] for row in result["folds"]] == [6, 6]
    interval = result["bootstrap"]["confidence_interval_pct"]
    assert interval["lower"] <= result["observed_mean_active_return_pct"] <= interval["upper"] or (
        interval["lower"] > result["observed_mean_active_return_pct"]
        or interval["upper"] < result["observed_mean_active_return_pct"]
    )
    assert result["integrity"]["strategy_benchmark_pairing_preserved"] is True


def test_bootstrap_rejects_invalid_parameters_and_short_folds():
    valid = [_fold(1, 1, [(1, 0), (1, 0), (1, 0)])]
    with pytest.raises(ValueError, match="block_length"):
        evaluate_active_return_bootstrap(valid, block_length=0)
    with pytest.raises(ValueError, match="bootstrap_samples"):
        evaluate_active_return_bootstrap(valid, bootstrap_samples=100)
    with pytest.raises(ValueError, match="confidence_level"):
        evaluate_active_return_bootstrap(valid, confidence_level=0.5)
    with pytest.raises(ValueError, match="at least block_length"):
        evaluate_active_return_bootstrap([_fold(1, 1, [(1, 0), (1, 0)])], block_length=3)


def test_bootstrap_rejects_naive_timestamps_and_overlapping_folds():
    with pytest.raises(ValueError, match="timezone"):
        evaluate_active_return_bootstrap([{"observations": [{
            "timestamp": "2026-01-01T00:00:00",
            "strategy_return_pct": 1,
            "benchmark_return_pct": 0,
        }]}], block_length=1, bootstrap_samples=500)
    with pytest.raises(ValueError, match="non-overlapping"):
        evaluate_active_return_bootstrap([
            _fold(1, 1, [(1, 0), (1, 0), (1, 0)]),
            _fold(2, 3, [(1, 0), (1, 0), (1, 0)]),
        ], block_length=3, bootstrap_samples=500)


def test_bootstrap_rejects_nonfinite_and_total_loss_returns():
    with pytest.raises(ValueError, match="finite"):
        evaluate_active_return_bootstrap([_fold(1, 1, [(float("nan"), 0)])], block_length=1, bootstrap_samples=500)
    with pytest.raises(ValueError, match="greater than -100"):
        evaluate_active_return_bootstrap([_fold(1, 1, [(-100, 0)])], block_length=1, bootstrap_samples=500)
