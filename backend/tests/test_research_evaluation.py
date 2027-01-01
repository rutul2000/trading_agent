from datetime import datetime, timedelta, timezone

import pytest

from app.strategy_engines.research_evaluation import (
    evaluate_out_of_sample_folds,
    portfolio_risk_metrics,
)


def periods(start_day, returns):
    start = datetime(2026, 1, start_day, tzinfo=timezone.utc)
    return [
        {
            "timestamp": (start + timedelta(days=index)).isoformat(),
            "return_pct": value,
        }
        for index, value in enumerate(returns)
    ]


def test_fold_evaluation_reports_each_fold_and_pools_only_non_overlapping_oos():
    result = evaluate_out_of_sample_folds([
        {"fold": 1, "periods": periods(1, [1.0, -0.5]), "trade_returns_pct": [2.0, -1.0]},
        {"fold": 2, "periods": periods(3, [0.5, 1.5]), "trade_returns_pct": [1.0]},
    ], holdout={"periods": periods(5, [-1.0, 2.0]), "trade_returns_pct": [2.0]})

    assert result["fold_count"] == 2
    assert result["folds"][0]["metrics"]["period_count"] == 2
    assert result["pooled_out_of_sample"]["metrics"]["period_count"] == 4
    assert result["pooled_out_of_sample"]["metrics"]["trade_count"] == 3
    assert result["untouched_holdout"]["metrics"]["period_count"] == 2
    assert result["integrity"]["holdout_excluded_from_fold_aggregate"] is True
    assert result["integrity"]["model_fitting_or_parameter_selection_performed"] is False


def test_fold_evaluation_rejects_overlapping_or_out_of_order_test_periods():
    with pytest.raises(ValueError, match="non-overlapping"):
        evaluate_out_of_sample_folds([
            {"periods": periods(1, [1, 2])},
            {"periods": periods(2, [3, 4])},
        ])


def test_fold_evaluation_rejects_holdout_inside_test_window():
    with pytest.raises(ValueError, match="holdout must begin"):
        evaluate_out_of_sample_folds(
            [{"periods": periods(1, [1, 2])}],
            holdout={"periods": periods(2, [0.5])},
        )


def test_fold_evaluation_rejects_naive_timestamps_and_total_loss_period():
    with pytest.raises(ValueError, match="timezone"):
        evaluate_out_of_sample_folds([
            {"periods": [{"timestamp": "2026-01-01T00:00:00", "return_pct": 1}]}
        ])
    with pytest.raises(ValueError, match="greater than -100"):
        evaluate_out_of_sample_folds([
            {"periods": periods(1, [-100])}
        ])


def _snapshot(day, equity, gross, net, turnover, positions):
    return {
        "timestamp": datetime(2026, 1, day, tzinfo=timezone.utc).isoformat(),
        "equity": equity,
        "gross_exposure": gross,
        "net_exposure": net,
        "turnover": turnover,
        "positions": positions,
    }


def test_portfolio_risk_reports_exposure_concentration_turnover_and_drawdown():
    result = portfolio_risk_metrics([
        _snapshot(1, 100000, 80000, 20000, 10000, [
            {"symbol": "RELIANCE", "market_value": 50000},
            {"symbol": "INFY", "market_value": 30000},
        ]),
        _snapshot(2, 105000, 90000, 30000, 15000, [
            {"symbol": "RELIANCE", "market_value": 60000},
            {"symbol": "INFY", "market_value": 30000},
        ]),
        _snapshot(3, 99000, 70000, -10000, 5000, [
            {"symbol": "RELIANCE", "market_value": 40000},
            {"symbol": "INFY", "market_value": 30000},
        ]),
    ])

    assert result["snapshot_count"] == 3
    assert result["performance"]["period_count"] == 2
    assert result["performance"]["max_drawdown_pct"] > 5
    assert result["exposure"]["maximum_gross_exposure_pct_equity"] == pytest.approx(85.7143)
    assert result["concentration"]["maximum_single_position_pct_equity"] == pytest.approx(57.1429)
    assert result["turnover"]["total_turnover"] == 30000
    assert result["integrity"]["source_snapshots_modified"] is False


def test_portfolio_risk_rejects_invalid_exposure_and_nonchronological_snapshots():
    with pytest.raises(ValueError, match="gross_exposure"):
        portfolio_risk_metrics([
            _snapshot(1, 1000, 50, 0, 0, [{"symbol": "A", "market_value": 100}]),
            _snapshot(2, 1000, 50, 0, 0, []),
        ])
    with pytest.raises(ValueError, match="strictly increasing"):
        portfolio_risk_metrics([
            _snapshot(2, 1000, 0, 0, 0, []),
            _snapshot(1, 1000, 0, 0, 0, []),
        ])


def test_portfolio_risk_rejects_single_snapshot_and_bad_periodicity():
    with pytest.raises(ValueError, match="at least two"):
        portfolio_risk_metrics([_snapshot(1, 1000, 0, 0, 0, [])])
    with pytest.raises(ValueError, match="periods_per_year"):
        portfolio_risk_metrics([
            _snapshot(1, 1000, 0, 0, 0, []),
            _snapshot(2, 1000, 0, 0, 0, []),
        ], periods_per_year=0)
