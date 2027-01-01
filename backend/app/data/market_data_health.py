"""Read-only health assessment for persisted multi-symbol market data."""
from __future__ import annotations

from typing import Any


def assess_symbol_health(
    symbol: str,
    quality: dict[str, Any],
    stream: dict[str, Any] | None,
    *,
    minimum_candles: int = 60,
) -> dict[str, Any]:
    """Combine candle integrity/freshness with managed-stream state.

    An absent stream is reported as unknown/not-managed because the selected
    chart may be supplied by a separate WebSocket. It is not treated as failure.
    """
    stream_status = str(stream.get("status", "unknown")) if stream else "not_managed"
    invalid = int(quality.get("invalid_candle_count", 0) or 0)
    duplicates = int(quality.get("duplicate_timestamps", 0) or 0)
    out_of_order = int(quality.get("out_of_order_rows", 0) or 0)
    gaps = int(quality.get("intraday_gap_count", 0) or 0)
    available = int(quality.get("available_candles", 0) or 0)
    stale = bool(quality.get("stale", True))
    integrity_ok = invalid == 0 and duplicates == 0 and out_of_order == 0
    history_sufficient = available >= minimum_candles
    stream_error = stream_status == "error"
    research_ready = (
        history_sufficient and not stale and integrity_ok and gaps == 0
        and not stream_error
    )

    if available == 0:
        health_status = "no_history"
    elif not integrity_ok:
        health_status = "invalid_data"
    elif stale:
        health_status = "stale"
    elif stream_error:
        health_status = "stream_error"
    elif not history_sufficient:
        health_status = "insufficient_history"
    elif gaps:
        health_status = "gaps_detected"
    else:
        health_status = "healthy"

    return {
        "symbol": symbol,
        "health_status": health_status,
        "research_ready": research_ready,
        "stream": {
            "status": stream_status,
            "running": bool(stream.get("running", False)) if stream else False,
            "ticks_received": int(stream.get("ticks_received", 0) or 0) if stream else 0,
            "last_tick_at": stream.get("last_tick_at") if stream else None,
            "last_error": stream.get("last_error") if stream else None,
        },
        "candles": {
            "status": quality.get("status", "unknown"),
            "available": available,
            "requested_limit": quality.get("requested_limit"),
            "history_coverage_pct": quality.get("history_coverage_pct"),
            "latest_candle_time": quality.get("latest_candle_time"),
            "latest_candle_age_hours": quality.get("latest_candle_age_hours"),
            "stale": stale,
            "invalid_candle_count": invalid,
            "duplicate_timestamps": duplicates,
            "out_of_order_rows": out_of_order,
            "intraday_gap_count": gaps,
            "estimated_missing_intraday_candles": int(
                quality.get("estimated_missing_intraday_candles", 0) or 0
            ),
            "intraday_gaps": list(quality.get("intraday_gaps", [])),
            "intraday_gap_details_truncated": bool(
                quality.get("intraday_gap_details_truncated", False)
            ),
            "warnings": list(quality.get("warnings", [])),
            "repair_performed": False,
            "synthetic_candles_created": 0,
        },
    }


def summarize_symbol_health(items: list[dict[str, Any]]) -> dict[str, int]:
    """Count health outcomes without collapsing distinct failure modes."""
    return {
        "total_symbols": len(items),
        "research_ready": sum(bool(item["research_ready"]) for item in items),
        "healthy": sum(item["health_status"] == "healthy" for item in items),
        "stale": sum(item["health_status"] == "stale" for item in items),
        "invalid_data": sum(item["health_status"] == "invalid_data" for item in items),
        "stream_error": sum(item["health_status"] == "stream_error" for item in items),
        "insufficient_history": sum(item["health_status"] == "insufficient_history" for item in items),
        "gaps_detected": sum(item["health_status"] == "gaps_detected" for item in items),
        "no_history": sum(item["health_status"] == "no_history" for item in items),
    }
