from app import db
from app.routes import quantitative


def _candles(count=100):
    return [
        {
            "time": 1_700_000_000 + index * 300,
            "open": 100.0 + index * 0.1,
            "high": 101.0 + index * 0.1,
            "low": 99.0 + index * 0.1,
            "close": 100.5 + index * 0.1,
            "volume": 1000 + index,
        }
        for index in range(count)
    ]


def test_registered_backtest_records_trial_and_distinct_run_attempts(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "registered-backtest.sqlite3"))
    monkeypatch.setattr(
        quantitative,
        "backtest_close_to_close",
        lambda frame, fee_bps, slippage_bps: {
            "trade_count": 3, "net_return_pct": 1.25, "observations": len(frame)
        },
    )
    request = quantitative.RegisteredBacktestRequest(
        symbol="RELIANCE",
        timeframe="5minute",
        candles=_candles(),
        fee_bps=10,
        slippage_bps=5,
    )

    first = quantitative.registered_backtest(request)
    second = quantitative.registered_backtest(
        request.model_copy(update={"experiment_id": first["experiment_id"]})
    )

    assert first["experiment_id"] == second["experiment_id"]
    assert first["trial_id"] == second["trial_id"]
    assert first["run"]["run_id"] != second["run"]["run_id"]
    assert first["run"]["status"] == "completed"
    assert [event["status"] for event in first["run"]["events"]] == [
        "registered", "running", "completed"
    ]
    assert second["result"]["net_return_pct"] == 1.25
    assert first["paper_trading"] is True
    assert first["live_execution_enabled"] is False


def test_registered_backtest_records_failed_attempt_without_completing_trial(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "failed-registered-backtest.sqlite3"))

    def fail_backtest(*args, **kwargs):
        raise ValueError("invalid OHLCV observations")

    monkeypatch.setattr(quantitative, "backtest_close_to_close", fail_backtest)
    request = quantitative.RegisteredBacktestRequest(
        symbol="RELIANCE", timeframe="5minute", candles=_candles()
    )

    from fastapi import HTTPException
    import pytest

    with pytest.raises(HTTPException) as error:
        quantitative.registered_backtest(request)
    assert error.value.status_code == 422

    from app.strategy_engines import experiment_registry
    from app.strategy_engines import research_runs

    # The failed attempt is durable and distinguishable from a completed trial.
    with db.get_connection() as con:
        row = con.execute("SELECT run_id FROM research_trial_runs").fetchone()
    run = research_runs.get_trial_run(row["run_id"])
    trial = experiment_registry.get_trial(run["trial_id"])
    assert run["status"] == "failed"
    assert [event["status"] for event in run["events"]] == ["registered", "running", "failed"]
    assert trial["status"] == "registered"
