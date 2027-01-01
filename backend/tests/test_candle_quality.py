from datetime import datetime
from zoneinfo import ZoneInfo

from app.strategy_engines.candle_quality import analyze_candle_quality


IST = ZoneInfo("Asia/Kolkata")


def candle(stamp, price=100.0, volume=1000.0):
    return {
        "time": stamp, "open": price, "high": price + 2,
        "low": price - 2, "close": price + 1, "volume": volume,
    }


def epoch(hour, minute):
    return int(datetime(2026, 12, 30, hour, minute, tzinfo=IST).timestamp())


def test_quality_reports_intraday_gaps_without_counting_overnight_gaps():
    rows = [
        candle(epoch(10, 0)),
        candle(epoch(10, 5)),
        candle(epoch(10, 20)),
        candle(epoch(15, 25)),
        candle(epoch(9, 15) + 86400),
    ]
    result = analyze_candle_quality(
        rows, "5minute", requested_limit=5, max_age_hours=24,
        now_epoch=epoch(10, 0) + 86400,
    )
    assert result["intraday_gap_count"] == 2
    assert result["estimated_missing_intraday_candles"] >= 2
    assert len(result["intraday_gaps"]) == 2
    first_gap = result["intraday_gaps"][0]
    assert first_gap["previous_candle_time"] == epoch(10, 5)
    assert first_gap["next_candle_time"] == epoch(10, 20)
    assert first_gap["delta_seconds"] == 15 * 60
    assert first_gap["estimated_missing_candles"] == 2
    assert first_gap["timeframe"] == "5minute"
    assert first_gap["previous_candle_time_ist"].endswith("+05:30")
    assert first_gap["next_candle_time_ist"].endswith("+05:30")
    assert result["intraday_gap_details_truncated"] is False
    assert result["repair_performed"] is False
    assert result["synthetic_candles_created"] == 0


def test_quality_detects_invalid_ohlcv_duplicate_and_out_of_order_rows():
    rows = [
        candle(epoch(10, 5)),
        candle(epoch(10, 0), price=-10),
        candle(epoch(10, 5), volume=-1),
    ]
    result = analyze_candle_quality(
        rows, "5minute", requested_limit=3, max_age_hours=24,
        now_epoch=epoch(10, 6),
    )
    assert result["status"] == "invalid_data"
    assert result["duplicate_timestamps"] == 1
    assert result["out_of_order_rows"] == 1
    assert result["invalid_candle_count"] == 2


def test_quality_reports_partial_history_and_stale_data():
    result = analyze_candle_quality(
        [candle(epoch(10, 0))], "15minute", requested_limit=100,
        max_age_hours=1, now_epoch=epoch(15, 0),
    )
    assert result["status"] == "stale"
    assert result["history_coverage_pct"] == 1.0
    assert result["requested_history_fully_available"] is False
    assert result["stale"] is True


def test_quality_rejects_unsupported_timeframe_and_bad_limits():
    import pytest

    with pytest.raises(ValueError, match="Unsupported timeframe"):
        analyze_candle_quality([], "2hour", requested_limit=10)
    with pytest.raises(ValueError, match="requested_limit"):
        analyze_candle_quality([], "5minute", requested_limit=0)


def test_ingestion_validator_rejects_bad_rows_and_deduplicates_by_timestamp():
    from app.strategy_engines.candle_quality import validate_and_deduplicate_candles

    rows = [
        candle(epoch(10, 0), 100),
        candle(epoch(10, 5), 101),
        candle(epoch(10, 0), 102),  # later valid copy wins
        candle(epoch(10, 10), -1),  # invalid price
        {"time": epoch(10, 15), "open": 100, "high": 99,
         "low": 98, "close": 99, "volume": 100},  # invalid OHLC range
    ]
    accepted, stats = validate_and_deduplicate_candles(rows)

    assert [item["time"] for item in accepted] == [epoch(10, 0), epoch(10, 5)]
    assert accepted[0]["open"] == 102
    assert stats == {"received": 5, "accepted": 2, "rejected": 2, "duplicates": 1}


def test_single_candle_validator_accepts_valid_rows_for_multiple_symbols():
    from app.strategy_engines.candle_quality import validate_candle_ohlcv

    # Prices intentionally span different NSE equity price scales.
    for symbol, price in (("INFY", 1842.5), ("TCS", 4120.0), ("HDFCBANK", 1765.25)):
        accepted = validate_candle_ohlcv(candle(epoch(10, 20), price=price))
        assert accepted["close"] == price + 1
        assert accepted["time"] == epoch(10, 20)


def test_single_candle_validator_rejects_known_reliance_anomaly_and_other_bad_rows():
    import math
    import pytest
    from app.strategy_engines.candle_quality import validate_candle_ohlcv

    malformed = [
        # Observed pattern: open below low while H/L/C are clustered together.
        {"time": epoch(10, 20), "open": 1214.6, "high": 1226.8,
         "low": 1225.5, "close": 1225.7, "volume": 21207},
        # Another symbol: high does not contain the open.
        {"time": epoch(10, 25), "open": 1845, "high": 1840,
         "low": 1838, "close": 1839, "volume": 5000},
        # Non-finite quote and negative volume must never enter storage.
        {"time": epoch(10, 30), "open": math.nan, "high": 100,
         "low": 99, "close": 100, "volume": 100},
        {"time": epoch(10, 35), "open": 100, "high": 102,
         "low": 99, "close": 101, "volume": -1},
    ]
    for row in malformed:
        with pytest.raises(ValueError, match="OHLCV integrity"):
            validate_candle_ohlcv(row)

def test_gap_details_are_capped_without_truncating_aggregate_counts():
    start = epoch(9, 15)
    rows = [candle(start + index * 600) for index in range(28)]
    result = analyze_candle_quality(
        rows, "5minute", requested_limit=len(rows), max_age_hours=24,
        now_epoch=rows[-1]["time"] + 60,
    )
    assert result["intraday_gap_count"] == 27
    assert result["estimated_missing_intraday_candles"] == 27
    assert len(result["intraday_gaps"]) == 25
    assert result["intraday_gap_details_truncated"] is True
