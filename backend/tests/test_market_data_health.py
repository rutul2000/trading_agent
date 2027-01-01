from app.data.market_data_health import assess_symbol_health, summarize_symbol_health


def quality(**overrides):
    result = {
        "status": "incomplete",
        "available_candles": 120,
        "requested_limit": 500,
        "history_coverage_pct": 24.0,
        "latest_candle_time": 1798784400,
        "latest_candle_age_hours": 0.05,
        "stale": False,
        "invalid_candle_count": 0,
        "duplicate_timestamps": 0,
        "out_of_order_rows": 0,
        "intraday_gap_count": 0,
        "estimated_missing_intraday_candles": 0,
        "intraday_gaps": [],
        "intraday_gap_details_truncated": False,
        "warnings": ["Requested history is not fully available."],
        "repair_performed": False,
        "synthetic_candles_created": 0,
    }
    result.update(overrides)
    return result


def test_fresh_valid_data_is_research_ready_even_when_requested_history_is_partial():
    item = assess_symbol_health(
        "NSE:INFY", quality(),
        {"status": "streaming", "running": True, "ticks_received": 20},
    )
    assert item["health_status"] == "healthy"
    assert item["research_ready"] is True
    assert item["candles"]["status"] == "incomplete"
    assert item["candles"]["history_coverage_pct"] == 24.0
    assert item["candles"]["synthetic_candles_created"] == 0


def test_stale_data_is_not_research_ready():
    item = assess_symbol_health("NSE:INFY", quality(stale=True), None)
    assert item["health_status"] == "stale"
    assert item["research_ready"] is False
    assert item["stream"]["status"] == "not_managed"


def test_invalid_data_blocks_research_readiness():
    item = assess_symbol_health(
        "NSE:TCS", quality(invalid_candle_count=1), None,
    )
    assert item["health_status"] == "invalid_data"
    assert item["research_ready"] is False


def test_stream_error_blocks_research_readiness_without_hiding_candle_quality():
    item = assess_symbol_health(
        "NSE:SBIN", quality(),
        {"status": "error", "running": False, "ticks_received": 10,
         "last_error": "stream ended"},
    )
    assert item["health_status"] == "stream_error"
    assert item["research_ready"] is False
    assert item["candles"]["invalid_candle_count"] == 0
    assert item["stream"]["last_error"] == "stream ended"


def test_gap_details_are_preserved_in_symbol_health_response():
    details = [{
        "previous_candle_time": 1798785000,
        "previous_candle_time_ist": "2027-01-01T12:00:00+05:30",
        "next_candle_time": 1798785600,
        "next_candle_time_ist": "2027-01-01T12:10:00+05:30",
        "delta_seconds": 600,
        "estimated_missing_candles": 1,
        "timeframe": "5minute",
    }]
    item = assess_symbol_health(
        "NSE:INFY",
        quality(intraday_gap_count=1, estimated_missing_intraday_candles=1,
                intraday_gaps=details),
        None,
    )
    assert item["health_status"] == "gaps_detected"
    assert item["candles"]["intraday_gaps"] == details
    assert item["candles"]["intraday_gap_details_truncated"] is False


def test_insufficient_history_and_gaps_are_distinct_blockers():
    insufficient = assess_symbol_health(
        "NSE:INFY", quality(available_candles=30), None,
    )
    gaps = assess_symbol_health(
        "NSE:TCS", quality(intraday_gap_count=2), None,
    )
    assert insufficient["health_status"] == "insufficient_history"
    assert gaps["health_status"] == "gaps_detected"
    assert not insufficient["research_ready"]
    assert not gaps["research_ready"]


def test_summary_counts_each_health_state():
    items = [
        assess_symbol_health("NSE:INFY", quality(), None),
        assess_symbol_health("NSE:TCS", quality(stale=True), None),
        assess_symbol_health("NSE:SBIN", quality(invalid_candle_count=1), None),
    ]
    summary = summarize_symbol_health(items)
    assert summary == {
        "total_symbols": 3,
        "research_ready": 1,
        "healthy": 1,
        "stale": 1,
        "invalid_data": 1,
        "stream_error": 0,
        "insufficient_history": 0,
        "gaps_detected": 0,
        "no_history": 0,
    }
