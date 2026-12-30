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


def test_relative_volume_uses_prior_sessions_same_time_without_lookahead():
    rows = []
    # Six prior sessions provide a same-time baseline; current-session bars
    # are deliberately much larger and must not contaminate that baseline.
    for day in range(6):
        stamp = datetime(2026, 1, 5 + day, 8, 40, tzinfo=timezone.utc)  # 14:10 IST
        rows.append({
            "time": int(stamp.timestamp()), "open": 100, "high": 101,
            "low": 99, "close": 100, "volume": 1000,
        })
    current_day = datetime(2026, 1, 12, 3, 45, tzinfo=timezone.utc)  # 09:15 IST
    for i in range(60):
        stamp = current_day + timedelta(minutes=5*i)
        price = 100 + i * 0.05
        rows.append({
            "time": int(stamp.timestamp()), "open": price - 0.1,
            "high": price + 0.5, "low": price - 0.5,
            "close": price, "volume": 5000,
        })
    # Last bar is 14:10 IST, matching the six prior-session observations.
    result = evaluate_strategies(pd.DataFrame(rows), "5minute")
    assert result["features"]["relative_volume"] == pytest.approx(5.0)
    assert result["features"]["relative_volume_method"] == "prior_sessions_same_time_median"
    assert result["features"]["relative_volume_session_aware"] is True
    assert result["features"]["relative_volume_session_sample_count"] == 6


def test_relative_volume_labels_rolling_fallback_when_session_history_is_insufficient():
    result = evaluate_strategies(candles(80), "5minute")
    assert result["features"]["relative_volume_method"] == "rolling_20_bar_fallback"
    assert result["features"]["relative_volume_session_aware"] is False
    assert result["features"]["relative_volume_session_sample_count"] < 5


def test_volume_flow_exposes_obv_cmf_components_and_conflict_warning():
    frame = candles(100, drift=0.0)
    # A sequence of falling closes with closes near each bar's high makes
    # OBV bearish while the Chaikin money-flow proxy remains positive.
    for i in range(90, 100):
        close = 110.0 - (i - 90) * 0.2
        frame.loc[i, ["open", "high", "low", "close"]] = [
            close - 0.5, close + 0.1, close - 2.0, close
        ]
    result = evaluate_strategies(frame, "5minute")
    volume_flow = next(x for x in result["strategies"] if x["name"] == "volume_flow")
    assert any("contribution=" in item and "OBV" in item for item in volume_flow["evidence"])
    assert any("CMF=" in item and "contribution=" in item for item in volume_flow["evidence"])
    assert any("disagree" in warning.lower() for warning in volume_flow["risks"])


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
