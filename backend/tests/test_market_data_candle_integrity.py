from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

import pytest

from app.brokers.base import Candle
from app.data import manager as manager_module
from app.data.manager import DataManager


@pytest.fixture
def candle_db(monkeypatch):
    """Use one isolated SQLite connection for all writes in a test."""
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute(
        """
        CREATE TABLE candles (
            symbol TEXT NOT NULL,
            timeframe TEXT NOT NULL,
            time INTEGER NOT NULL,
            open REAL NOT NULL,
            high REAL NOT NULL,
            low REAL NOT NULL,
            close REAL NOT NULL,
            volume REAL NOT NULL,
            PRIMARY KEY (symbol, timeframe, time)
        )
        """
    )

    @contextmanager
    def get_test_connection():
        yield connection

    monkeypatch.setattr(manager_module, "get_connection", get_test_connection)
    try:
        yield connection
    finally:
        connection.close()


def stored_rows(connection, symbol: str, timeframe: str):
    return connection.execute(
        "SELECT time, open, high, low, close, volume FROM candles "
        "WHERE symbol=? AND timeframe=? ORDER BY time",
        (symbol, timeframe),
    ).fetchall()


@pytest.mark.asyncio
async def test_historical_ingestion_rejects_malformed_ohlc_before_persistence(
    candle_db, monkeypatch
):
    stamp = datetime(2027, 1, 1, 9, 15, tzinfo=timezone.utc)
    broker_candles = [
        Candle("RELIANCE", "day", stamp, 1214.6, 1227.7, 1210.0, 1226.4, 100000),
        # High is below open.
        Candle("RELIANCE", "day", stamp.replace(day=2), 1228.4, 1223.3, 1214.6, 1216.4, 1258202),
        # Low is above close.
        Candle("RELIANCE", "day", stamp.replace(day=3), 1216.4, 1230.8, 1220.4, 1220.8, 1206423),
        # Low is above open.
        Candle("RELIANCE", "day", stamp.replace(day=4), 1214.6, 1227.7, 1225.5, 1226.4, 99582),
    ]

    class FakeBroker:
        is_connected = True

        async def get_historical_data(self, *args, **kwargs):
            return broker_candles

    monkeypatch.setattr(
        manager_module.broker_factory,
        "get_all_brokers",
        lambda: {"fake": FakeBroker()},
    )

    manager = DataManager()
    stored = await manager.fetch_and_store_history("NSE:RELIANCE", "day", days=10)

    rows = stored_rows(candle_db, "NSE:RELIANCE", "day")
    assert stored == 1
    assert len(rows) == 1
    assert rows[0]["open"] == 1214.6
    assert rows[0]["high"] == 1227.7
    assert rows[0]["low"] == 1210.0
    assert rows[0]["close"] == 1226.4


def test_live_tick_aggregation_persists_only_valid_ohlc(candle_db):
    manager = DataManager()
    stamp = datetime(2027, 1, 1, 10, 15, tzinfo=timezone.utc)

    manager._handle_tick({
        "symbol": "NSE:INFY",
        "token": 408065,
        "ltp": 1840.0,
        "volume": 1000,
        "timestamp": stamp,
    })
    manager._handle_tick({
        "symbol": "NSE:INFY",
        "token": 408065,
        "ltp": 1845.0,
        "volume": 1100,
        "timestamp": stamp,
    })

    rows = candle_db.execute(
        "SELECT timeframe, open, high, low, close, volume "
        "FROM candles WHERE symbol=?",
        ("NSE:INFY",),
    ).fetchall()
    assert len(rows) == 8
    for row in rows:
        assert row["high"] >= max(row["open"], row["low"], row["close"])
        assert row["low"] <= min(row["open"], row["high"], row["close"])
        assert row["volume"] >= 0
    assert all(row["open"] == 1840.0 for row in rows)
    assert all(row["high"] == 1845.0 for row in rows)
    assert all(row["low"] == 1840.0 for row in rows)
    assert all(row["close"] == 1845.0 for row in rows)


def test_live_aggregation_does_not_overwrite_malformed_persisted_daily_candle(
    candle_db,
):
    manager = DataManager()
    stamp = datetime(2027, 1, 1, 0, 0, tzinfo=timezone.utc)
    bucket = int(stamp.timestamp())
    candle_db.execute(
        "INSERT INTO candles VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        ("NSE:RELIANCE", "day", bucket, 1214.6, 1227.7, 1225.5, 1226.4, 99582),
    )
    candle_db.commit()

    manager._handle_tick({
        "symbol": "NSE:RELIANCE",
        "token": 738561,
        "ltp": 1228.0,
        "volume": 100000,
        "timestamp": datetime(2027, 1, 1, 10, 0, tzinfo=timezone.utc),
    })

    row = stored_rows(candle_db, "NSE:RELIANCE", "day")
    assert len(row) == 1
    assert row[0]["open"] == 1214.6
    assert row[0]["high"] == 1227.7
    assert row[0]["low"] == 1225.5
    assert row[0]["close"] == 1226.4


def test_malformed_live_tick_does_not_write_any_candles(candle_db):
    manager = DataManager()

    manager._handle_tick({
        "symbol": "NSE:TCS",
        "token": 295321,
        "ltp": 0,
        "volume": 1000,
        "timestamp": datetime(2027, 1, 1, 10, 15, tzinfo=timezone.utc),
    })

    rows = candle_db.execute(
        "SELECT COUNT(*) AS count FROM candles WHERE symbol=?",
        ("NSE:TCS",),
    ).fetchone()
    assert rows["count"] == 0
    assert "NSE:TCS" not in manager._quote_cache
