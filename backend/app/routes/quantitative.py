"""Read-only quantitative research endpoints."""
from __future__ import annotations

from typing import Any
from datetime import datetime, timezone
import pandas as pd
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..strategy_engines.quantitative import evaluate_strategies, backtest_close_to_close
from ..strategy_engines.multi_timeframe import summarize_timeframe_alignment
from ..strategy_engines.candle_quality import analyze_candle_quality
from ..db import get_connection

router = APIRouter(prefix="/api/quantitative", tags=["quantitative-research"])


def _resolve_stored_symbol(con, symbol: str, timeframe: str) -> str:
    """Prefer exchange-qualified NSE equity history, retaining legacy fallback.

    Explicitly qualified symbols are never rewritten: derivative contracts and
    non-NSE instruments must retain their exchange identity.
    """
    normalized = symbol.strip().upper()
    if ":" in normalized:
        return normalized

    qualified = f"NSE:{normalized}"
    row = con.execute(
        "SELECT 1 FROM candles WHERE symbol=? AND timeframe=? LIMIT 1",
        (qualified, timeframe),
    ).fetchone()
    if row:
        return qualified
    return normalized


class CandleResearchRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=40)
    timeframe: str = Field(min_length=1, max_length=20)
    candles: list[dict[str, Any]] = Field(min_length=60)
    fee_bps: float = Field(default=10.0, ge=0, le=500)
    slippage_bps: float = Field(default=5.0, ge=0, le=500)


@router.post("/analyze")
def analyze_candles(request: CandleResearchRequest):
    """Run all independent OHLCV strategies and the regime-aware ensemble."""
    try:
        frame = pd.DataFrame(request.candles)
        frame.attrs["timeframe"] = request.timeframe
        result = evaluate_strategies(frame, request.timeframe)
        result["symbol"] = request.symbol.strip().upper()
        return result
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/backtest")
def backtest_candles(request: CandleResearchRequest):
    """Run a chronological close-to-close research baseline with explicit costs."""
    try:
        frame = pd.DataFrame(request.candles)
        frame.attrs["timeframe"] = request.timeframe
        result = backtest_close_to_close(
            frame, fee_bps=request.fee_bps, slippage_bps=request.slippage_bps
        )
        result["symbol"] = request.symbol.strip().upper()
        result["timeframe"] = request.timeframe
        return result
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))



@router.get("/stored/analyze")
def analyze_stored_candles(
    symbol: str,
    timeframe: str = "5minute",
    limit: int = 500,
):
    """Analyze the latest locally stored candles; does not fabricate missing data."""
    if not symbol.strip() or len(symbol) > 40 or len(timeframe) > 20:
        raise HTTPException(status_code=400, detail="Invalid symbol or timeframe.")
    if limit < 60 or limit > 2000:
        raise HTTPException(status_code=400, detail="limit must be between 60 and 2000.")
    with get_connection() as con:
        resolved_symbol = _resolve_stored_symbol(con, symbol, timeframe)
        rows = con.execute(
            "SELECT time, open, high, low, close, volume FROM candles "
            "WHERE symbol=? AND timeframe=? ORDER BY time DESC LIMIT ?",
            (resolved_symbol, timeframe, limit),
        ).fetchall()
    candles = [dict(row) for row in reversed(rows)]
    if len(candles) < 60:
        raise HTTPException(
            status_code=422,
            detail=f"Only {len(candles)} stored candles available; at least 60 are required.",
        )
    try:
        result = evaluate_strategies(pd.DataFrame(candles), timeframe)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    result["symbol"] = symbol.strip().upper()
    result["data_source"] = "local_candles_database"
    result["latest_candle_time"] = candles[-1]["time"]
    return result


