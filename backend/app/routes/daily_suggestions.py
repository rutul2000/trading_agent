"""NIFTY 50 daily shortlist sourced only from fresh Zerodha Kite CLI history.

The endpoint is read-only. It downloads official index constituents, refreshes
historical candles in bounded batches, and scores only those constituents.
"""
from __future__ import annotations

import asyncio
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query

from ..db import get_connection
from ..brokers.factory import broker_factory, BrokerType
from ..data.manager import data_manager
from ..market_universe import get_nifty50_universe
from .kite_cli import active_cli_streams, cli_status, history

router = APIRouter(prefix="/api/analysis", tags=["daily-suggestions"])
_SCAN_CACHE: dict[tuple[str, int], dict] = {}
_SCAN_CACHE_TTL = 120
_REFRESH_CONCURRENCY = 4


def _ema(values, period):
    if len(values) < period:
        return None
    alpha = 2.0 / (period + 1)
    value = sum(values[:period]) / period
    for item in values[period:]:
        value = item * alpha + value * (1 - alpha)
    return value


def _rsi(values, period=14):
    if len(values) <= period:
        return None
    changes = [values[i] - values[i - 1] for i in range(1, len(values))]
    gains = [max(change, 0) for change in changes]
    losses = [max(-change, 0) for change in changes]
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for gain, loss in zip(gains[period:], losses[period:]):
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
    return 100.0 if avg_loss == 0 else 100 - (100 / (1 + avg_gain / avg_loss))


async def _refresh_symbol(symbol: str, timeframe: str, semaphore: asyncio.Semaphore):
    interval = timeframe
    days = 180 if timeframe == "day" else 10
    async with semaphore:
        try:
            result = await history(symbol=f"NSE:{symbol}", interval=interval, days=days)
            return {"symbol": symbol, "candles_received": len(result.get("candles") or []), "error": None}
        except Exception as exc:
            return {"symbol": symbol, "candles_received": 0, "error": str(getattr(exc, "detail", type(exc).__name__))[:180]}


def _score_symbol(symbol, candles, timeframe, now_local, now_epoch):
    if len(candles) < 30:
        return None
    closes = [float(c["close"]) for c in candles]
    volumes = [float(c["volume"] or 0) for c in candles]
    last = candles[-1]
    age_seconds = max(0, now_epoch - int(last["time"]))
    max_age = 7 * 86400 if timeframe == "day" else 24 * 3600
    candle_date = datetime.fromtimestamp(int(last["time"]), ZoneInfo("Asia/Kolkata")).date()
    if age_seconds > max_age or (timeframe != "day" and candle_date != now_local.date()):
        return None

    ema9, ema21, rsi = _ema(closes, 9), _ema(closes, 21), _rsi(closes, 14)
    if ema9 is None or ema21 is None or rsi is None:
        return None
    macd_fast, macd_slow = _ema(closes, 12), _ema(closes, 26)
    macd_series = [(_ema(closes[:i + 1], 12) or 0) - (_ema(closes[:i + 1], 26) or 0)
                   for i in range(25, len(closes))]
    macd_signal = _ema(macd_series, 9)
    macd_value = (macd_fast - macd_slow) if macd_fast is not None and macd_slow is not None else 0
    avg_volume = sum(volumes[-21:-1]) / max(1, len(volumes[-21:-1]))
    relative_volume = volumes[-1] / avg_volume if avg_volume > 0 else 0

    score, reasons = 0, []
    if ema9 > ema21:
        score += 25; reasons.append("EMA 9 above EMA 21")
    else:
        score -= 25; reasons.append("EMA 9 below EMA 21")
    if closes[-1] > ema9:
        score += 15; reasons.append("Price above EMA 9")
    else:
        score -= 15; reasons.append("Price below EMA 9")
    if 52 <= rsi <= 68:
        score += 20; reasons.append("RSI supports bullish momentum")
    elif rsi < 45:
        score -= 20; reasons.append("RSI shows weak momentum")
    elif rsi > 75:
        score -= 10; reasons.append("RSI is overbought")
    if macd_signal is not None and macd_value > macd_signal:
        score += 20; reasons.append("MACD above signal")
    elif macd_signal is not None:
        score -= 20; reasons.append("MACD below signal")
    if relative_volume >= 1.5:
        score += 20 if closes[-1] >= closes[-2] else -20
        reasons.append("Volume expansion confirms candle direction")

    action = "BUY" if score >= 45 else "SELL" if score <= -45 else "HOLD"
    ranges = [float(c["high"]) - float(c["low"]) for c in candles[-14:]]
    atr_proxy = sum(ranges) / len(ranges) if ranges else 0
    price = float(last["close"])
    return {
        "symbol": symbol, "action": action, "score": max(-100, min(100, score)),
        "confidence": round(min(0.95, abs(score) / 100), 2), "price": price,
        "rsi": round(rsi, 2), "ema9": round(ema9, 2), "ema21": round(ema21, 2),
        "macd": round(macd_value, 4), "relative_volume": round(relative_volume, 2),
        "stop_loss_reference": round(price - atr_proxy * 1.5, 2) if action == "BUY" else round(price + atr_proxy * 1.5, 2),
        "target_reference": round(price + atr_proxy * 2.0, 2) if action == "BUY" else round(price - atr_proxy * 2.0, 2),
        "reasons": reasons, "candle_time": int(last["time"]), "data_age_seconds": age_seconds,
    }


