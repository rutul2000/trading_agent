from contextlib import contextmanager
from datetime import datetime, timedelta
import sqlite3
from zoneinfo import ZoneInfo

import pytest

from app.strategy_engines import unified_equity_data as stored


IST = ZoneInfo("Asia/Kolkata")


def make_database(days=2, bars_per_day=75):
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("""
        CREATE TABLE candles (
            symbol TEXT, timeframe TEXT, time INTEGER,
            open REAL, high REAL, low REAL, close REAL, volume REAL,
            PRIMARY KEY(symbol, timeframe, time)
        )
    """)
    start_date = datetime(2026, 12, 30, 9, 15, tzinfo=IST)
    for day_index in range(days):
        day = start_date + timedelta(days=day_index)
        for index in range(bars_per_day):
            stamp = int((day + timedelta(minutes=5 * index)).timestamp())
            price = 100 + day_index * 2 + index * 0.03
            con.execute(
                "INSERT INTO candles VALUES(?,?,?,?,?,?,?,?)",
                ("NSE:RELIANCE", "5minute", stamp, price, price + 0.4,
                 price - 0.3, price + 0.1, 1000 + index),
            )
    con.commit()
    return con


def patch_connection(monkeypatch, con):
    @contextmanager
    def connection():
        yield con
    monkeypatch.setattr(stored, "get_connection", connection)


def test_assembles_unified_equity_from_closed_stored_candles(monkeypatch):
    con = make_database()
    patch_connection(monkeypatch, con)
    last_close = datetime(2026, 12, 31, 15, 31, tzinfo=IST)
    result = stored.assemble_stored_unified_equity(
        symbol="RELIANCE", timeframe="5minute", limit=200,
        max_age_seconds=86400, now_epoch=int(last_close.timestamp()),
    )

    assert result["symbol"] == "RELIANCE"
    assert result["resolved_storage_symbol"] == "NSE:RELIANCE"
    assert result["data_source"] == "local_candles_database"
    assert result["data_validation"]["closed_candles_used"] == 150
    assert result["data_validation"]["synthetic_candles_created"] == 0
    assert result["microstructure_status"] == "available"
    assert result["microstructure"]["previous_session_levels"]["status"] == "available"
    assert result["paper_trading"] is True
    assert result["live_execution_enabled"] is False
    assert result["orders_placed"] is False


def test_excludes_latest_candle_until_its_bar_has_closed(monkeypatch):
    con = make_database()
    patch_connection(monkeypatch, con)
    # The last bar opens at 15:25 and closes at 15:30; query occurs at 15:28.
    request_time = datetime(2026, 12, 31, 15, 28, tzinfo=IST)
    result = stored.assemble_stored_unified_equity(
        symbol="RELIANCE", timeframe="5minute", limit=200,
        max_age_seconds=86400, now_epoch=int(request_time.timestamp()),
    )

    assert result["data_validation"]["closed_candles_used"] == 149
    assert result["data_validation"]["latest_closed_candle_time"] == int(
        datetime(2026, 12, 31, 15, 20, tzinfo=IST).timestamp()
    )


def test_stale_stored_history_forces_hold(monkeypatch):
    con = make_database()
    patch_connection(monkeypatch, con)
    request_time = datetime(2027, 1, 1, 12, 0, tzinfo=IST)
    result = stored.assemble_stored_unified_equity(
        symbol="RELIANCE", timeframe="5minute", limit=200,
        max_age_seconds=300, now_epoch=int(request_time.timestamp()),
    )

    assert result["action"] == "HOLD"
    assert result["data_validation"]["status"] in {"stale", "incomplete"}
    assert result["data_validation"]["synthetic_candles_created"] == 0
    assert any("stale" in risk.lower() for risk in result["risks"])


def test_rejects_insufficient_stored_history(monkeypatch):
    con = make_database(days=1, bars_per_day=40)
    patch_connection(monkeypatch, con)
    request_time = datetime(2026, 12, 31, 15, 31, tzinfo=IST)
    with pytest.raises(ValueError, match="at least 60"):
        stored.assemble_stored_unified_equity(
            symbol="RELIANCE", timeframe="5minute", limit=200,
            max_age_seconds=86400, now_epoch=int(request_time.timestamp()),
        )
