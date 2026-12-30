from contextlib import contextmanager
from datetime import datetime, timezone

import numpy as np

from app.routes import quantitative
from app.strategy_engines.multi_timeframe import summarize_timeframe_alignment


def analysis(action):
    return {"ensemble": {"action": action}}


def test_multi_timeframe_alignment_requires_two_independent_directional_series():
    result = summarize_timeframe_alignment([
        {"status": "available", "analysis": analysis("BUY")},
        {"status": "available", "analysis": analysis("BUY")},
        {"status": "insufficient_history", "analysis": None},
    ])
    assert result["state"] == "confirmed_bullish"
    assert result["action"] == "BUY"
    assert result["confirmed"] is True


def test_multi_timeframe_alignment_rejects_conflicting_or_single_timeframe():
    conflict = summarize_timeframe_alignment([
        {"status": "available", "analysis": analysis("BUY")},
        {"status": "available", "analysis": analysis("SELL")},
    ])
    single = summarize_timeframe_alignment([
        {"status": "available", "analysis": analysis("BUY")},
        {"status": "stale", "analysis": analysis("BUY")},
    ])
    assert conflict["state"] == "conflicting"
    assert conflict["action"] == "HOLD"
    assert single["state"] == "insufficient_timeframes"
    assert single["confirmed"] is False


def test_stored_multi_timeframe_endpoint_uses_independent_series_and_reports_missing(monkeypatch):
    now = int(datetime.now(timezone.utc).timestamp())
    rows_by_tf = {}
    for tf in ("5minute", "15minute"):
        rows = []
        price = 100.0
        for i in range(100):
            prior = price
            price += 0.2 + np.sin(i / 7) * 0.2
            rows.append({
                "time": now - (100-i) * 300,
                "open": prior, "high": max(prior, price) + 0.3,
                "low": min(prior, price) - 0.3, "close": price,
                "volume": 1000 + i,
            })
        rows_by_tf[tf] = rows

    candle_query_symbols = []

    class Cursor:
        def __init__(self, rows):
            self.rows = rows

        def fetchall(self):
            return self.rows

        def fetchone(self):
            return self.rows[0] if self.rows else None

    class Connection:
        def execute(self, query, params):
            if query.lstrip().upper().startswith("SELECT 1"):
                # The fake database contains qualified NSE rows for these
                # timeframes, and no qualified row for the missing timeframe.
                return Cursor([1] if params[1] in rows_by_tf else [])
            candle_query_symbols.append(params[0])
            rows = list(reversed(rows_by_tf.get(params[1], [])))
            return Cursor(rows[:params[2]])

    @contextmanager
    def fake_connection():
        yield Connection()

    monkeypatch.setattr(quantitative, "get_connection", fake_connection)
    result = quantitative.analyze_stored_multi_timeframe(
        symbol="RELIANCE", timeframes="5minute,15minute,60minute",
        limit=200, max_age_hours=24,
    )
    assert [item["status"] for item in result["timeframes"]] == [
        "available", "available", "insufficient_history"
    ]
    assert result["data_source"] == "independently_persisted_local_candles"
    assert result["live_execution_enabled"] is False
    assert result["alignment"]["available_timeframe_count"] == 2
    assert candle_query_symbols == ["NSE:RELIANCE", "NSE:RELIANCE", "RELIANCE"]
