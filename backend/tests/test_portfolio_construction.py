import pytest

from app.strategy_engines.portfolio_construction import construct_research_portfolio


def _candidates():
    return [
        {"symbol": "RELIANCE", "side": "LONG", "sector": "ENERGY",
         "expected_return_pct": 1.2, "volatility_pct": 2.0, "confidence": 0.8},
        {"symbol": "INFY", "side": "LONG", "sector": "IT",
         "expected_return_pct": 0.8, "volatility_pct": 1.5, "confidence": 0.7},
        {"symbol": "HDFCBANK", "side": "SHORT", "sector": "BANKING",
         "expected_return_pct": 0.6, "volatility_pct": 1.8, "confidence": 0.65},
    ]


def test_portfolio_respects_gross_net_position_and_sector_caps():
    result = construct_research_portfolio(
        _candidates(), capital=1_000_000,
        max_gross_exposure_pct=60, max_net_exposure_pct=25,
        max_position_pct=20, max_sector_exposure_pct=20,
    )
    summary = result["summary"]
    assert summary["gross_exposure_pct"] <= 60
    assert abs(summary["net_exposure_pct"]) <= 25
    assert all(row["gross_exposure_pct"] <= 20 for row in result["allocations"])
    assert all(value <= 20 for value in summary["sector_exposure_pct"].values())
    assert result["paper_trading"] is True
    assert result["live_execution_enabled"] is False
    assert result["execution_allowed"] is False


def test_portfolio_rejects_highly_correlated_candidate():
    candidates = _candidates()[:2]
    result = construct_research_portfolio(
        candidates, capital=500_000,
        correlations={
            "RELIANCE": {"RELIANCE": 1.0, "INFY": 0.92},
            "INFY": {"RELIANCE": 0.92, "INFY": 1.0},
        },
        max_correlation=0.85,
    )
    assert len(result["allocations"]) == 1
    accepted_symbol = result["allocations"][0]["symbol"]
    rejected_symbol = next(
        candidate["symbol"] for candidate in candidates
        if candidate["symbol"] != accepted_symbol
    )
    assert result["rejected_candidates"] == [{
        "symbol": rejected_symbol,
        "reason": f"correlation_limit_with_{accepted_symbol}",
    }]


def test_portfolio_is_deterministic_and_ranks_by_edge_confidence_over_variance():
    first = construct_research_portfolio(_candidates(), capital=100_000)
    second = construct_research_portfolio(list(reversed(_candidates())), capital=100_000)
    assert first == second
    assert first["allocations"][0]["symbol"] == "INFY"


def test_portfolio_handles_long_short_netting_without_exceeding_net_cap():
    candidates = [
        {"symbol": "AAA", "side": "LONG", "sector": "ONE",
         "expected_return_pct": 1, "volatility_pct": 1, "confidence": 1},
        {"symbol": "BBB", "side": "SHORT", "sector": "TWO",
         "expected_return_pct": 1, "volatility_pct": 1, "confidence": 1},
    ]
    result = construct_research_portfolio(
        candidates, capital=100_000,
        max_gross_exposure_pct=100, max_net_exposure_pct=30,
        max_position_pct=30, max_sector_exposure_pct=50,
    )
    assert abs(result["summary"]["net_exposure_pct"]) <= 30
    assert result["summary"]["gross_exposure_pct"] == 60


def test_portfolio_rejects_duplicate_symbols_and_invalid_inputs():
    duplicate = _candidates() + [_candidates()[0]]
    with pytest.raises(ValueError, match="duplicate candidate"):
        construct_research_portfolio(duplicate, capital=100_000)
    with pytest.raises(ValueError, match="volatility_pct"):
        construct_research_portfolio([
            {"symbol": "AAA", "side": "LONG", "sector": "ONE",
             "expected_return_pct": 1, "volatility_pct": 0, "confidence": 1},
        ], capital=100_000)


def test_portfolio_requires_symmetric_correlations():
    with pytest.raises(ValueError, match="symmetric"):
        construct_research_portfolio(
            _candidates()[:2], capital=100_000,
            correlations={"RELIANCE": {"INFY": 0.9}, "INFY": {}},
        )


def test_portfolio_returns_empty_allocations_when_all_candidates_have_no_edge():
    candidates = [
        {"symbol": "AAA", "side": "LONG", "sector": "ONE",
         "expected_return_pct": 0, "volatility_pct": 1, "confidence": 0.9},
    ]
    result = construct_research_portfolio(candidates, capital=100_000)
    assert result["allocations"] == []
    assert result["rejected_candidates"][0]["reason"] == "zero_edge_or_confidence"


def test_portfolio_caps_notional_to_capital_budget():
    result = construct_research_portfolio(
        _candidates(), capital=200_000,
        max_gross_exposure_pct=50, max_position_pct=20,
    )
    assert result["summary"]["gross_notional"] <= 100_000
