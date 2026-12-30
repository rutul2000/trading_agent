"""Selectable-universe incremental scanner using read-only Kite CLI history."""
from __future__ import annotations
import asyncio
import time
from datetime import datetime
from zoneinfo import ZoneInfo
from fastapi import APIRouter, Query
from ..db import get_connection
from ..market_universe import get_market_universe
from .kite_cli import cli_status, history

router = APIRouter(prefix="/api/analysis", tags=["daily-suggestions"])
_BATCH_SIZE = 40
_REFRESH_CONCURRENCY = 3
_STATES: dict[tuple[str, str], dict] = {}
_LOCKS: dict[tuple[str, str], asyncio.Lock] = {}


def _ema(values, period):
    if len(values) < period: return None
    alpha = 2.0 / (period + 1)
    value = sum(values[:period]) / period
    for item in values[period:]: value = item * alpha + value * (1 - alpha)
    return value


def _rsi(values, period=14):
    if len(values) <= period: return None
    changes = [values[i] - values[i - 1] for i in range(1, len(values))]
    gains, losses = [max(x, 0) for x in changes], [max(-x, 0) for x in changes]
    avg_gain, avg_loss = sum(gains[:period]) / period, sum(losses[:period]) / period
    for gain, loss in zip(gains[period:], losses[period:]):
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
    return 100.0 if avg_loss == 0 else 100 - 100 / (1 + avg_gain / avg_loss)


def _score(symbol, candles, timeframe, now_local, now_epoch):
    if len(candles) < 30: return None
    closes = [float(c["close"]) for c in candles]
    volumes = [float(c["volume"] or 0) for c in candles]
    last = candles[-1]
    age = max(0, now_epoch - int(last["time"]))
    candle_date = datetime.fromtimestamp(int(last["time"]), ZoneInfo("Asia/Kolkata")).date()
    if age > (7 * 86400 if timeframe == "day" else 24 * 3600) or (timeframe != "day" and candle_date != now_local.date()): return None
    ema9, ema21, rsi = _ema(closes, 9), _ema(closes, 21), _rsi(closes, 14)
    if ema9 is None or ema21 is None or rsi is None: return None
    macd_fast, macd_slow = _ema(closes, 12), _ema(closes, 26)
    macd_series = [(_ema(closes[:i+1], 12) or 0) - (_ema(closes[:i+1], 26) or 0) for i in range(25, len(closes))]
    macd_signal = _ema(macd_series, 9)
    macd = (macd_fast or 0) - (macd_slow or 0)
    avg_volume = sum(volumes[-21:-1]) / max(1, len(volumes[-21:-1]))
    relvol = volumes[-1] / avg_volume if avg_volume else 0
    score, reasons = 0, []
    if ema9 > ema21: score += 25; reasons.append("EMA 9 above EMA 21")
    else: score -= 25; reasons.append("EMA 9 below EMA 21")
    if closes[-1] > ema9: score += 15; reasons.append("Price above EMA 9")
    else: score -= 15; reasons.append("Price below EMA 9")
    if 52 <= rsi <= 68: score += 20; reasons.append("RSI supports bullish momentum")
    elif rsi < 45: score -= 20; reasons.append("RSI shows weak momentum")
    elif rsi > 75: score -= 10; reasons.append("RSI is overbought")
    if macd_signal is not None and macd > macd_signal: score += 20; reasons.append("MACD above signal")
    elif macd_signal is not None: score -= 20; reasons.append("MACD below signal")
    if relvol >= 1.5:
        score += 20 if closes[-1] >= closes[-2] else -20
        reasons.append("Volume expansion confirms candle direction")
    action = "BUY" if score >= 45 else "SELL" if score <= -45 else "HOLD"
    ranges = [float(c["high"]) - float(c["low"]) for c in candles[-14:]]
    atr = sum(ranges) / len(ranges) if ranges else 0
    price = float(last["close"])
    return {"symbol": symbol, "action": action, "score": score, "confidence": round(min(.95, abs(score)/100),2),
            "price": price, "rsi": round(rsi,2), "ema9": round(ema9,2), "ema21": round(ema21,2),
            "macd": round(macd,4), "relative_volume": round(relvol,2),
            "stop_loss_reference": round(price - atr*1.5,2) if action=="BUY" else round(price + atr*1.5,2),
            "target_reference": round(price + atr*2,2) if action=="BUY" else round(price - atr*2,2),
            "reasons": reasons, "candle_time": int(last["time"]), "data_age_seconds": age}


async def _refresh(symbol, timeframe, semaphore):
    async with semaphore:
        try:
            result = await history(symbol=f"NSE:{symbol}", interval=timeframe, days=180 if timeframe=="day" else 10)
            return {"symbol":symbol, "candles_received":len(result.get("candles") or []), "error":None}
        except Exception as exc:
            return {"symbol":symbol, "candles_received":0, "error":str(getattr(exc,"detail",type(exc).__name__))[:180]}


