from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from app.strategy_engines.quantitative import evaluate_strategies, backtest_close_to_close


def candles(count=260, drift=0.18):
    rows = []
    price = 100.0
    stamp = datetime(2026, 1, 1, tzinfo=timezone.utc)
    for i in range(count):
        prior = price
        price = max(1.0, price + drift + np.sin(i / 7) * 0.35)
        rows.append({
            "time": int((stamp + timedelta(minutes=5*i)).timestamp()),
            "open": prior, "high": max(prior, price) + 0.4,
            "low": min(prior, price) - 0.4, "close": price,
            "volume": 1000 + (i % 13) * 80,
        })
    return pd.DataFrame(rows)


def test_quantitative_pipeline_returns_independent_models_and_json_safe_features():
    result = evaluate_strategies(candles(), "5minute")
    names = {item["name"] for item in result["strategies"]}
    assert {"trend_momentum", "mean_reversion", "breakout_structure",
            "volatility_expansion", "volume_flow"} <= names
    assert result["regime"]["regime"] in {
        "bull_trend", "bear_trend", "range", "high_volatility", "unknown"
    }
    assert result["ensemble"]["action"] in {"BUY", "SELL", "HOLD"}
    assert result["features"]["ema20"] is not None
    assert result["live_execution_enabled"] is False


def test_feature_coverage_and_strategy_agreement_reflect_real_availability():
    result = evaluate_strategies(candles(120), "5minute")
    quality = result["data_quality"]
    ensemble = result["ensemble"]

    assert result["features"]["ema200"] is None
    assert quality["full_ema200_history_available"] is False
    assert quality["full_ema200_history_required"] == 200
    assert quality["available_feature_count"] < quality["total_feature_count"]
    assert ensemble["feature_coverage"] < 1.0
    assert ensemble["buy_strategy_count"] + ensemble["sell_strategy_count"] + ensemble["hold_strategy_count"] == 5
    assert ensemble["directional_strategy_count"] == ensemble["buy_strategy_count"] + ensemble["sell_strategy_count"]


def test_quantitative_pipeline_rejects_short_history_and_invalid_ohlcv():
    with pytest.raises(ValueError, match="At least 60"):
        evaluate_strategies(candles(40))
    bad = candles(80)
    bad.loc[0, "high"] = 1
    with pytest.raises(ValueError, match="At least 60"):
        evaluate_strategies(bad.iloc[:1])


def test_walk_forward_backtest_reports_costs_and_risk_metrics():
    result = backtest_close_to_close(candles(150), fee_bps=8, slippage_bps=4)
    assert result["bar_count"] > 0
    assert result["fees_bps"] == 8
    assert result["slippage_bps"] == 4
    assert "max_drawdown_pct" in result
    assert result["live_execution_enabled"] is False


def test_backtest_rejects_negative_costs():
    with pytest.raises(ValueError, match="Costs cannot be negative"):
        backtest_close_to_close(candles(100), fee_bps=-1)


def test_backtest_separates_trade_metrics_from_bar_metrics_and_reports_sample_size():
    result = backtest_close_to_close(candles(180), fee_bps=8, slippage_bps=4)

    assert result["trade_count"] >= 0
    assert "win_rate_pct" in result["trade_metrics"]
    assert "active_bar_win_rate_pct" in result["bar_metrics"]
    assert "average_winning_trade_pct" in result["trade_metrics"]
    assert "average_losing_trade_pct" in result["trade_metrics"]
    assert "exposure_pct" in result["risk_and_activity"]
    assert "turnover_per_bar" in result["risk_and_activity"]
    assert "return_to_max_drawdown" in result["risk_and_activity"]
    assert any("sample" in warning.lower() for warning in result["sample_warnings"])
    assert result["paper_trading"] is True
    assert result["live_execution_enabled"] is False


def test_backtest_rejects_non_finite_costs():
    with pytest.raises(ValueError, match="finite"):
        backtest_close_to_close(candles(100), fee_bps=float("nan"))


def test_stored_symbol_resolution_prefers_qualified_nse_history_and_keeps_legacy_fallback():
    import sqlite3
    from app.routes.quantitative import _resolve_stored_symbol

    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE candles (symbol TEXT, timeframe TEXT)")
    con.execute("INSERT INTO candles VALUES (?, ?)", ("NSE:RELIANCE", "5minute"))
    con.execute("INSERT INTO candles VALUES (?, ?)", ("RELIANCE", "day"))

    assert _resolve_stored_symbol(con, "RELIANCE", "5minute") == "NSE:RELIANCE"
    assert _resolve_stored_symbol(con, "RELIANCE", "day") == "RELIANCE"
    assert _resolve_stored_symbol(con, "NFO:RELIANCE", "5minute") == "NFO:RELIANCE"
    assert _resolve_stored_symbol(con, "nse:reliance", "5minute") == "NSE:RELIANCE"
    con.close()
