import copy

import pytest

from app.strategy_engines.walk_forward_strategy_portfolio import (
    evaluate_walk_forward_strategy_portfolio,
)


def _runner(count=80):
    timestamps = [1_700_000_000 + index * 86400 for index in range(count)]
    strong = [0.15 + (0.03 if index % 2 else -0.02) for index in range(count)]
    weak = [0.01 if index % 2 else -0.01 for index in range(count)]
    inverse = [-value for value in strong]
    return {
        "experiment_id": "exp-wf-test",
        "synchronized_return_matrix": {
            "complete": True,
            "timestamps": timestamps,
            "trial_returns_pct": {
                "NSE:AAA|trend": [
                    {"timestamp": t, "return_pct": value} for t, value in zip(timestamps, strong)
                ],
                "NSE:BBB|trend": [
                    {"timestamp": t, "return_pct": value} for t, value in zip(timestamps, weak)
                ],
                "NSE:CCC|trend": [
                    {"timestamp": t, "return_pct": value} for t, value in zip(timestamps, inverse)
                ],
            },
        },
    }


def test_walk_forward_portfolio_uses_prior_training_and_separate_holdout():
    result = evaluate_walk_forward_strategy_portfolio(
        _runner(), holdout_fraction=0.2, fold_count=4,
    )
    assert len(result["walk_forward_folds"]) == 4
    assert all(item["weights_fitted_before_test"] for item in result["walk_forward_folds"])
    assert result["final_holdout"]["weights_fitted_only_on_development"] is True
    assert result["integrity"]["holdout_excluded_from_all_weight_fitting"] is True
    assert result["final_holdout"]["fit"]["allocations"][0]["trial_id"] == "NSE:AAA|trend"
    assert result["paper_trading"] is True
    assert result["live_execution_enabled"] is False
    assert result["execution_allowed"] is False


def test_holdout_mutation_cannot_change_fitted_holdout_weights():
    original = _runner()
    changed = copy.deepcopy(original)
    for rows in changed["synchronized_return_matrix"]["trial_returns_pct"].values():
        for row in rows[-16:]:
            row["return_pct"] = -50.0
    first = evaluate_walk_forward_strategy_portfolio(original)
    second = evaluate_walk_forward_strategy_portfolio(changed)
    assert first["final_holdout"]["fit"] == second["final_holdout"]["fit"]


def test_walk_forward_folds_use_only_their_expanding_prefix():
    original = _runner()
    changed = copy.deepcopy(original)
    # Alter observations strictly after the first fold's training + test window.
    for rows in changed["synchronized_return_matrix"]["trial_returns_pct"].values():
        for row in rows[45:]:
            row["return_pct"] = -10.0
    first = evaluate_walk_forward_strategy_portfolio(original)
    second = evaluate_walk_forward_strategy_portfolio(changed)
    assert first["walk_forward_folds"][0]["fit"] == second["walk_forward_folds"][0]["fit"]


def test_rejects_incomplete_or_misaligned_matrix_and_insufficient_history():
    runner = _runner()
    runner["synchronized_return_matrix"]["complete"] = False
    with pytest.raises(ValueError, match="complete"):
        evaluate_walk_forward_strategy_portfolio(runner)
    runner = _runner()
    runner["synchronized_return_matrix"]["trial_returns_pct"]["NSE:AAA|trend"][0]["timestamp"] += 1
    with pytest.raises(ValueError, match="exactly match"):
        evaluate_walk_forward_strategy_portfolio(runner)
    with pytest.raises(ValueError, match="30 unique"):
        evaluate_walk_forward_strategy_portfolio(_runner(25))


def test_empty_positive_edge_universe_stays_in_cash():
    runner = _runner()
    for rows in runner["synchronized_return_matrix"]["trial_returns_pct"].values():
        for row in rows:
            row["return_pct"] = -0.1
    result = evaluate_walk_forward_strategy_portfolio(runner)
    assert all(not fold["fit"]["allocations"] for fold in result["walk_forward_folds"])
    assert result["final_holdout"]["fit"]["allocations"] == []
    assert result["final_holdout"]["metrics"]["total_return_pct"] == 0.0