@router.get("/stored/backtest")
def backtest_stored_candles(
    symbol: str,
    timeframe: str = "5minute",
    limit: int = 1000,
    fee_bps: float = 10.0,
    slippage_bps: float = 5.0,
):
    """Backtest locally stored candles chronologically with explicit cost assumptions."""
    if not symbol.strip() or len(symbol) > 40 or len(timeframe) > 20:
        raise HTTPException(status_code=400, detail="Invalid symbol or timeframe.")
    if limit < 100 or limit > 2000:
        raise HTTPException(status_code=400, detail="limit must be between 100 and 2000.")
    with get_connection() as con:
        resolved_symbol = _resolve_stored_symbol(con, symbol, timeframe)
        rows = con.execute(
            "SELECT time, open, high, low, close, volume FROM candles "
            "WHERE symbol=? AND timeframe=? ORDER BY time DESC LIMIT ?",
            (resolved_symbol, timeframe, limit),
        ).fetchall()
    candles = [dict(row) for row in reversed(rows)]
    if len(candles) < 100:
        raise HTTPException(
            status_code=422,
            detail=f"Only {len(candles)} stored candles available; at least 100 are required.",
        )
    try:
        result = backtest_close_to_close(
            pd.DataFrame(candles), fee_bps=fee_bps, slippage_bps=slippage_bps
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    result["symbol"] = symbol.strip().upper()
    result["timeframe"] = timeframe
    result["data_source"] = "local_candles_database"
    result["history"] = {
        "available_valid_candles": len(candles),
        "requested_limit": limit,
        "requested_history_fully_available": len(candles) >= limit,
        "latest_candle_time": candles[-1]["time"],
    }
    return result


@router.get("/stored/data-quality")
def inspect_stored_candle_quality(
    symbol: str,
    timeframe: str = "5minute",
    limit: int = 500,
    max_age_hours: float = 24.0,
):
    """Inspect stored OHLCV integrity, history coverage, gaps and freshness."""
    normalized_symbol = symbol.strip().upper()
    allowed = {"minute", "1minute", "3minute", "5minute", "10minute",
               "15minute", "30minute", "60minute", "day"}
    if not normalized_symbol or len(normalized_symbol) > 40:
        raise HTTPException(status_code=400, detail="Invalid symbol.")
    if timeframe not in allowed:
        raise HTTPException(status_code=400, detail="Unsupported timeframe.")
    if limit < 1 or limit > 2000:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 2000.")
    if not 0 < max_age_hours <= 24 * 365:
        raise HTTPException(status_code=400, detail="max_age_hours must be greater than 0 and at most 8760.")
    with get_connection() as con:
        resolved_symbol = _resolve_stored_symbol(con, normalized_symbol, timeframe)
        rows = con.execute(
            "SELECT time, open, high, low, close, volume FROM candles "
            "WHERE symbol=? AND timeframe=? ORDER BY time DESC LIMIT ?",
            (resolved_symbol, timeframe, limit),
        ).fetchall()
    candles = [dict(row) for row in reversed(rows)]
    try:
        quality = analyze_candle_quality(
            candles, timeframe, requested_limit=limit, max_age_hours=max_age_hours
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {
        "symbol": normalized_symbol,
        "resolved_storage_symbol": resolved_symbol,
        "data_source": "local_candles_database",
        "quality": quality,
        "paper_trading": True,
        "live_execution_enabled": False,
    }


@router.get("/stored/multi-timeframe")
def analyze_stored_multi_timeframe(
    symbol: str,
    timeframes: str = "5minute,15minute,60minute,day",
    limit: int = 500,
    max_age_hours: float = 168.0,
):
    """Analyze independently persisted timeframe series; never resample candles."""
    normalized_symbol = symbol.strip().upper()
    requested = list(dict.fromkeys(item.strip() for item in timeframes.split(",") if item.strip()))
    allowed = {"minute", "1minute", "3minute", "5minute", "10minute",
               "15minute", "30minute", "60minute", "day"}
    if not normalized_symbol or len(normalized_symbol) > 40:
        raise HTTPException(status_code=400, detail="Invalid symbol.")
    if not requested or len(requested) > 6 or any(item not in allowed for item in requested):
        raise HTTPException(status_code=400, detail="Use 1 to 6 supported, comma-separated timeframes.")
    if limit < 60 or limit > 2000:
        raise HTTPException(status_code=400, detail="limit must be between 60 and 2000.")
    if not 1 <= max_age_hours <= 24 * 365:
        raise HTTPException(status_code=400, detail="max_age_hours must be between 1 and 8760.")

    now = int(datetime.now(timezone.utc).timestamp())
    timeframe_results = []
    with get_connection() as con:
        for timeframe in requested:
            resolved_symbol = _resolve_stored_symbol(con, normalized_symbol, timeframe)
            rows = con.execute(
                "SELECT time, open, high, low, close, volume FROM candles "
                "WHERE symbol=? AND timeframe=? ORDER BY time DESC LIMIT ?",
                (resolved_symbol, timeframe, limit),
            ).fetchall()
            candles = [dict(row) for row in reversed(rows)]
            if len(candles) < 60:
                timeframe_results.append({
                    "timeframe": timeframe, "status": "insufficient_history",
                    "available_candles": len(candles), "minimum_required": 60,
                    "analysis": None,
                })
                continue
            latest = int(candles[-1]["time"])
            age_hours = max(0.0, (now - latest) / 3600.0)
            stale = age_hours > max_age_hours
            try:
                analysis = evaluate_strategies(pd.DataFrame(candles), timeframe)
            except ValueError as exc:
                timeframe_results.append({
                    "timeframe": timeframe, "status": "invalid_data",
                    "available_candles": len(candles), "error": str(exc),
                    "analysis": None,
                })
                continue
            timeframe_results.append({
                "timeframe": timeframe,
                "status": "stale" if stale else "available",
                "available_candles": len(candles),
                "latest_candle_time": latest,
                "age_hours": round(age_hours, 2),
                "analysis": analysis,
            })

    alignment = summarize_timeframe_alignment(timeframe_results)
    return {
        "symbol": normalized_symbol,
        "data_source": "independently_persisted_local_candles",
        "timeframes": timeframe_results,
        "alignment": alignment,
        "freshness_policy": {"max_age_hours": max_age_hours},
        "paper_trading": True,
        "live_execution_enabled": False,
    }
