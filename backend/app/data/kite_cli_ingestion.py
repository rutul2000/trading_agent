"""Managed, read-only multi-symbol Kite CLI tick ingestion.

Each configured symbol gets one isolated CLI stream process. The worker feeds
validated ticks into the existing DataManager, which remains the single candle
aggregation/persistence path. No broker write commands are exposed.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import threading
import time
from datetime import datetime
from typing import Any

logger = logging.getLogger(__name__)


class KiteCliIngestionManager:
    MAX_SYMBOLS = 20

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._workers: dict[str, dict[str, Any]] = {}
        self._stop_events: dict[str, threading.Event] = {}

    @staticmethod
    def _binary() -> str:
        return os.getenv("KITE_CLI_PATH", "kite")

    @staticmethod
    def _valid_symbol(symbol: str) -> bool:
        import re
        return bool(re.fullmatch(r"(NSE|BSE):[A-Z0-9&_-]{1,40}", symbol))

    def start(self, symbols: list[str]) -> dict:
        normalized = list(dict.fromkeys(str(s).strip().upper() for s in symbols))
        if not normalized or len(normalized) > self.MAX_SYMBOLS:
            raise ValueError(f"Supply between 1 and {self.MAX_SYMBOLS} unique symbols.")
        invalid = [s for s in normalized if not self._valid_symbol(s)]
        if invalid:
            raise ValueError("Only exchange-qualified NSE/BSE equity symbols are supported.")
        started = []
        with self._lock:
            # Reconcile the managed set to the requested watchlist. Removed
            # symbols are stopped; desired streams are retained without restart.
            for existing in list(self._workers):
                if existing not in normalized:
                    event = self._stop_events.get(existing)
                    if event:
                        event.set()
                    state = self._workers.get(existing)
                    proc = state.get("process") if state else None
                    if proc and proc.poll() is None:
                        proc.terminate()
            for symbol in normalized:
                current = self._workers.get(symbol)
                if current and current.get("running"):
                    continue
                stop_event = threading.Event()
                self._stop_events[symbol] = stop_event
                state = {"symbol": symbol, "running": True, "status": "starting",
                         "started_at": datetime.now().astimezone().isoformat(),
                         "last_tick_at": None, "last_error": None, "ticks_received": 0}
                self._workers[symbol] = state
                thread = threading.Thread(target=self._run_symbol,
                    args=(symbol, stop_event), daemon=True,
                    name=f"kite-cli-ingest-{symbol.replace(':', '-')}")
                state["thread"] = thread
                thread.start()
                started.append(symbol)
        return {"started": started, "already_running": [s for s in normalized if s not in started],
                "symbols": self.status()["symbols"]}

    def _run_symbol(self, symbol: str, stop_event: threading.Event) -> None:
        proc = None
        try:
            proc = subprocess.Popen(
                [self._binary(), "--json", "stream", "ticks", symbol,
                 "--mode", "full", "--limit", "0", "--timeout-seconds", "0"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, shell=False,
            )
            with self._lock:
                state = self._workers.get(symbol)
                if state:
                    state["process"] = proc
                    state["status"] = "streaming"
            while not stop_event.is_set() and proc.stdout:
                line = proc.stdout.readline()
                if not line:
                    if proc.poll() is not None:
                        break
                    continue
                try:
                    tick = json.loads(line.decode("utf-8", errors="replace"))
                    price = float(tick.get("last_price") or 0)
                    volume = int(tick.get("volume") or 0)
                    if price <= 0 or volume < 0:
                        continue
                    epoch = tick.get("exchange_time") or tick.get("last_trade_time")
                    stamp = datetime.fromtimestamp(float(epoch)).astimezone() if epoch else datetime.now().astimezone()
                    from .manager import data_manager
                    data_manager._handle_tick({
                        "symbol": symbol, "token": int(tick.get("instrument_token") or 0),
                        "ltp": price, "volume": volume, "timestamp": stamp,
                        "oi": tick.get("oi"),
                    })
                    with self._lock:
                        state = self._workers.get(symbol)
                        if state:
                            state["ticks_received"] += 1
                            state["last_tick_at"] = stamp.isoformat()
                            state["status"] = "streaming"
                except (json.JSONDecodeError, TypeError, ValueError, OverflowError):
                    continue
            if not stop_event.is_set():
                raise RuntimeError("Kite CLI tick stream ended unexpectedly.")
        except Exception as exc:
            logger.warning("Kite CLI ingestion stopped for %s: %s", symbol, exc)
            with self._lock:
                state = self._workers.get(symbol)
                if state:
                    state["last_error"] = str(exc)[:200]
                    state["status"] = "error"
        finally:
            if proc and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            with self._lock:
                state = self._workers.get(symbol)
                if state:
                    state["running"] = False
                    if state["status"] != "error":
                        state["status"] = "stopped"

    def stop(self, symbols: list[str] | None = None) -> dict:
        with self._lock:
            targets = list(self._workers) if symbols is None else [s.strip().upper() for s in symbols]
            stopped = []
            for symbol in targets:
                event = self._stop_events.get(symbol)
                if event:
                    event.set()
                    state = self._workers.get(symbol)
                    proc = state.get("process") if state else None
                    if proc and proc.poll() is None:
                        proc.terminate()
                    stopped.append(symbol)
        return {"stop_requested": stopped, "symbols": self.status()["symbols"]}

    def status(self) -> dict:
        with self._lock:
            symbols = []
            for symbol, state in self._workers.items():
                symbols.append({k: v for k, v in state.items()
                                if k not in {"thread", "process"}})
            return {"provider": "zerodha_kite_cli", "symbols": symbols,
                    "running_count": sum(1 for x in symbols if x["running"]),
                    "paper_trading": True, "live_execution_enabled": False}


kite_cli_ingestion = KiteCliIngestionManager()
