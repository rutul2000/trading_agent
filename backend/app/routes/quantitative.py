"""Read-only quantitative research endpoints."""
from __future__ import annotations

from typing import Any
import pandas as pd
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..strategy_engines.quantitative import evaluate_strategies, backtest_close_to_close
from ..db import get_connection

router = APIRouter(prefix="/api/quantitative", tags=["quantitative-research"])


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
        rows = con.execute(
            "SELECT time, open, high, low, close, volume FROM candles "
            "WHERE symbol=? AND timeframe=? ORDER BY time DESC LIMIT ?",
            (symbol.strip().upper(), timeframe, limit),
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
        rows = con.execute(
            "SELECT time, open, high, low, close, volume FROM candles "
            "WHERE symbol=? AND timeframe=? ORDER BY time DESC LIMIT ?",
            (symbol.strip().upper(), timeframe, limit),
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
