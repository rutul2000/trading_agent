"""Deterministic quality diagnostics for persisted OHLCV candles.

This module is deliberately read-only: it diagnoses stored bars and never repairs,
interpolates, resamples, or fabricates market data.
"""
from __future__ import annotations

import math
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Any

TIMEFRAME_SECONDS = {
    "minute": 60, "1minute": 60, "3minute": 180, "5minute": 300,
    "10minute": 600, "15minute": 900, "30minute": 1800,
    "60minute": 3600,
}
IST = ZoneInfo("Asia/Kolkata")


def validate_and_deduplicate_candles(
    candles: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Validate normalized OHLCV rows and keep the last valid row per timestamp."""
    by_timestamp: dict[int, dict[str, Any]] = {}
    rejected = 0
    duplicates = 0
    for row in candles:
        try:
            stamp = int(row["time"])
            values = {key: float(row[key]) for key in ("open", "high", "low", "close", "volume")}
            o, h, low, close, volume = (values[k] for k in ("open", "high", "low", "close", "volume"))
            if stamp <= 0 or not all(math.isfinite(value) for value in values.values()):
                raise ValueError("non-finite or invalid timestamp")
            if min(o, h, low, close) <= 0 or volume < 0:
                raise ValueError("non-positive price or negative volume")
            if h < max(o, low, close) or low > min(o, h, close):
                raise ValueError("inconsistent OHLC range")
            normalized = {"time": stamp, **values}
        except (KeyError, TypeError, ValueError, OverflowError):
            rejected += 1
            continue
        if stamp in by_timestamp:
            duplicates += 1
        by_timestamp[stamp] = normalized
    accepted = [by_timestamp[key] for key in sorted(by_timestamp)]
    return accepted, {
        "received": len(candles),
        "accepted": len(accepted),
        "rejected": rejected,
        "duplicates": duplicates,
    }


def analyze_candle_quality(
    candles: list[dict[str, Any]],
    timeframe: str,
    *,
    requested_limit: int,
    max_age_hours: float = 24.0,
    now_epoch: int | None = None,
) -> dict[str, Any]:
    """Return OHLCV integrity, coverage, intraday-gap and freshness diagnostics."""
    if timeframe not in {*TIMEFRAME_SECONDS, "day"}:
        raise ValueError(f"Unsupported timeframe: {timeframe}")
    if requested_limit < 1:
        raise ValueError("requested_limit must be positive")
    if not math.isfinite(float(max_age_hours)) or max_age_hours <= 0:
        raise ValueError("max_age_hours must be positive and finite")

    now_value = int(now_epoch if now_epoch is not None else datetime.now().timestamp())
    ordered = sorted(candles, key=lambda row: int(row.get("time", 0) or 0))
    timestamps: list[int] = []
    invalid_rows: list[dict[str, Any]] = []
    duplicate_timestamps = 0
    out_of_order_rows = 0
    previous_input_time: int | None = None

    for index, row in enumerate(candles):
        try:
            stamp = int(row["time"])
            values = {key: float(row[key]) for key in ("open", "high", "low", "close", "volume")}
            if previous_input_time is not None and stamp < previous_input_time:
                out_of_order_rows += 1
            previous_input_time = stamp
            if stamp in timestamps:
                duplicate_timestamps += 1
            timestamps.append(stamp)
            o, h, low, close, volume = (values[k] for k in ("open", "high", "low", "close", "volume"))
            reasons = []
            if not all(math.isfinite(value) for value in values.values()):
                reasons.append("non_finite_value")
            if any(value <= 0 for value in (o, h, low, close)):
                reasons.append("non_positive_price")
            if h < max(o, low, close):
                reasons.append("high_below_ohlc")
            if low > min(o, h, close):
                reasons.append("low_above_ohlc")
            if volume < 0:
                reasons.append("negative_volume")
            if stamp <= 0:
                reasons.append("invalid_timestamp")
            if reasons:
                invalid_rows.append({"index": index, "time": stamp, "reasons": reasons})
        except (KeyError, TypeError, ValueError, OverflowError):
            invalid_rows.append({"index": index, "time": row.get("time"), "reasons": ["missing_or_invalid_field"]})

    unique_timestamps = sorted(set(timestamps))
    interval = TIMEFRAME_SECONDS.get(timeframe)
    missing_candles = 0
    gap_count = 0
    gap_details: list[dict[str, Any]] = []
    if interval:
        for left, right in zip(unique_timestamps, unique_timestamps[1:]):
            left_dt = datetime.fromtimestamp(left, IST)
            right_dt = datetime.fromtimestamp(right, IST)
            # Only assess gaps within one NSE trading date and regular session.
            if left_dt.date() != right_dt.date():
                continue
            left_minute = left_dt.hour * 60 + left_dt.minute
            right_minute = right_dt.hour * 60 + right_dt.minute
            if not (555 <= left_minute <= 930 and 555 <= right_minute <= 930):
                continue
            delta = right - left
            if delta > interval + max(2, int(interval * 0.05)):
                absent = max(1, int(round(delta / interval)) - 1)
                missing_candles += absent
                gap_count += 1
                gap_details.append({
                    "previous_candle_time": left,
                    "previous_candle_time_ist": left_dt.isoformat(),
                    "next_candle_time": right,
                    "next_candle_time_ist": right_dt.isoformat(),
                    "delta_seconds": delta,
                    "estimated_missing_candles": absent,
                    "timeframe": timeframe,
                })

    latest = max(unique_timestamps) if unique_timestamps else None
    age_hours = max(0.0, (now_value - latest) / 3600.0) if latest else None
    stale = age_hours is None or age_hours > max_age_hours
    coverage_pct = min(100.0, len(unique_timestamps) / requested_limit * 100.0)
    warnings = []
    if len(unique_timestamps) < requested_limit:
        warnings.append("Requested history is not fully available.")
    if duplicate_timestamps:
        warnings.append("Duplicate candle timestamps were found.")
    if out_of_order_rows:
        warnings.append("Input candle timestamps are not chronological.")
    if invalid_rows:
        warnings.append("One or more candles failed OHLCV integrity checks.")
    if missing_candles:
        warnings.append("Potential missing intraday candles were detected within trading sessions.")
    if stale:
        warnings.append("Latest stored candle is older than the configured freshness threshold.")

    status = "invalid_data" if invalid_rows or duplicate_timestamps else (
        "stale" if stale else ("incomplete" if warnings else "healthy")
    )
    return {
        "status": status,
        "timeframe": timeframe,
        "available_candles": len(candles),
        "unique_timestamps": len(unique_timestamps),
        "requested_limit": requested_limit,
        "history_coverage_pct": round(coverage_pct, 2),
        "requested_history_fully_available": len(unique_timestamps) >= requested_limit,
        "duplicate_timestamps": duplicate_timestamps,
        "out_of_order_rows": out_of_order_rows,
        "invalid_candle_count": len(invalid_rows),
        "invalid_candles": invalid_rows[:25],
        "intraday_gap_count": gap_count,
        "estimated_missing_intraday_candles": missing_candles,
        # Bound response size while retaining the full aggregate gap count.
        "intraday_gaps": gap_details[:25],
        "intraday_gap_details_truncated": gap_count > 25,
        "latest_candle_time": latest,
        "latest_candle_age_hours": round(age_hours, 2) if age_hours is not None else None,
        "max_age_hours": float(max_age_hours),
        "stale": stale,
        "warnings": warnings,
        "repair_performed": False,
        "synthetic_candles_created": 0,
    }



def validate_candle_ohlcv(candle: dict[str, Any]) -> dict[str, Any]:
    """Validate one normalized candle and return numeric OHLCV values.

    Raises ValueError for malformed timestamps, non-finite values, invalid
    prices/volume, or an inconsistent OHLC range. This never mutates storage.
    """
    normalized, stats = validate_and_deduplicate_candles([candle])
    if stats["rejected"] or not normalized:
        raise ValueError("Candle failed OHLCV integrity validation")
    return normalized[0]
