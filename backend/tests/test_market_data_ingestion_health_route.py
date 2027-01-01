from contextlib import contextmanager
from datetime import datetime
import sqlite3
from zoneinfo import ZoneInfo

from fastapi import HTTPException
import pytest

from app.routes import market_data_ingestion as route


IST = ZoneInfo("Asia/Kolkata")


def test_health_endpoint_reports_stored_data_and_managed_stream(monkeypatch):
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("""
        CREATE TABLE candles (
            symbol TEXT, timeframe TEXT, time INTEGER,
            open REAL, high REAL, low REAL, close REAL, volume REAL
        )
    """)
    start = datetime(2027, 1, 1, 9, 15, tzinfo=IST)
    rows = []
    for index in range(80):
        stamp = int(start.timestamp()) + index * 300
        price = 100 + index * 0.1
        rows.append(("NSE:INFY", "5minute", stamp, price, price + 0.2,
                     price - 0.2, price + 0.1, 1000))
    con.executemany("INSERT INTO candles VALUES(?,?,?,?,?,?,?,?)", rows)

    @contextmanager
    def connection():
        yield con

    monkeypatch.setattr(route, "get_connection", connection)
    monkeypatch.setattr(route.kite_cli_ingestion, "status", lambda: {
        "symbols": [{
            "symbol": "NSE:INFY", "status": "streaming", "running": True,
            "ticks_received": 12, "last_tick_at": "2027-01-01T10:00:00+05:30",
            "last_error": None,
        }]
    })
    # Use a deterministic recent request time, without changing stored candles.
    monkeypatch.setattr(route.time, "time", lambda: rows[-1][2] + 600)

    result = route.ingestion_health(
        symbols="infy", timeframe="5minute", limit=100, max_age_hours=1,
    )
    assert result["summary"]["total_symbols"] == 1
    assert result["summary"]["research_ready"] == 1
    assert result["symbols"][0]["symbol"] == "INFY"
    assert result["symbols"][0]["resolved_storage_symbol"] == "NSE:INFY"
    assert result["symbols"][0]["stream"]["status"] == "streaming"
    assert result["symbols"][0]["candles"]["available"] == 80
    assert result["paper_trading"] is True
    assert result["live_execution_enabled"] is False
    assert result["orders_placed"] is False


@pytest.mark.parametrize(
    "kwargs",
    [
        {"symbols": ""},
        {"symbols": ",".join(f"S{i}" for i in range(21))},
        {"symbols": "INFY", "timeframe": "2minute"},
        {"symbols": "INFY", "limit": 0},
        {"symbols": "INFY", "max_age_hours": 0},
    ],
)
def test_health_endpoint_rejects_invalid_parameters(kwargs):
    args = {"symbols": "INFY", "timeframe": "5minute", "limit": 500, "max_age_hours": 1}
    args.update(kwargs)
    with pytest.raises(HTTPException):
        route.ingestion_health(**args)
