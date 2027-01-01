from __future__ import annotations

import threading
import time

import pytest

from app.data.kite_cli_ingestion import KiteCliIngestionManager


def test_parse_tick_line_accepts_valid_jsonl_tick():
    tick = KiteCliIngestionManager._parse_tick_line(
        b'{"last_price": 123.45, "volume": 100, "instrument_token": 42}\n'
    )
    assert tick is not None
    assert tick["_parsed_price"] == 123.45
    assert tick["_parsed_volume"] == 100


@pytest.mark.parametrize(
    "line",
    [
        b"",
        b"not-json\n",
        b"[]\n",
        b'{"last_price": 0, "volume": 1}\n',
        b'{"last_price": 10, "volume": -1}\n',
        b'{"last_price": "bad", "volume": 1}\n',
    ],
)
def test_parse_tick_line_ignores_malformed_or_invalid_ticks(line):
    assert KiteCliIngestionManager._parse_tick_line(line) is None


def test_start_rejects_unqualified_or_unsupported_symbols():
    manager = KiteCliIngestionManager()
    with pytest.raises(ValueError, match="exchange-qualified"):
        manager.start(["RELIANCE"])


def test_start_rejects_more_than_twenty_symbols():
    manager = KiteCliIngestionManager()
    symbols = [f"NSE:STOCK{i}" for i in range(21)]
    with pytest.raises(ValueError, match="20"):
        manager.start(symbols)


def test_empty_start_stops_all_managed_streams():
    manager = KiteCliIngestionManager()
    stopped = threading.Event()

    def fake_worker(symbol, stop_event):
        stop_event.wait(timeout=2)
        stopped.set()
        with manager._lock:
            state = manager._workers.get(symbol)
            if state and manager._stop_events.get(symbol) is stop_event:
                state["running"] = False
                state["status"] = "stopped"

    manager._run_symbol = fake_worker
    manager.start(["NSE:INFY"])
    result = manager.start([])
    assert result["stop_requested"] == ["NSE:INFY"]
    assert stopped.wait(timeout=1)
    assert result["symbols"][0]["symbol"] == "NSE:INFY"


def test_repeated_start_does_not_create_duplicate_worker():
    manager = KiteCliIngestionManager()
    entered = threading.Event()
    release = threading.Event()
    calls = []

    def fake_worker(symbol, stop_event):
        calls.append(symbol)
        entered.set()
        release.wait(timeout=2)
        with manager._lock:
            state = manager._workers.get(symbol)
            if state and manager._stop_events.get(symbol) is stop_event:
                state["running"] = False
                state["status"] = "stopped"

    manager._run_symbol = fake_worker
    first = manager.start(["NSE:INFY"])
    assert entered.wait(timeout=1)
    second = manager.start(["NSE:INFY"])
    assert first["started"] == ["NSE:INFY"]
    assert second["started"] == []
    assert second["already_running"] == ["NSE:INFY"]
    assert calls == ["NSE:INFY"]
    release.set()
    manager.stop()