@router.get("/universe")
async def market_universe(refresh: bool = Query(False)):
    universe = await get_nifty50_universe(force_refresh=refresh)
    return {"name": universe["name"], "count": len(universe["symbols"]),
            "symbols": universe["symbols"], "source": universe["source"],
            "cached": universe["cached"]}


@router.get("/daily-suggestions")
async def daily_suggestions(
    timeframe: str = Query("5minute", pattern="^(5minute|15minute|day)$"),
    limit: int = Query(100, ge=30, le=300),
    refresh: bool = Query(False),
):
    cache_key = (timeframe, limit)
    cached = _SCAN_CACHE.get(cache_key)
    if not refresh and cached and time.time() - cached["cached_at"] < _SCAN_CACHE_TTL:
        return {**cached["payload"], "cache_hit": True}

    try:
        status = await cli_status()
        connected = bool(status.get("available") and status.get("authenticated") and status.get("api_ok"))
    except Exception:
        connected = False
    if not connected:
        return {
            "date": datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat(),
            "provider_connected": False, "timeframe": timeframe, "universe": "NIFTY50",
            "universe_count": 50, "scanned": 0, "data_available": 0, "suggestions": [],
            "message": "Kite CLI is not authenticated or the market-data API is unavailable. No demo prices are used.",
            "paper_trading": True, "live_execution_enabled": False,
        }

    universe = await get_nifty50_universe()
    symbols = universe["symbols"]
    semaphore = asyncio.Semaphore(_REFRESH_CONCURRENCY)
    refresh_results = await asyncio.gather(
        *[_refresh_symbol(symbol, timeframe, semaphore) for symbol in symbols]
    )
    refresh_ok = sum(1 for item in refresh_results if item["candles_received"] > 0)

    rows_by_symbol = {}
    with get_connection() as con:
        for symbol in symbols:
            rows = con.execute(
                "SELECT time, open, high, low, close, volume FROM candles "
                "WHERE symbol=? AND timeframe=? ORDER BY time DESC LIMIT ?",
                (f"NSE:{symbol}", timeframe, limit),
            ).fetchall()
            if not rows:
                rows = con.execute(
                    "SELECT time, open, high, low, close, volume FROM candles "
                    "WHERE symbol=? AND timeframe=? ORDER BY time DESC LIMIT ?",
                    (symbol, timeframe, limit),
                ).fetchall()
            if rows:
                rows_by_symbol[symbol] = [dict(row) for row in reversed(rows)]

    now_local = datetime.now(ZoneInfo("Asia/Kolkata"))
    now_epoch = int(now_local.timestamp())
    suggestions = []
    data_available = 0
    for symbol in symbols:
        candles = rows_by_symbol.get(symbol, [])
        if candles:
            last_age = max(0, now_epoch - int(candles[-1]["time"]))
            max_age = 7 * 86400 if timeframe == "day" else 24 * 3600
            if last_age <= max_age:
                data_available += 1
        scored = _score_symbol(symbol, candles, timeframe, now_local, now_epoch)
        if scored:
            suggestions.append(scored)

    suggestions.sort(key=lambda x: (x["action"] != "BUY",
                                    -x["score"] if x["action"] == "BUY" else x["score"]))
    payload = {
        "date": now_local.date().isoformat(), "provider_connected": True,
        "timeframe": timeframe, "universe": "NIFTY50", "universe_count": len(symbols),
        "scanned": len(suggestions), "data_available": data_available,
        "history_refresh_success": refresh_ok, "history_refresh_attempted": len(symbols),
        "refresh_errors": [item for item in refresh_results if item["error"]][:10],
        "suggestions": suggestions,
        "universe_note": "Official NIFTY 50 constituents; refreshed from NSE Indices. Only fresh Kite CLI candles are scored.",
        "method": "Deterministic EMA, RSI, MACD and relative-volume scoring. Not an AI prediction.",
        "paper_trading": True, "live_execution_enabled": False,
    }
    _SCAN_CACHE[cache_key] = {"cached_at": time.time(), "payload": payload}
    return {**payload, "cache_hit": False}