def _new_state(total):
    return {"cursor":0,"total":total,"processed":0,"fresh":set(),"success":0,"suggestions":{},"errors":[]}


def _snapshot(state, timeframe, preset, name, universe_metadata=None):
    rows=list(state["suggestions"].values())
    rows.sort(key=lambda x:(x["action"]!="BUY",-x["score"] if x["action"]=="BUY" else x["score"]))
    trending = sorted(rows, key=lambda x:(x["score"] + min(20, max(0, x["relative_volume"]-1)*5)), reverse=True)
    if preset == "TRENDING":
        rows = trending[:100]
    return {"date":datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat(),"provider_connected":True,
            "timeframe":timeframe,"universe":preset,"universe_name":name,"universe_count":state["total"],
            "scanned":len(state["suggestions"]),"processed":state["processed"],
            "progress_percent":round(100*state["processed"]/max(1,state["total"]),1),
            "scan_complete":state["cursor"]>=state["total"],"batch_size":_BATCH_SIZE,
            "data_available":len(state["fresh"]),"history_refresh_success":state["success"],
            "history_refresh_attempted":state["processed"],
            "buy_count":sum(x["action"]=="BUY" for x in rows),"sell_count":sum(x["action"]=="SELL" for x in rows),
            "hold_count":sum(x["action"]=="HOLD" for x in rows),"suggestions":rows,
            "refresh_errors":state["errors"][-10:],
            "universe_note":f"{name}; processed in bounded batches using fresh Kite CLI historical candles.",
            "universe_source": (universe_metadata or {}).get("source"),
            "universe_stale": bool((universe_metadata or {}).get("stale", False)),
            "universe_warning": (universe_metadata or {}).get("warning"),
            "method":"Deterministic EMA, RSI, MACD and relative-volume scoring; trending ranks momentum and relative volume.",
            "paper_trading":True,"live_execution_enabled":False}


@router.get("/universe")
async def market_universe(preset: str = Query("ALL"), refresh: bool = Query(False)):
    universe=await get_market_universe(preset,force_refresh=refresh)
    return {"name":universe["name"],"count":len(universe["symbols"]),"symbols":universe["symbols"],
            "source":universe["source"],"cached":universe["cached"]}


@router.get("/daily-suggestions")
async def daily_suggestions(
    timeframe: str = Query("5minute",pattern="^(5minute|15minute|day)$"),
    universe: str = Query("NIFTY50",pattern="^(NIFTY50|NIFTY100|NIFTY500|TRENDING|FNO|ALL)$"),
    limit: int = Query(100,ge=30,le=300), refresh: bool = Query(False)):
    try:
        status=await cli_status()
        connected=bool(status.get("available") and status.get("authenticated") and status.get("api_ok"))
    except Exception: connected=False
    if not connected:
        return {"provider_connected":False,"timeframe":timeframe,"universe":universe,"universe_count":0,
                "scanned":0,"processed":0,"suggestions":[],"message":"Kite CLI is not authenticated or market-data API is unavailable.",
                "paper_trading":True,"live_execution_enabled":False}
    selected=await get_market_universe(universe)
    symbols=selected["symbols"]
    key=(universe,timeframe)
    lock=_LOCKS.setdefault(key,asyncio.Lock())
    async with lock:
        state=_STATES.get(key)
        if refresh or state is None or state["total"]!=len(symbols):
            state=_new_state(len(symbols));_STATES[key]=state
        if state["cursor"]<state["total"]:
            batch=symbols[state["cursor"]:state["cursor"]+_BATCH_SIZE]
            semaphore=asyncio.Semaphore(_REFRESH_CONCURRENCY)
            results=await asyncio.gather(*[_refresh(s,timeframe,semaphore) for s in batch])
            state["cursor"]+=len(batch);state["processed"]+=len(batch)
            state["success"]+=sum(1 for r in results if r["candles_received"]>0)
            state["errors"].extend([r for r in results if r["error"]])
            with get_connection() as con:
                by_symbol={}
                for symbol in batch:
                    records=con.execute("SELECT time,open,high,low,close,volume FROM candles WHERE symbol=? AND timeframe=? ORDER BY time DESC LIMIT ?",
                                        (f"NSE:{symbol}",timeframe,limit)).fetchall()
                    if records: by_symbol[symbol]=[dict(r) for r in reversed(records)]
            local,epoch=datetime.now(ZoneInfo("Asia/Kolkata")),int(time.time())
            for symbol in batch:
                candles=by_symbol.get(symbol,[])
                if candles and max(0,epoch-int(candles[-1]["time"])) <= (7*86400 if timeframe=="day" else 24*3600):
                    state["fresh"].add(symbol)
                result=_score(symbol,candles,timeframe,local,epoch)
                if result: state["suggestions"][symbol]=result
        return _snapshot(state,timeframe,universe,selected["name"],selected)
