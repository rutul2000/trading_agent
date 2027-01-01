from app.routes.strategy_engines import UnifiedEquityRequest, unified_equity
from app.strategy_engines.unified_equity import analyze_unified_equity


def bullish_inputs():
    return {
        "features": {
            "price": 110, "atr": 2, "ema_fast": 108, "ema_slow": 104,
            "rsi": 61, "macd_histogram": 1.2, "relative_volume": 1.8,
            "previous_close": 109, "adx": 24,
            "data_quality": {"feature_coverage": 0.9, "freshness_ok": True},
        },
        "microstructure": {"signal": {
            "score": 55, "data_quality": 0.75,
            "evidence": ["ORB breakout"], "risks": [],
        }},
        "timeframe_alignment": {
            "state": "confirmed_bullish", "available_timeframe_count": 3,
        },
        "market_context": {
            "regime": "bullish", "regime_score": 40,
            "component_coverage_pct": 80,
            "sector_relative_strength_pct": 2.0,
        },
    }


def test_unified_equity_combines_independent_evidence_and_atr_risk():
    result = analyze_unified_equity(**bullish_inputs())
    assert result["action"] == "BUY"
    assert result["entry_reference"] == 110
    assert result["stop_loss_reference"] == 107
    assert result["target_references"] == [116, 119]
    assert result["data_coverage"] > 0.5
    assert result["components"]["microstructure"]["score"] == 55
    assert result["paper_trading"] is True
    assert result["live_execution_enabled"] is False
    assert result["orders_placed"] is False


def test_stale_feature_snapshot_forces_hold():
    payload = bullish_inputs()
    payload["features"]["data_quality"]["freshness_ok"] = False
    result = analyze_unified_equity(**payload)
    assert result["action"] == "HOLD"
    assert result["entry_reference"] is None
    assert any("stale" in risk.lower() for risk in result["risks"])


def test_conflicting_timeframes_force_hold_and_are_explained():
    payload = bullish_inputs()
    payload["timeframe_alignment"] = {
        "state": "conflicting", "available_timeframe_count": 3,
    }
    result = analyze_unified_equity(**payload)
    assert result["action"] == "HOLD"
    assert result["context"]["timeframe_state"] == "conflicting"
    assert any("timeframes conflict" in risk.lower() for risk in result["risks"])


def test_missing_components_reduce_coverage_instead_of_becoming_neutral_votes():
    payload = bullish_inputs()
    payload["microstructure"] = None
    payload["timeframe_alignment"] = None
    payload["market_context"] = None
    result = analyze_unified_equity(**payload)
    assert result["components"]["microstructure"]["coverage"] == 0
    assert result["components"]["multi_timeframe"]["coverage"] == 0
    assert result["components"]["market_context"]["coverage"] == 0
    assert result["action"] == "HOLD"


def test_unified_equity_route_is_read_only():
    result = unified_equity(UnifiedEquityRequest(**bullish_inputs()))
    assert result["action"] == "BUY"
    assert result["live_execution_enabled"] is False
    assert result["orders_placed"] is False



def test_unified_equity_requires_confirmed_independent_timeframes_when_supplied():
    payload = bullish_inputs()
    payload["timeframe_alignment"] = {
        "state": "insufficient_timeframes", "available_timeframe_count": 1,
    }
    result = analyze_unified_equity(**payload)
    assert result["action"] == "HOLD"
    assert any("multi-timeframe confirmation is unavailable" in risk.lower() for risk in result["risks"])
