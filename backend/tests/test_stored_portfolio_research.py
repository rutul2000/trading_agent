import pytest

from app.strategy_engines.stored_portfolio_research import (
    construct_and_assess_stored_equity_portfolio,
)


def _candles(symbol_scale=1.0, count=40, returns=None):
    if returns is None:
        returns = [0.004, -0.002, 0.003, 0.001, -0.003, 0.002, 0.005, -0.001] * 5
    close = 100.0 * symbol_scale
    rows = []
    for index in range(count):
        if index:
            close *= 1.0 + returns[(index - 1) % len(returns)]
        rows.append({
            "time": 1_700_000_000 + index * 86400,
            "open": close * 0.999,
            "high": close * 1.005,
            "low": close * 0.995,
            "close": close,
            "volume": 10000 + index * 10,
        })
    return rows


def _candidates():
    return [
        {"symbol": "AAA", "side": "LONG", "sector": "ENERGY",
         "expected_return_pct": 1.2, "volatility_pct": 2.0, "confidence": 0.8},
        {"symbol": "BBB", "side": "LONG", "sector": "IT",
         "expected_return_pct": 0.8, "volatility_pct": 1.5, "confidence": 0.7},
    ]


def test_constructs_with_stored_correlation_and_assesses_selected_portfolio():
    candidates = _candidates()
    candles = {
        "NSE:AAA": _candles(),
        "NSE:BBB": _candles(symbol_scale=2.0),
    }
    result = construct_and_assess_stored_equity_portfolio(
        candidates, candles, capital=500000, max_correlation=0.85,
    )

    assert len(result["construction"]["allocations"]) == 1
    assert result["construction"]["rejected_candidates"][0]["reason"].startswith(
        "correlation_limit_with_"
    )
    assert result["correlation_provenance"]["method"] == (
        "pearson_correlation_of_simple_daily_close_returns"
    )
    assert result["risk_assessment"]["data_provenance"]["common_daily_observations"] == 40
    assert result["risk_assessment"]["metrics"]["return_observations"] == 39
    assert result["paper_trading"] is True
    assert result["live_execution_enabled"] is False
    assert result["execution_allowed"] is False


def test_rejects_misaligned_candidate_history_before_allocation():
    candles = {"NSE:AAA": _candles(), "NSE:BBB": _candles(symbol_scale=2.0)}
    candles["NSE:BBB"][4]["time"] += 1
    with pytest.raises(ValueError, match="exactly match"):
        construct_and_assess_stored_equity_portfolio(
            _candidates(), candles, capital=100000,
        )


def test_rejects_zero_variance_pair_instead_of_assuming_diversification():
    flat = _candles(returns=[0.0] * 8)
    moving = _candles()
    with pytest.raises(ValueError, match="zero variance"):
        construct_and_assess_stored_equity_portfolio(
            _candidates(),
            {"NSE:AAA": flat, "NSE:BBB": moving},
            capital=100000,
        )


def test_skips_risk_assessment_when_no_candidate_has_positive_edge():
    candidates = _candidates()
    for item in candidates:
        item["expected_return_pct"] = 0.0
    result = construct_and_assess_stored_equity_portfolio(
        candidates,
        {"NSE:AAA": _candles(), "NSE:BBB": _candles(symbol_scale=2.0)},
        capital=100000,
    )
    assert result["status"] == "no_allocations"
    assert result["portfolio_research_passed"] is False
    assert result["risk_assessment"] is None
    assert result["construction"]["allocations"] == []


def test_rejects_non_nse_symbols_and_incomplete_candle_coverage():
    with pytest.raises(ValueError, match="NSE equity"):
        construct_and_assess_stored_equity_portfolio(
            [{**_candidates()[0], "symbol": "BSE:AAA"}],
            {"BSE:AAA": _candles()},
            capital=100000,
        )
    with pytest.raises(ValueError, match="exactly match"):
        construct_and_assess_stored_equity_portfolio(
            _candidates(),
            {"NSE:AAA": _candles()},
            capital=100000,
        )
