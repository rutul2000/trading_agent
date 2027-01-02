import pytest

from app.strategy_engines.stored_portfolio_validation import assess_stored_equity_portfolio


def _candles(count=30, base=100.0, step=0.2, volume=10000):
    rows = []
    for index in range(count):
        close = base + step * index
        rows.append({
            "time": 1_700_000_000 + index * 86400,
            "open": close - 0.1,
            "high": close + 0.5,
            "low": close - 0.5,
            "close": close,
            "volume": volume + index,
        })
    return rows


def _inputs():
    allocations = [
        {"symbol": "NSE:AAA", "side": "LONG", "target_notional": 50000},
        {"symbol": "NSE:BBB", "side": "SHORT", "target_notional": 25000},
    ]
    candles = {
        "NSE:AAA": _candles(step=0.2),
        "NSE:BBB": _candles(base=80, step=-0.05),
    }
    return allocations, candles


def test_assesses_exact_aligned_stored_equity_history_and_is_paper_only():
    allocations, candles = _inputs()
    result = assess_stored_equity_portfolio(allocations, candles, capital=100000)

    assert result["data_provenance"]["source"] == "local_candles_database"
    assert result["data_provenance"]["timeframe"] == "day"
    assert result["data_provenance"]["common_daily_observations"] == 30
    assert result["data_provenance"]["return_observations"] == 29
    assert result["metrics"]["return_observations"] == 29
    assert result["paper_trading"] is True
    assert result["live_execution_enabled"] is False
    assert result["execution_allowed"] is False
    adverse = result["data_provenance"]["stress_scenario_shocks_pct"]["per_instrument_adverse_historical_extremes"]
    assert adverse["NSE:AAA"] == 0.0
    assert adverse["NSE:BBB"] == 0.0


def test_rejects_missing_or_misaligned_daily_sessions():
    allocations, candles = _inputs()
    candles["NSE:BBB"] = candles["NSE:BBB"][1:]
    with pytest.raises(ValueError, match="exactly match"):
        assess_stored_equity_portfolio(allocations, candles, capital=100000)

    allocations, candles = _inputs()
    candles["NSE:BBB"][5]["time"] += 1
    with pytest.raises(ValueError, match="exactly match"):
        assess_stored_equity_portfolio(allocations, candles, capital=100000)


def test_rejects_duplicate_timestamps_and_invalid_prices():
    allocations, candles = _inputs()
    candles["NSE:AAA"][4]["time"] = candles["NSE:AAA"][3]["time"]
    with pytest.raises(ValueError, match="duplicate"):
        assess_stored_equity_portfolio(allocations, candles, capital=100000)

    allocations, candles = _inputs()
    candles["NSE:AAA"][4]["close"] = 0
    with pytest.raises(ValueError, match="invalid close"):
        assess_stored_equity_portfolio(allocations, candles, capital=100000)


def test_rejects_derivatives_until_verified_margin_inputs_are_integrated():
    allocations, candles = _inputs()
    allocations[0]["instrument_type"] = "FUTURE"
    with pytest.raises(ValueError, match="EQUITY allocations only"):
        assess_stored_equity_portfolio(allocations, candles, capital=100000)


def test_requires_exact_symbol_coverage_and_positive_turnover():
    allocations, candles = _inputs()
    with pytest.raises(ValueError, match="exactly match"):
        assess_stored_equity_portfolio(allocations, {"NSE:AAA": candles["NSE:AAA"]}, capital=100000)

    allocations, candles = _inputs()
    for row in candles["NSE:AAA"]:
        row["volume"] = 0
    with pytest.raises(ValueError, match="positive average daily traded value"):
        assess_stored_equity_portfolio(allocations, candles, capital=100000)



def test_rejects_invalid_capital_before_return_calculation():
    allocations, candles = _inputs()
    with pytest.raises(ValueError, match="capital must be positive and finite"):
        assess_stored_equity_portfolio(allocations, candles, capital=0)
