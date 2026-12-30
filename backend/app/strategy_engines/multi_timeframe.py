"""Independent-timeframe alignment diagnostics for quantitative research.

This module deliberately does not resample one timeframe into another. Each
result must come from its own persisted candle series.
"""
from __future__ import annotations

from typing import Any, Iterable


def summarize_timeframe_alignment(results: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Summarize agreement without treating one timeframe as confirmation."""
    rows = list(results)
    available = [
        row for row in rows
        if row.get("status") == "available" and row.get("analysis")
    ]
    directional = [
        row["analysis"]["ensemble"]["action"]
        for row in available
        if row["analysis"]["ensemble"]["action"] in {"BUY", "SELL"}
    ]
    buy_count = directional.count("BUY")
    sell_count = directional.count("SELL")

    if len(available) < 2:
        state = "insufficient_timeframes"
        action = "HOLD"
        confirmed = False
    elif buy_count and sell_count:
        state = "conflicting"
        action = "HOLD"
        confirmed = False
    elif buy_count >= 2:
        state = "confirmed_bullish"
        action = "BUY"
        confirmed = True
    elif sell_count >= 2:
        state = "confirmed_bearish"
        action = "SELL"
        confirmed = True
    else:
        state = "not_confirmed"
        action = "HOLD"
        confirmed = False

    return {
        "state": state,
        "action": action,
        "confirmed": confirmed,
        "available_timeframe_count": len(available),
        "directional_timeframe_count": len(directional),
        "buy_timeframe_count": buy_count,
        "sell_timeframe_count": sell_count,
        "rule": "At least two independently stored timeframe series must agree directionally; mixed or insufficient evidence remains HOLD.",
    }
