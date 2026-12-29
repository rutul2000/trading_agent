import numpy as np
import pandas as pd
import pytest

from app.analysis.technical.indicators import (
    TechnicalIndicators,
    TrendDirection,
    compute_indicators,
    dataframe_from_candles,
)


def candles(count=120):
    index = pd.date_range("2026-01-01", periods=count, freq="5min")
    close = pd.Series(100 + np.arange(count) * 0.08 + np.sin(np.arange(count) / 4), index=index)
    return pd.DataFrame({
        "open": close - 0.2,
        "high": close + 0.8,
        "low": close - 0.7,
        "close": close,
        "volume": 1000 + np.arange(count) * 3,
    }, index=index)


def test_120_candles_compute_all_and_psar_is_scalar():
    df = candles(120)
    indicators = compute_indicators(df)
    assert indicators["PSAR"].value is None or isinstance(indicators["PSAR"].value, float)
    assert indicators["SMA_200"].value is None
    assert indicators["EMA_200"].value is None
    assert "RSI_14" in indicators
    assert "BOLLINGER_BANDS" in indicators


def test_long_history_has_long_period_indicators():
    indicators = compute_indicators(candles(260))
    assert indicators["SMA_200"].value is not None
    assert indicators["EMA_200"].value is not None
    assert indicators["ICHIMOKU"].value["senkou_b"] is not None


def test_short_history_returns_partial_results_without_crashing():
    indicators = compute_indicators(candles(8))
    assert "SMA_200" in indicators
    assert indicators["SMA_200"].value is None
    assert "RECENT_HIGH_20" in indicators


def test_empty_input_returns_empty_results():
    assert compute_indicators(pd.DataFrame()) == {}


def test_missing_required_columns_raise_clear_error():
    with pytest.raises(ValueError, match="missing required columns"):
        compute_indicators(pd.DataFrame({"close": [10.0]}))


def test_candle_conversion_handles_timestamp_strings():
    df = dataframe_from_candles([
        {"time": "2026-01-01T09:15:00", "open": 10, "high": 12, "low": 9, "close": 11, "volume": 100}
    ])
    assert isinstance(df.index, pd.DatetimeIndex)
    assert len(df) == 1


def test_all_result_values_are_json_safe():
    indicators = compute_indicators(candles(120))
    for result in indicators.values():
        assert not isinstance(result.value, (np.generic, pd.Series, pd.DataFrame))
        assert not isinstance(result.metadata, (np.generic, pd.Series, pd.DataFrame))
