import pytest

from app import db
from app.strategy_engines import research_runner
from app.strategy_engines import experiment_registry
from app.strategy_engines import research_runs


def _candles(count=110):
    rows = []
    price = 100.0
    for index in range(count):
        close = price + 0.2
        rows.append({
            "time": 1_700_000_000 + index * 300,
            "open": price,
            "high": close + 0.5,
            "low": price - 0.5,
            "close": close,
            "volume": 1000 + index,
        })
        price = close
    return rows


def _analysis(*args, **kwargs):
    return {
        "ensemble": {"action": "BUY"},
        "strategies": [
            {"name": "trend_momentum", "action": "SELL"},
            {"name": "mean_reversion", "action": "HOLD"},
            {"name": "breakout_structure", "action": "BUY"},
            {"name": "volatility_expansion", "action": "HOLD"},
            {"name": "volume_flow", "action": "BUY"},
        ],
    }


def test_runner_records_variants_and_returns_synchronized_matrix(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "runner.sqlite3"))
    monkeypatch.setattr(research_runner, "evaluate_strategies", _analysis)

    result = research_runner.run_multi_strategy_research(
        candles=_candles(),
        symbol="RELIANCE",
        timeframe="5minute",
        variants=[
            {"strategy": "ensemble", "fee_bps": 10, "slippage_bps": 5},
            {"strategy": "trend_momentum", "fee_bps": 10, "slippage_bps": 5},
        ],
        code_revision="test-revision",
    )

    assert result["variant_count"] == 2
    assert result["common_return_observations"] == 50
    assert result["synchronized_return_matrix"]["complete"] is True
    assert set(result["synchronized_return_matrix"]["trial_returns_pct"]) == {
        item["trial_id"] for item in result["variants"]
    }
    assert all(len(series) == 50 for series in result["synchronized_return_matrix"]["trial_returns_pct"].values())
    assert result["paper_trading"] is True
    assert result["live_execution_enabled"] is False

    for item in result["variants"]:
        trial = experiment_registry.get_trial(item["trial_id"])
        run = research_runs.get_trial_run(item["run_id"])
        assert trial["status"] == "completed"
        assert run["status"] == "completed"
        assert [event["status"] for event in run["events"]] == [
            "registered", "running", "completed"
        ]


def test_runner_persists_failed_variant_attempt(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "runner-failure.sqlite3"))

    def fail(*args, **kwargs):
        raise ValueError("synthetic test failure")

    monkeypatch.setattr(research_runner, "evaluate_strategies", fail)
    with pytest.raises(ValueError, match="synthetic test failure"):
        research_runner.run_multi_strategy_research(
            candles=_candles(), symbol="RELIANCE", timeframe="5minute",
            variants=[{"strategy": "ensemble"}],
        )

    with db.get_connection() as con:
        row = con.execute("SELECT run_id FROM research_trial_runs").fetchone()
    run = research_runs.get_trial_run(row["run_id"])
    assert run["status"] == "failed"
    assert [event["status"] for event in run["events"]] == [
        "registered", "running", "failed"
    ]


def test_runner_rejects_duplicate_variants_before_creating_experiment(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "runner-duplicate.sqlite3"))
    with pytest.raises(ValueError, match="duplicate strategy variants"):
        research_runner.run_multi_strategy_research(
            candles=_candles(), symbol="RELIANCE", timeframe="5minute",
            variants=[{"strategy": "ensemble"}, {"strategy": "ensemble"}],
        )
    experiment_registry.ensure_registry_schema()
    with db.get_connection() as con:
        count = con.execute("SELECT COUNT(*) AS n FROM research_experiments").fetchone()["n"]
    assert count == 0
