from datetime import datetime, timedelta, timezone

import pytest

from app.strategy_engines.deflated_sharpe import evaluate_deflated_sharpe_ratio


def _inputs(count=80):
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    returns = [
        {
            "timestamp": (start + timedelta(days=i)).isoformat(),
            "return_pct": 0.25 + ((i * 17) % 13 - 6) * 0.11,
        }
        for i in range(count)
    ]
    trials = [
        {"trial_id": "trend_v1", "status": "selected"},
        {"trial_id": "trend_v2", "status": "discarded"},
        {"trial_id": "meanrev_v1", "status": "rejected"},
        {"trial_id": "breakout_v3", "status": "discarded"},
    ]
    return returns, trials


def test_dsr_is_deterministic_and_reports_trial_universe_and_moments():
    observations, trials = _inputs()
    result = evaluate_deflated_sharpe_ratio(observations, trials)
    assert result == evaluate_deflated_sharpe_ratio(observations, trials)
    assert result["method"] == "deflated_sharpe_ratio"
    assert result["selected_trial_id"] == "trend_v1"
    assert result["selection_bias"]["trial_count"] == 4
    assert result["selection_bias"]["effective_independent_trial_count"] == 4
    assert result["selection_bias"]["trial_status_counts"] == {
        "selected": 1, "discarded": 2, "rejected": 1
    }
    assert 0 <= result["deflated_sharpe"]["probability_true_sharpe_exceeds_selection_benchmark"] <= 1
    assert result["integrity"]["source_observations_modified"] is False


def test_dsr_effective_trial_count_and_risk_free_rate_are_explicit():
    observations, trials = _inputs()
    result = evaluate_deflated_sharpe_ratio(
        observations, trials, effective_trial_count=2, risk_free_rate_pct=0.02
    )
    assert result["selection_bias"]["effective_independent_trial_count"] == 2
    assert result["risk_free_rate_pct_per_observation"] == 0.02
    assert result["selection_bias"]["expected_max_sharpe_under_null"] > 0


@pytest.mark.parametrize("bad_trials, message", [
    ([{"trial_id": "only", "status": "selected"}], "between 2 and 10000"),
    ([{"trial_id": "a", "status": "selected"}, {"trial_id": "a", "status": "discarded"}], "unique"),
    ([{"trial_id": "a", "status": "discarded"}, {"trial_id": "b", "status": "rejected"}], "exactly one selected"),
    ([{"trial_id": "a", "status": "selected"}, {"trial_id": "b", "status": "selected"}], "exactly one selected"),
    ([{"trial_id": "a", "status": "selected"}, {"trial_id": "b", "status": "unknown"}], "status"),
])
def test_dsr_rejects_invalid_trial_registry(bad_trials, message):
    observations, _ = _inputs()
    with pytest.raises(ValueError, match=message):
        evaluate_deflated_sharpe_ratio(observations, bad_trials)


def test_dsr_rejects_bad_effective_trial_count_and_sample_inputs():
    observations, trials = _inputs()
    with pytest.raises(ValueError, match="effective_trial_count"):
        evaluate_deflated_sharpe_ratio(observations, trials, effective_trial_count=5)
    naive = [dict(row) for row in observations]
    naive[0]["timestamp"] = "2026-01-01T00:00:00"
    with pytest.raises(ValueError, match="timezone"):
        evaluate_deflated_sharpe_ratio(naive, trials)
    invalid = [dict(row) for row in observations]
    invalid[0]["return_pct"] = float("nan")
    with pytest.raises(ValueError, match="finite"):
        evaluate_deflated_sharpe_ratio(invalid, trials)
    with pytest.raises(ValueError, match="at least three"):
        evaluate_deflated_sharpe_ratio(observations[:2], trials)


def test_dsr_rejects_constant_returns_and_unsorted_timestamps():
    observations, trials = _inputs()
    constant = [dict(row, return_pct=0.1) for row in observations]
    with pytest.raises(ValueError, match="non-zero sample volatility"):
        evaluate_deflated_sharpe_ratio(constant, trials)
    reversed_rows = list(reversed(observations))
    with pytest.raises(ValueError, match="strictly chronological"):
        evaluate_deflated_sharpe_ratio(reversed_rows, trials)
