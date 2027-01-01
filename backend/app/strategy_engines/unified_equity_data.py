"""Stored-data assembly and validation for unified equity research.

This module is read-only. It consumes persisted OHLCV only, excludes candles
whose bars have not closed, and never resamples or fabricates observations.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

from ..db import get_connection
from .candle_quality import analyze_candle_quality
from .equity_microstructure import analyze_equity_microstructure
from .features import build_feature_snapshot
from .multi_timeframe import summarize_timeframe_alignment
from .quantitative import evaluate_strategies
from .unified_equity import analyze_unified_equity

IST = ZoneInfo("Asia/Kolkata")
TIMEFRAME_SECONDS = {
    "1minute": 60, "3minute": 180, "5minute": 300, "10minute": 600,
    "15minute": 900, "30minute": 1800, "60minute": 3600, "day": 86400,
}
TIMEFRAME_MINUTES = {
    "1minute": 1, "3minute": 3, "5minute": 5, "10minute": 10,
    "15minute": 15, "30minute": 30, "60minute": 60,
}


def _resolve_symbol(con: Any, symbol: str, timeframe: str) -> str:
    normalized = symbol.strip().upper()
    if ":" in normalized:
        return normalized
    qualified = f"NSE:{normalized}"
    exists = con.execute(
        "SELECT 1 FROM candles WHERE symbol=? AND timeframe=? LIMIT 1",
        (qualified, timeframe),
    ).fetchone()
    return qualified if exists else normalized


def _load_closed_candles(
    con: Any, symbol: str, timeframe: str, limit: int, now_epoch: int
) -> tuple[str, list[dict[str, Any]]]:
    resolved = _resolve_symbol(con, symbol, timeframe)
    rows = con.execute(
        "SELECT time, open, high, low, close, volume FROM candles "
        "WHERE symbol=? AND timeframe=? ORDER BY time DESC LIMIT ?",
        (resolved, timeframe, limit),
    ).fetchall()
    interval = TIMEFRAME_SECONDS[timeframe]
    candles = [dict(row) for row in reversed(rows)]
    # Candle timestamps are bar-open times. Never analyse a bar before its
    # nominal close. Daily bars are conservatively held until the next day.
    candles = [row for row in candles if int(row["time"]) + interval <= now_epoch]
    return resolved, candles


def _session_rows(candles: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in candles:
        day = datetime.fromtimestamp(int(row["time"]), IST).date().isoformat()
        grouped.setdefault(day, []).append(row)
    return grouped


def assemble_stored_unified_equity(
    *,
    symbol: str,
    timeframe: str = "5minute",
    limit: int = 1000,
    max_age_seconds: int = 900,
    now_epoch: int | None = None,
) -> dict[str, Any]:
    """Build unified equity research from closed, independently stored candles."""
    normalized = symbol.strip().upper()
    if not normalized or len(normalized) > 40:
        raise ValueError("symbol must contain 1 to 40 characters")
    if timeframe not in TIMEFRAME_SECONDS:
        raise ValueError("Unsupported timeframe")
    if limit < 60 or limit > 2000:
        raise ValueError("limit must be between 60 and 2000")
    if max_age_seconds < 0 or max_age_seconds > 7 * 24 * 3600:
        raise ValueError("max_age_seconds must be between 0 and 604800")

    now = int(now_epoch if now_epoch is not None else datetime.now().timestamp())
    with get_connection() as con:
        resolved, candles = _load_closed_candles(con, normalized, timeframe, limit, now)
        if len(candles) < 60:
            raise ValueError(
                f"Only {len(candles)} closed stored {timeframe} candles available; "
                "at least 60 are required."
            )

        snapshot = build_feature_snapshot(
            candles, normalized, timeframe, now=datetime.fromtimestamp(now, tz=IST),
            max_age_seconds=max_age_seconds,
        )
        quality = analyze_candle_quality(
            candles, timeframe, requested_limit=limit,
            max_age_hours=max(1e-9, max_age_seconds / 3600.0),
            now_epoch=now,
        )

        timeframe_rows: list[dict[str, Any]] = []
        for tf in ("5minute", "15minute", "60minute", "day"):
            if tf not in TIMEFRAME_SECONDS:
                continue
            tf_symbol, tf_candles = _load_closed_candles(con, normalized, tf, limit, now)
            if len(tf_candles) < 60:
                timeframe_rows.append({
                    "timeframe": tf, "status": "insufficient_history",
                    "available_candles": len(tf_candles), "analysis": None,
                })
                continue
            try:
                analysis = evaluate_strategies(pd.DataFrame(tf_candles), tf)
                latest = int(tf_candles[-1]["time"])
                age = max(0, now - (latest + TIMEFRAME_SECONDS[tf]))
                status = "stale" if age > max_age_seconds else "available"
                timeframe_rows.append({
                    "timeframe": tf, "status": status,
                    "available_candles": len(tf_candles),
                    "latest_candle_time": latest, "age_seconds": age,
                    "resolved_storage_symbol": tf_symbol, "analysis": analysis,
                })
            except ValueError as exc:
                timeframe_rows.append({
                    "timeframe": tf, "status": "invalid_data",
                    "available_candles": len(tf_candles),
                    "error": str(exc), "analysis": None,
                })
        alignment = summarize_timeframe_alignment(timeframe_rows)

        microstructure: dict[str, Any] | None = None
        micro_status = "not_applicable"
        if timeframe in TIMEFRAME_MINUTES:
            sessions = _session_rows(candles)
            dates = sorted(sessions)
            current = sessions[dates[-1]] if dates else []
            previous = sessions[dates[-2]] if len(dates) >= 2 else []
            minutes = TIMEFRAME_MINUTES[timeframe]
            expected_session_bars = 375 // minutes if 375 % minutes == 0 else -1
            previous_complete = bool(
                previous and expected_session_bars > 0
                and len(previous) == expected_session_bars
                and datetime.fromtimestamp(int(previous[0]["time"]), IST).strftime("%H:%M") == "09:15"
                and datetime.fromtimestamp(int(previous[-1]["time"]) + minutes * 60, IST).strftime("%H:%M") == "15:30"
            )
            try:
                microstructure = analyze_equity_microstructure(
                    current,
                    timeframe_minutes=minutes,
                    opening_range_minutes=max(15, minutes),
                    previous_session_candles=previous or None,
                    previous_session_complete=previous_complete,
                )
                micro_status = "available"
            except ValueError as exc:
                micro_status = "incomplete_or_invalid_session"
                microstructure = {
                    "status": micro_status,
                    "reason": str(exc),
                    "signal": {"score": None, "data_quality": 0, "evidence": [], "risks": [str(exc)]},
                }

    features = dict(snapshot.features)
    invalid_storage_data = quality["status"] == "invalid_data"
    features["data_quality"] = {
        **snapshot.data_quality,
        "freshness_ok": bool(snapshot.data_quality["freshness_ok"]) and not invalid_storage_data,
        "feature_coverage": snapshot.data_quality["feature_coverage"],
    }
    result = analyze_unified_equity(
        features=features,
        microstructure=microstructure,
        timeframe_alignment=alignment,
        market_context=None,
    )
    return {
        **result,
        "symbol": normalized,
        "resolved_storage_symbol": resolved,
        "timeframe": timeframe,
        "data_source": "local_candles_database",
        "data_validation": {
            "status": quality["status"],
            "requested_limit": limit,
            "closed_candles_used": len(candles),
            "latest_closed_candle_time": candles[-1]["time"],
            "latest_candle_age_seconds": snapshot.data_quality["age_seconds"],
            "max_age_seconds": max_age_seconds,
            "invalid_candle_count": quality["invalid_candle_count"],
            "duplicate_timestamps": quality["duplicate_timestamps"],
            "intraday_gap_count": quality["intraday_gap_count"],
            "estimated_missing_intraday_candles": quality["estimated_missing_intraday_candles"],
            "warnings": quality["warnings"],
            "invalid_storage_data_blocks_directional_signal": invalid_storage_data,
            "synthetic_candles_created": 0,
            "lookahead_policy": "Only bars whose nominal close time is not later than the request time are used; no resampling.",
        },
        "multi_timeframe": {
            "alignment": alignment,
            "timeframes": timeframe_rows,
        },
        "microstructure_status": micro_status,
        "microstructure": microstructure,
        "market_context_status": "not_supplied",
        "paper_trading": True,
        "live_execution_enabled": False,
        "orders_placed": False,
    }
