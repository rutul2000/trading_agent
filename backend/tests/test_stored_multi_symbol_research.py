import pytest

from app.strategy_engines import stored_multi_symbol_research as stored


def _candles(count=110, offset=0):
    rows = []
    for index in range(count):
        close = 100 + index * 0.1 + offset
        rows.append({
            "time": 1_700_000_000 + index * 86400,
            "open": close - 0.1,
            "high": close + 0.5,
            "low": close - 0.5,
            "close": close,
            "volume": 10000 + index,
        })
    return rows


def _fake_runner(candles, symbol, timeframe, variants, experiment_id=None, **kwargs):
    trial_id = f"trial-{symbol.split(':')[1]}"
    timestamps = [str(row["time"]) for row in candles[60:]]
    series = [
        {"timestamp": timestamp, "return_pct": 0.1}
        for timestamp in timestamps
    ]
    return {
        "experiment_id": experiment_id or "experiment-1",
        "variant_count": len(variants),
        "common_return_observations": len(timestamps),
        "synchronized_return_matrix": {
            "timestamps": timestamps,
            "trial_returns_pct": {trial_id: series},
            "complete": True,
        },
        "variants": [{"trial_id": trial_id, "strategy": variants[0]["strategy"]}],
    }


def test_runs_each_symbol_as_separate_trial_on_common_grid(monkeypatch):
    monkeypatch.setattr(stored, "run_multi_strategy_research", _fake_runner)
    result = stored.run_stored_multi_symbol_research(
        {"NSE:AAA": _candles(), "NSE:BBB": _candles(offset=10)},
        timeframe="day",
        variants=[{"strategy": "ensemble"}],
    )

    assert result["experiment_id"] == "experiment-1"
    assert result["symbols"] == ["NSE:AAA", "NSE:BBB"]
    assert result["registered_trial_count"] == 2
    assert set(result["synchronized_return_matrix"]["trial_returns_pct"]) == {
        "trial-AAA", "trial-BBB"
    }
    assert result["synchronized_return_matrix"]["complete"] is True
    assert result["paper_trading"] is True
    assert result["live_execution_enabled"] is False
    assert result["execution_allowed"] is False


def test_rejects_missing_or_misaligned_symbol_sessions_before_running(monkeypatch):
    called = []
    monkeypatch.setattr(stored, "run_multi_strategy_research", lambda **kwargs: called.append(kwargs))
    candles = _candles()
    other = _candles()
    other[10]["time"] += 1

    with pytest.raises(ValueError, match="exactly match"):
        stored.run_stored_multi_symbol_research(
            {"NSE:AAA": candles, "NSE:BBB": other},
            timeframe="day",
            variants=[{"strategy": "ensemble"}],
        )
    assert called == []


def test_rejects_unsupported_timeframe_symbol_count_and_bad_ohlcv(monkeypatch):
    monkeypatch.setattr(stored, "run_multi_strategy_research", _fake_runner)
    with pytest.raises(ValueError, match="daily candles only"):
        stored.run_stored_multi_symbol_research(
            {"NSE:AAA": _candles(), "NSE:BBB": _candles()},
            timeframe="5minute",
            variants=[{"strategy": "ensemble"}],
        )
    with pytest.raises(ValueError, match="between 2 and 10"):
        stored.run_stored_multi_symbol_research(
            {"NSE:AAA": _candles()},
            timeframe="day",
            variants=[{"strategy": "ensemble"}],
        )
    bad = _candles()
    bad[5]["high"] = bad[5]["close"] - 1
    with pytest.raises(ValueError, match="inconsistent OHLC"):
        stored.run_stored_multi_symbol_research(
            {"NSE:AAA": bad, "NSE:BBB": _candles()},
            timeframe="day",
            variants=[{"strategy": "ensemble"}],
        )


def test_rejects_duplicate_timestamps():
    candles = _candles()
    candles[2]["time"] = candles[1]["time"]
    with pytest.raises(ValueError, match="unique and chronological"):
        stored.run_stored_multi_symbol_research(
            {"NSE:AAA": candles, "NSE:BBB": _candles()},
            timeframe="day",
            variants=[{"strategy": "ensemble"}],
        )


def test_rejects_fractional_timestamps():
    candles = _candles()
    candles[2]["time"] += 0.5
    with pytest.raises(ValueError, match="invalid OHLCV"):
        stored.run_stored_multi_symbol_research(
            {"NSE:AAA": candles, "NSE:BBB": _candles()},
            timeframe="day",
            variants=[{"strategy": "ensemble"}],
        )
