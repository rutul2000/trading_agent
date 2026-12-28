"""Daily, rules-based stock shortlist built from locally stored live market candles.

This endpoint never places orders. It only scores symbols for review in the dashboard.
"""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from fastapi import APIRouter, Query
from ..db import get_connection
from ..data.manager import data_manager
from ..brokers.factory import broker_factory, BrokerType
from .kite_cli import active_cli_streams

router = APIRouter(prefix="/api/analysis", tags=["daily-suggestions"])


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
    gains, losses = [], []
    for i in range(1, len(values)):
        change = values[i] - values[i - 1]
        gains.append(max(change, 0))
        losses.append(max(-change, 0))
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for gain, loss in zip(gains[period:], losses[period:]):
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
    if avg_loss == 0:
        return 100.0
    return 100 - (100 / (1 + avg_gain / avg_loss))


@router.get("/daily-suggestions")
def daily_suggestions(
    timeframe: str = Query("5minute", pattern="^(5minute|15minute|day)$"),
    limit: int = Query(100, ge=30, le=300),
):
    broker = broker_factory.get_broker(BrokerType.ZERODHA)
    connected = bool(broker and broker.is_connected) or bool(active_cli_streams)
    live_symbols = set(data_manager._quote_cache.keys()) | set(active_cli_streams)
    if not connected:
        return {
            "date": datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat(),
            "provider_connected": False, "timeframe": timeframe,
            "scanned": 0, "suggestions": [],
            "message": "Connect the market-data provider and add NSE stocks to the live watchlist. No demo prices are used for recommendations.",
            "paper_trading": True, "live_execution_enabled": False,
        }

    rows_by_symbol = {}
    with get_connection() as con:
        for live_symbol in sorted(live_symbols):
            symbol = live_symbol.split(":", 1)[-1]
            rows = con.execute(
                "SELECT time, open, high, low, close, volume FROM candles "
                "WHERE symbol=? AND timeframe=? ORDER BY time DESC LIMIT ?",
                (live_symbol, timeframe, limit),
            ).fetchall()
            if not rows and live_symbol != symbol and live_symbol not in active_cli_streams:
                rows = con.execute(
                    "SELECT time, open, high, low, close, volume FROM candles "
                    "WHERE symbol=? AND timeframe=? ORDER BY time DESC LIMIT ?",
                    (symbol, timeframe, limit),
                ).fetchall()
            if rows:
                rows_by_symbol[symbol] = [dict(r) for r in reversed(rows)]

    suggestions = []
    now_local = datetime.now(ZoneInfo("Asia/Kolkata"))
    now_epoch = int(now_local.timestamp())
    for symbol, candles in rows_by_symbol.items():
        if len(candles) < 30:
            continue
        closes = [float(c["close"]) for c in candles]
        volumes = [float(c["volume"] or 0) for c in candles]
        last = candles[-1]
        age_seconds = max(0, now_epoch - int(last["time"]))
        # Reject stale or synthetic seed candles rather than presenting them as today's signals.
        max_age = 7 * 86400 if timeframe == "day" else 24 * 3600
        candle_local_date = datetime.fromtimestamp(int(last["time"]), ZoneInfo("Asia/Kolkata")).date()
        if age_seconds > max_age or (timeframe != "day" and candle_local_date != now_local.date()):
            continue
        ema9, ema21 = _ema(closes, 9), _ema(closes, 21)
        rsi = _rsi(closes, 14)
        if ema9 is None or ema21 is None or rsi is None:
            continue
        macd_fast, macd_slow = _ema(closes, 12), _ema(closes, 26)
        macd_signal = _ema([(_ema(closes[:i + 1], 12) or 0) - (_ema(closes[:i + 1], 26) or 0)
                            for i in range(25, len(closes))], 9)
        macd_value = (macd_fast - macd_slow) if macd_fast is not None and macd_slow is not None else 0
        avg_volume = sum(volumes[-21:-1]) / max(1, len(volumes[-21:-1]))
        relative_volume = (volumes[-1] / avg_volume) if avg_volume > 0 else 0
        score = 0
        reasons = []
        if ema9 > ema21:
            score += 25; reasons.append("EMA 9 above EMA 21")
        else:
            score -= 25; reasons.append("EMA 9 below EMA 21")
        if closes[-1] > ema9:
            score += 15; reasons.append("price above EMA 9")
        else:
            score -= 15; reasons.append("price below EMA 9")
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
            reasons.append("volume expansion confirms current candle direction")
        action = "BUY" if score >= 45 else "SELL" if score <= -45 else "HOLD"
        recent_ranges = [float(c["high"]) - float(c["low"]) for c in candles[-14:]]
        atr_proxy = sum(recent_ranges) / len(recent_ranges) if recent_ranges else 0
        price = float(last["close"])
        suggestions.append({
            "symbol": symbol, "action": action, "score": max(-100, min(100, score)),
            "confidence": round(min(0.95, abs(score) / 100), 2),
            "price": price, "rsi": round(rsi, 2), "ema9": round(ema9, 2),
            "ema21": round(ema21, 2), "macd": round(macd_value, 4),
            "relative_volume": round(relative_volume, 2),
            "stop_loss_reference": round(price - atr_proxy * 1.5, 2) if action == "BUY" else round(price + atr_proxy * 1.5, 2),
            "target_reference": round(price + atr_proxy * 2.0, 2) if action == "BUY" else round(price - atr_proxy * 2.0, 2),
            "reasons": reasons, "candle_time": int(last["time"]),
            "data_age_seconds": age_seconds,
        })
    suggestions.sort(key=lambda x: (x["action"] != "BUY", -x["score"] if x["action"] == "BUY" else x["score"]))
    return {
        "date": datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat(),
        "provider_connected": connected, "timeframe": timeframe,
        "scanned": len(suggestions), "suggestions": suggestions,
        "universe_note": "Scans only symbols with recent candles in your live watchlist; it is not a full NSE-market scan.",
        "method": "Deterministic EMA, RSI, MACD and relative-volume scoring. Not an AI prediction.",
        "paper_trading": True, "live_execution_enabled": False,
    }
