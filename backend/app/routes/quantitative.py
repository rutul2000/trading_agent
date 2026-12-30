"""Read-only quantitative research endpoints."""
from __future__ import annotations

from typing import Any
import pandas as pd
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..strategy_engines.quantitative import evaluate_strategies, backtest_close_to_close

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
