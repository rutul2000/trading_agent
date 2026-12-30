from datetime import datetime, timezone, timedelta

import pytest

from app.strategy_engines.features import build_feature_snapshot
from app.strategy_engines.evaluation import performance_metrics


def sample_candles(count=80):
    rows = []
    for i in range(count):
        close = 100 + i * 0.25
        rows.append({
            "time": int((datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(minutes=5*i)).timestamp()),
            "open": close - 0.2, "high": close + 0.5,
            "low": close - 0.5, "close": close,
            "volume": 1000 + i * 5,
        })
    return rows


def test_feature_snapshot_computes_indicators_and_normalizes_symbol():
    result = build_feature_snapshot(sample_candles(), "reliance", "5minute")
    assert result.symbol == "RELIANCE"
    assert result.features["ema_fast"] is not None
    assert result.features["ema_slow"] is not None
    assert result.features["atr"] is not None
    assert result.features["rsi"] is not None
    assert result.data_quality["valid_candles"] == 80


def test_feature_snapshot_rejects_missing_or_invalid_ohlcv():
    with pytest.raises(ValueError, match="Missing required"):
        build_feature_snapshot([{"close": 100}], "RELIANCE", "day")
    with pytest.raises(ValueError, match="No valid"):
        build_feature_snapshot([{
            "open": 10, "high": 8, "low": 11, "close": 9, "volume": 100,
        }], "RELIANCE", "day")


def test_feature_snapshot_marks_stale_data():
    old = datetime.now(timezone.utc) - timedelta(hours=1)
    rows = sample_candles(60)
    rows[-1]["time"] = int(old.timestamp())
    result = build_feature_snapshot(rows, "TCS", "5minute",
                                    max_age_seconds=300)
    assert result.data_quality["freshness_ok"] is False


def test_performance_metrics_handles_empty_and_positive_negative_returns():
    empty = performance_metrics([])
    assert empty["trade_count"] == 0
    assert empty["win_rate_pct"] is None
    result = performance_metrics([2, -1, 3, -2], [1, -0.5, 2, -1])
    assert result["win_rate_pct"] == 50
    assert result["profit_factor"] == pytest.approx(5 / 3)
    assert result["expectancy_pct"] == pytest.approx(0.5)
    assert result["max_drawdown_pct"] > 0
