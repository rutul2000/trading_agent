from datetime import datetime, timedelta, timezone

import pytest

from app.strategy_engines.backtest_overfitting import evaluate_probability_of_backtest_overfitting


def _observations(rows):
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return [
        {
            "timestamp": (start + timedelta(days=index)).isoformat(),
            "returns": row,
        }
        for index, row in enumerate(rows)
    ]


def test_cscv_is_deterministic_and_deduplicates_complementary_partitions():
    rows = []
    for index in range(32):
        # Two candidates have different, fully aligned return histories.
        rows.append({
            "alpha": 0.4 if index % 3 else -0.2,
            "beta": 0.2 if index % 2 else 0.1,
            "gamma": -0.1 if index % 4 else 0.8,
        })
    observations = _observations(rows)
    result = evaluate_probability_of_backtest_overfitting(observations, slices=8)
    repeated = evaluate_probability_of_backtest_overfitting(observations, slices=8)
    assert result == repeated
    assert result["partition_count"] == 35
    assert result["strategy_count"] == 3
    assert 0 <= result["probability_of_backtest_overfitting"] <= 1
    assert result["integrity"]["complementary_partitions_deduplicated"] is True
    assert result["integrity"]["source_observations_modified"] is False


def test_cscv_reports_zero_overfitting_for_identical_trials_and_midrank_ties():
    observations = _observations([
        {"alpha": 0.1, "beta": 0.1} for _ in range(8)
    ])
    result = evaluate_probability_of_backtest_overfitting(
        observations, slices=4, selection_metric="mean_return"
    )
    assert result["partition_count"] == 3
    assert result["probability_of_backtest_overfitting"] == 0
    assert all(row["oos_percentile_rank"] == 0.5 for row in result["partitions"])


def test_cscv_rejects_invalid_slice_count_universe_and_alignment():
    observations = _observations([
        {"alpha": 0.1, "beta": 0.2} for _ in range(8)
    ])
    with pytest.raises(ValueError, match="even integer"):
        evaluate_probability_of_backtest_overfitting(observations, slices=5)
    with pytest.raises(ValueError, match="selection_metric"):
        evaluate_probability_of_backtest_overfitting(
            observations, slices=4, selection_metric="profit_factor"
        )
    misaligned = [dict(row) for row in observations]
    misaligned[0] = {**misaligned[0], "returns": {"alpha": 0.1, "gamma": 0.2}}
    with pytest.raises(ValueError, match="same strategy universe"):
        evaluate_probability_of_backtest_overfitting(misaligned, slices=4)


def test_cscv_rejects_bad_timestamps_returns_and_partition_limits():
    observations = _observations([
        {"alpha": 0.1, "beta": 0.2} for _ in range(8)
    ])
    naive = [dict(row) for row in observations]
    naive[0] = {**naive[0], "timestamp": "2026-01-01T00:00:00"}
    with pytest.raises(ValueError, match="timezone"):
        evaluate_probability_of_backtest_overfitting(naive, slices=4)
    invalid_return = [dict(row) for row in observations]
    invalid_return[0] = {
        **invalid_return[0],
        "returns": {"alpha": float("nan"), "beta": 0.2},
    }
    with pytest.raises(ValueError, match="finite"):
        evaluate_probability_of_backtest_overfitting(invalid_return, slices=4)
    with pytest.raises(ValueError, match="max_partitions"):
        evaluate_probability_of_backtest_overfitting(
            _observations([{"alpha": 0.1, "beta": 0.2} for _ in range(32)]),
            slices=8,
            max_partitions=10,
        )
