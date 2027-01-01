"""Control endpoints and read-only health diagnostics for Kite CLI ingestion."""
from __future__ import annotations

import time

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from ..data.kite_cli_ingestion import kite_cli_ingestion
from ..data.market_data_health import assess_symbol_health, summarize_symbol_health
from ..db import get_connection
from ..strategy_engines.candle_quality import analyze_candle_quality

router = APIRouter(prefix="/api/kite-cli/ingestion", tags=["kite-cli-ingestion"])


class IngestionSymbols(BaseModel):
    # Empty means reconcile to no background streams (stop all).
    symbols: list[str] = Field(default_factory=list, max_length=20)


@router.get("/status")
def ingestion_status():
    return kite_cli_ingestion.status()


@router.get("/health")
def ingestion_health(
    symbols: str = Query(..., min_length=1, description="Comma-separated equity symbols"),
    timeframe: str = "5minute",
    limit: int = 500,
    max_age_hours: float = 1.0,
):
    """Assess stored candle quality and managed stream state for up to 20 symbols."""
    normalized = list(dict.fromkeys(
        item.strip().upper() for item in symbols.split(",") if item.strip()
    ))
    allowed_timeframes = {
        "minute", "1minute", "3minute", "5minute", "10minute",
        "15minute", "30minute", "60minute", "day",
    }
    if not normalized or len(normalized) > 20:
        raise HTTPException(400, "Supply between 1 and 20 unique symbols.")
    if any(len(item) > 40 or ":" in item and not item.split(":", 1)[0] in {"NSE", "BSE"} for item in normalized):
        raise HTTPException(400, "Symbols must be valid equity names, optionally exchange-qualified.")
    if timeframe not in allowed_timeframes:
        raise HTTPException(400, "Unsupported timeframe.")
    if limit < 1 or limit > 2000:
        raise HTTPException(400, "limit must be between 1 and 2000.")
    if not 0 < max_age_hours <= 24 * 365:
        raise HTTPException(400, "max_age_hours must be greater than 0 and at most 8760.")

    stream_states = {
        item["symbol"]: item for item in kite_cli_ingestion.status()["symbols"]
    }
    now_epoch = int(time.time())
    results = []
    with get_connection() as con:
        for symbol in normalized:
            qualified = symbol if ":" in symbol else f"NSE:{symbol}"
            exists = con.execute(
                "SELECT 1 FROM candles WHERE symbol=? AND timeframe=? LIMIT 1",
                (qualified, timeframe),
            ).fetchone()
            resolved = qualified if exists else symbol
            rows = con.execute(
                "SELECT time, open, high, low, close, volume FROM candles "
                "WHERE symbol=? AND timeframe=? ORDER BY time DESC LIMIT ?",
                (resolved, timeframe, limit),
            ).fetchall()
            candles = [dict(row) for row in reversed(rows)]
            quality = analyze_candle_quality(
                candles, timeframe, requested_limit=limit,
                max_age_hours=max_age_hours, now_epoch=now_epoch,
            )
            item = assess_symbol_health(symbol, quality, stream_states.get(qualified))
            item["resolved_storage_symbol"] = resolved
            results.append(item)

    return {
        "provider": "zerodha_kite_cli",
        "timeframe": timeframe,
        "requested_limit": limit,
        "max_age_hours": max_age_hours,
        "summary": summarize_symbol_health(results),
        "symbols": results,
        "data_source": "local_candles_database",
        "read_only": True,
        "paper_trading": True,
        "live_execution_enabled": False,
        "orders_placed": False,
    }


@router.post("/start")
def start_ingestion(payload: IngestionSymbols):
    try:
        return kite_cli_ingestion.start(payload.symbols)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/stop")
def stop_ingestion(payload: IngestionSymbols | None = None):
    return kite_cli_ingestion.stop(payload.symbols if payload is not None else None)
