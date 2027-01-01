from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.routes.strategy_engines import EquityMicrostructureRequest, equity_microstructure
from app.strategy_engines.equity_microstructure import analyze_equity_microstructure


IST = ZoneInfo("Asia/Kolkata")
TODAY = datetime(2026, 12, 31, 9, 15, tzinfo=IST)


def candle(index, *, open_=100.0, high=101.0, low=99.0, close=100.0, volume=1000.0):
    return {
        "time": (TODAY + timedelta(minutes=5 * index)).isoformat(),
        "open": open_, "high": high, "low": low, "close": close,
        "volume": volume,
    }


def test_orb_vwap_profile_and_previous_session_levels_are_returned():
    rows = [candle(i, close=100.2 + i * 0.05) for i in range(3)]
    rows += [
        candle(3, open_=100.3, high=101.5, low=100.2, close=101.2),
        candle(4, open_=101.2, high=102.0, low=101.0, close=101.8),
    ]
    prior_start = TODAY - timedelta(days=1)
    prior = [{
        "time": (prior_start + timedelta(minutes=5 * i)).isoformat(),
        "open": 98, "high": 100 + i * 0.2, "low": 97, "close": 99,
        "volume": 900,
    } for i in range(75)]

    result = analyze_equity_microstructure(
        rows, timeframe_minutes=5, opening_range_minutes=15,
        previous_session_candles=prior, previous_session_complete=True,
        breakout_lookback=5,
    )

    assert result["opening_range"]["status"] == "available"
    assert result["opening_range"]["breakout"] == "above"
    assert result["session_vwap"] is not None
    assert result["previous_session_levels"]["status"] == "available"
    assert result["opening_range"]["confirmation"] == "confirmed"
    assert result["volume_profile"]["method"] == "candle_range_uniform_bin_proxy"
    assert result["signal"]["action"] == "BUY"
    assert result["paper_trading"] is True
    assert result["live_execution_enabled"] is False
    assert result["orders_placed"] is False


def test_orb_is_unavailable_until_all_opening_range_bars_are_complete():
    result = analyze_equity_microstructure(
        [candle(0), candle(1)], timeframe_minutes=5,
        opening_range_minutes=15, breakout_lookback=5,
    )
    assert result["opening_range"]["status"] == "unavailable"
    assert result["signal"]["action"] == "HOLD"


def test_vwap_is_not_mislabeled_when_input_starts_mid_session():
    rows = [candle(i + 2) for i in range(4)]
    result = analyze_equity_microstructure(
        rows, timeframe_minutes=5, opening_range_minutes=15,
        breakout_lookback=5,
    )
    assert result["session_vwap"] is None
    assert any("Session VWAP unavailable" in item for item in result["signal"]["risks"])


def test_previous_session_levels_require_explicit_completeness_assertion():
    prior_start = TODAY - timedelta(days=1)
    prior = [{
        "time": (prior_start + timedelta(minutes=5 * i)).isoformat(),
        "open": 98, "high": 101, "low": 97, "close": 99, "volume": 500,
    } for i in range(3)]
    result = analyze_equity_microstructure(
        [candle(i) for i in range(4)], timeframe_minutes=5,
        previous_session_candles=prior, previous_session_complete=False,
        breakout_lookback=5,
    )
    assert result["previous_session_levels"]["status"] == "unavailable"


def test_failed_upside_breakout_is_detected_from_two_completed_closes():
    rows = [candle(i) for i in range(5)]
    rows.append(candle(5, open_=100, high=104, low=100, close=103))
    rows.append(candle(6, open_=103, high=103.5, low=99.5, close=100))
    result = analyze_equity_microstructure(
        rows, timeframe_minutes=5, opening_range_minutes=15,
        breakout_lookback=5,
    )
    assert result["failed_breakout"] == "failed_upside_breakout"
    assert any("Failed upside breakout" in item for item in result["signal"]["evidence"])


def test_rejects_non_contiguous_or_duplicate_candle_timestamps():
    with pytest.raises(ValueError, match="contiguous"):
        analyze_equity_microstructure(
            [candle(0), candle(2)], timeframe_minutes=5,
            opening_range_minutes=15, breakout_lookback=5,
        )
    with pytest.raises(ValueError, match="strictly chronological"):
        analyze_equity_microstructure(
            [candle(0), candle(0)], timeframe_minutes=5,
            opening_range_minutes=15, breakout_lookback=5,
        )


def test_rejects_invalid_ohlcv_and_naive_timestamps():
    bad = candle(0)
    bad["high"] = 98
    with pytest.raises(ValueError, match="inconsistent OHLC"):
        analyze_equity_microstructure(
            [bad], timeframe_minutes=5, opening_range_minutes=15,
            breakout_lookback=5,
        )
    naive = candle(0)
    naive["time"] = "2026-12-31T09:15:00"
    with pytest.raises(ValueError, match="timezone"):
        analyze_equity_microstructure(
            [naive], timeframe_minutes=5, opening_range_minutes=15,
            breakout_lookback=5,
        )


def test_route_exposes_read_only_microstructure_analysis():
    request = EquityMicrostructureRequest(
        candles=[candle(i) for i in range(4)],
        timeframe_minutes=5,
        opening_range_minutes=15,
        breakout_lookback=5,
    )
    result = equity_microstructure(request)
    assert result["signal"]["action"] == "HOLD"
    assert result["orders_placed"] is False



def test_orb_breakout_is_pending_until_consecutive_closes_confirm():
    rows = [candle(i, close=100.2 + i * 0.05) for i in range(3)]
    rows.append(candle(3, open_=100.3, high=101.5, low=100.2, close=101.2))
    result = analyze_equity_microstructure(
        rows, timeframe_minutes=5, opening_range_minutes=15,
        breakout_lookback=5, orb_confirmation_bars=2,
    )
    assert result["opening_range"]["breakout"] == "above"
    assert result["opening_range"]["confirmation"] == "pending"
    assert result["signal"]["action"] == "HOLD"
    assert any("pending consecutive-close confirmation" in item for item in result["signal"]["risks"])


def test_volume_profile_distributes_each_candle_volume_across_its_price_range():
    rows = [
        candle(0, low=99, high=101, close=100, volume=100),
        candle(1, low=100, high=102, close=101, volume=200),
        candle(2, low=99.5, high=101.5, close=100.5, volume=300),
    ]
    result = analyze_equity_microstructure(
        rows, timeframe_minutes=5, opening_range_minutes=15,
        breakout_lookback=5, volume_profile_bins=10,
    )
    profile = result["volume_profile"]
    assert profile["method"] == "candle_range_uniform_bin_proxy"
    assert sum(profile["bin_volumes"]) == pytest.approx(600)
    assert sum(value > 0 for value in profile["bin_volumes"]) > 1
