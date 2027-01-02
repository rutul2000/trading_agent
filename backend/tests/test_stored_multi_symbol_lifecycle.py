import pytest

from app.strategy_engines import research_lifecycle
from app.strategy_engines import stored_multi_symbol_research as stored


def _runner_result():
    return {
        "experiment_id": "experiment-1",
        "symbols": ["NSE:AAA", "NSE:BBB"],
        "registered_trial_count": 4,
        "synchronized_return_matrix": {"complete": True, "timestamps": ["t1", "t2"]},
        "paper_trading": True,
        "live_execution_enabled": False,
        "execution_allowed": False,
    }


def test_stored_multisymbol_lifecycle_runs_complete_matrix_once(monkeypatch):
    runner_calls = []
    lifecycle_calls = []
    runner = _runner_result()
    lifecycle = {"trial_count": 4, "pbo": None, "dsr": {"status": "deferred"}}

    def fake_runner(candles_by_symbol, **kwargs):
        runner_calls.append((candles_by_symbol, kwargs))
        return runner

    def fake_lifecycle(result, **kwargs):
        lifecycle_calls.append((result, kwargs))
        return lifecycle

    monkeypatch.setattr(stored, "run_stored_multi_symbol_research", fake_runner)
    monkeypatch.setattr(research_lifecycle, "run_research_lifecycle", fake_lifecycle)

    candles = {"NSE:AAA": [{"time": 1}], "NSE:BBB": [{"time": 1}]}
    result = stored.run_stored_multi_symbol_research_lifecycle(
        candles,
        timeframe="day",
        variants=[{"strategy": "ensemble"}],
        holdout_fraction=0.25,
        fold_count=3,
        benchmark_returns=[{"timestamp": "t1", "return_pct": 0.1}],
        bootstrap_samples=500,
    )

    assert len(runner_calls) == 1
    assert runner_calls[0][0] is candles
    assert len(lifecycle_calls) == 1
    assert lifecycle_calls[0][0] is runner
    assert lifecycle_calls[0][1]["holdout_fraction"] == 0.25
    assert lifecycle_calls[0][1]["fold_count"] == 3
    assert lifecycle_calls[0][1]["bootstrap_samples"] == 500
    assert result["runner"] is runner
    assert result["lifecycle"] is lifecycle
    assert result["automatic_strategy_selection"] is False
    assert result["paper_trading"] is True
    assert result["live_execution_enabled"] is False
    assert result["execution_allowed"] is False


def test_lifecycle_is_not_run_when_stored_runner_fails(monkeypatch):
    lifecycle_calls = []

    def fail_runner(*args, **kwargs):
        raise ValueError("invalid synchronized candles")

    monkeypatch.setattr(stored, "run_stored_multi_symbol_research", fail_runner)
    monkeypatch.setattr(
        research_lifecycle,
        "run_research_lifecycle",
        lambda *args, **kwargs: lifecycle_calls.append(True),
    )

    with pytest.raises(ValueError, match="invalid synchronized candles"):
        stored.run_stored_multi_symbol_research_lifecycle(
            {"NSE:AAA": [], "NSE:BBB": []},
            timeframe="day",
            variants=[{"strategy": "ensemble"}],
        )
    assert lifecycle_calls == []
