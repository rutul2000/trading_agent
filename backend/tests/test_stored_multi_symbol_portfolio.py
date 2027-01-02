import pytest

from app.strategy_engines import stored_multi_symbol_portfolio as pipeline


def _runner():
    return {
        "experiment_id": "exp-pipeline",
        "synchronized_return_matrix": {
            "complete": True,
            "timestamps": list(range(30)),
            "trial_returns_pct": {"trial-a": [{"timestamp": i, "return_pct": 0.1} for i in range(30)]},
        },
    }


def test_pipeline_runs_runner_lifecycle_and_portfolio_once(monkeypatch):
    runner = _runner()
    lifecycle_result = {"trial_count": 1}
    portfolio_result = {"fold_count": 2}
    calls = {"runner": [], "lifecycle": [], "portfolio": []}

    monkeypatch.setattr(
        pipeline, "run_stored_multi_symbol_research",
        lambda candles, **kwargs: calls["runner"].append((candles, kwargs)) or runner,
    )
    monkeypatch.setattr(
        pipeline, "run_research_lifecycle",
        lambda result, **kwargs: calls["lifecycle"].append((result, kwargs)) or lifecycle_result,
    )
    monkeypatch.setattr(
        pipeline, "evaluate_walk_forward_strategy_portfolio",
        lambda result, **kwargs: calls["portfolio"].append((result, kwargs)) or portfolio_result,
    )

    candles = {"NSE:AAA": [], "NSE:BBB": []}
    result = pipeline.run_stored_multi_symbol_portfolio_lifecycle(
        candles,
        timeframe="day",
        variants=[{"strategy": "ensemble"}],
        holdout_fraction=0.25,
        fold_count=3,
        min_train_observations=25,
        max_positions=4,
        max_underlying_symbol_exposure_pct=35.0,
        rebalance_cost_bps=12.0,
    )

    assert len(calls["runner"]) == len(calls["lifecycle"]) == len(calls["portfolio"]) == 1
    assert calls["lifecycle"][0][0] is runner
    assert calls["portfolio"][0][0] is runner
    assert calls["portfolio"][0][1]["min_train_observations"] == 25
    assert calls["portfolio"][0][1]["max_positions"] == 4
    assert calls["portfolio"][0][1]["max_underlying_symbol_exposure_pct"] == 35.0
    assert calls["portfolio"][0][1]["rebalance_cost_bps"] == 12.0
    assert result["runner"] is runner
    assert result["lifecycle"] is lifecycle_result
    assert result["portfolio"] is portfolio_result
    assert result["automatic_strategy_selection"] is False
    assert result["paper_trading"] is True
    assert result["live_execution_enabled"] is False
    assert result["execution_allowed"] is False


def test_lifecycle_and_portfolio_are_skipped_when_runner_fails(monkeypatch):
    calls = []
    monkeypatch.setattr(
        pipeline, "run_stored_multi_symbol_research",
        lambda *args, **kwargs: (_ for _ in ()).throw(ValueError("bad stored candles")),
    )
    monkeypatch.setattr(pipeline, "run_research_lifecycle", lambda *args, **kwargs: calls.append("lifecycle"))
    monkeypatch.setattr(pipeline, "evaluate_walk_forward_strategy_portfolio", lambda *args, **kwargs: calls.append("portfolio"))
    with pytest.raises(ValueError, match="bad stored candles"):
        pipeline.run_stored_multi_symbol_portfolio_lifecycle(
            {"NSE:AAA": [], "NSE:BBB": []},
            timeframe="day",
            variants=[{"strategy": "ensemble"}],
        )
    assert calls == []
