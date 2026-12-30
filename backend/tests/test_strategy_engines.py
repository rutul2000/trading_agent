import pytest

from app.strategy_engines import (
    EquityEngine, FuturesEngine, MarketEngine, OptionsEngine,
    RecommendationEngine, EngineType,
)


def test_equity_engine_requires_price_and_atr():
    signal = EquityEngine().analyze({"price": 100})
    assert signal.score == 0
    assert signal.data_quality == 0


def test_equity_engine_scores_trend_momentum_and_volume():
    signal = EquityEngine().analyze({
        "price": 110, "atr": 2, "ema_fast": 108, "ema_slow": 104,
        "rsi": 61, "macd_histogram": 1.2, "relative_volume": 1.8,
        "previous_close": 109, "vwap": 107, "adx": 24,
        "timeframe_scores": {"5minute": 65, "15minute": 70, "day": 72},
    })
    assert signal.score > 0
    assert signal.data_quality > 0.8
    assert "EMA trend" in " ".join(signal.evidence)


def test_options_engine_flags_missing_chain_and_never_selects_contract():
    signal = OptionsEngine().analyze({"pcr_oi": 1.2, "iv_rank": 35})
    assert signal.score > 0
    assert any("contract" in risk.lower() for risk in signal.risks)
    assert signal.metrics["contract_candidates"] == []


def test_futures_engine_detects_short_buildup_and_expiry_risk():
    signal = FuturesEngine().analyze({
        "price_change_pct": -1.2, "oi_change_pct": 8,
        "basis_pct": 0.7, "relative_volume": 1.8,
        "days_to_expiry": 2, "instrument_verified": True,
    })
    assert signal.score < 0
    assert any("expiry" in risk.lower() for risk in signal.risks)


def test_market_engine_detects_breadth_and_vix_risk():
    signal = MarketEngine().analyze({
        "index_trend_score": 55, "advance_decline_ratio": 1.7,
        "pct_above_20dma": 68, "sector_relative_strength": 8,
        "india_vix": 27, "fii_net_flow": 100, "dii_net_flow": 20,
    })
    assert signal.score > 0
    assert any("VIX" in risk for risk in signal.risks)


def test_recommendation_requires_atr_and_keeps_live_execution_off():
    from app.strategy_engines.core import EngineSignal
    engine = RecommendationEngine()
    signals = [
        EngineSignal(EngineType.EQUITY, 80, .8, 1.0),
        EngineSignal(EngineType.MARKET, 50, .5, .8),
    ]
    result = engine.recommend(signals, price=100)
    assert result.action == "HOLD"
    assert result.stop_loss is None
    assert result.live_execution_enabled is False


def test_recommendation_creates_atr_risk_levels_and_separates_confidence():
    from app.strategy_engines.core import EngineSignal
    engine = RecommendationEngine()
    result = engine.recommend([
        EngineSignal(EngineType.EQUITY, 85, .85, 1),
        EngineSignal(EngineType.MARKET, 65, .65, 1),
    ], price=100, atr=2)
    assert result.action == "BUY"
    assert result.stop_loss == 97
    assert result.targets == (106, 109)
    assert 0 < result.confidence <= 1



def test_recommendation_deduplicates_engine_inputs():
    from app.strategy_engines.core import EngineSignal
    result = RecommendationEngine().recommend([
        EngineSignal(EngineType.EQUITY, 80, .8, .8),
        EngineSignal(EngineType.EQUITY, -100, 1, .1),
        EngineSignal(EngineType.MARKET, 50, .5, .8),
    ], price=100, atr=2)
    assert result.engine_scores["equity"] == 80
    assert len(result.engine_scores) == 2
