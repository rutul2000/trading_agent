""""Managed, read-only multi-symbol Kite CLI tick ingestion."""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import threading
import time
from datetime import datetime
from typing import Any

logger = logging.getLogger(__name__)


class KiteCliIngestionManager:
    MAX_SYMBOLS = 20
    STOP_TIMEOUT_SECONDS = 5

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._workers: dict[str, dict[str, Any]] = {}
        self._stop_events: dict[str, threading.Event] = {}

    @staticmethod
    def _binary() -> str:
        return os.getenv("KITE_CLI_PATH", "kite")

    @staticmethod
    def _valid_symbol(symbol: str) -> bool:
        return bool(re.fullmatch(r"(NSE|BSE):[A-Z0-9&_-]{1,40}", symbol))

    @staticmethod
    def _parse_tick_line(line: bytes) -> dict[str, Any] | None:
        """Return a minimally valid tick; malformed/non-tick JSONL is ignored."""
        try:
            tick = json.loads(line.decode("utf-8", errors="replace"))
            if not isinstance(tick, dict):
                return None
            price = float(tick.get("last_price") or 0)
            volume = int(tick.get("volume") or 0)
            if price <= 0 or volume < 0:
                return None
            tick["_parsed_price"] = price
            tick["_parsed_volume"] = volume
            return tick
        except (UnicodeError, json.JSONDecodeError, TypeError, ValueError, OverflowError):
            return None

    def start(self, symbols: list[str]) -> dict:
        normalized = list(dict.fromkeys(str(s).strip().upper() for s in symbols))
        if len(normalized) > self.MAX_SYMBOLS:
            raise ValueError(f"Supply no more than {self.MAX_SYMBOLS} unique symbols.")
        if not normalized:
            return self.stop()
        invalid = [s for s in normalized if not self._valid_symbol(s)]
        if invalid:
            raise ValueError("Only exchange-qualified NSE/BSE equity symbols are supported.")

        started: list[str] = []
        with self._lock:
            for existing in list(self._workers):
                if existing not in normalized:
                    self._request_stop_locked(existing)

            for symbol in normalized:
                current = self._workers.get(symbol)
                thread = current.get("thread") if current else None
                event = self._stop_events.get(symbol)
                # A stopping worker must finish before a replacement is created.
                if current and current.get("running") and not (event and event.is_set()):
                    continue
                if thread and thread.is_alive():
                    continue
                stop_event = threading.Event()
                state = {
                    "symbol": symbol, "running": True, "status": "starting",
                    "started_at": datetime.now().astimezone().isoformat(),
                    "last_tick_at": None, "last_error": None, "ticks_received": 0,
                }
                self._stop_events[symbol] = stop_event
                self._workers[symbol] = state
                worker = threading.Thread(
                    target=self._run_symbol, args=(symbol, stop_event), daemon=True,
                    name=f"kite-cli-ingest-{symbol.replace(':', '-')}",
                )
                state["thread"] = worker
                worker.start()
                started.append(symbol)

        return {
            "started": started,
            "already_running": [s for s in normalized if s not in started],
            "symbols": self.status()["symbols"],
        }

    def _request_stop_locked(self, symbol: str) -> None:
        event = self._stop_events.get(symbol)
        if event:
            event.set()
        state = self._workers.get(symbol)
        proc = state.get("process") if state else None
        if proc and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                logger.debug("Process already exited for %s", symbol)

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
                if state and self._stop_events.get(symbol) is stop_event:
                    state["process"] = proc
                    if not stop_event.is_set():
                        state["status"] = "streaming"
            if stop_event.is_set() and proc.poll() is None:
                proc.terminate()

            while not stop_event.is_set() and proc.stdout:
                line = proc.stdout.readline()
                if not line:
                    if proc.poll() is not None:
                        break
                    continue
                tick = self._parse_tick_line(line)
                if tick is None:
                    continue
                epoch = tick.get("exchange_time") or tick.get("last_trade_time")
                stamp = (
                    datetime.fromtimestamp(float(epoch)).astimezone()
                    if epoch else datetime.now().astimezone()
                )
                from .manager import data_manager
                data_manager._handle_tick({
                    "symbol": symbol,
                    "token": int(tick.get("instrument_token") or 0),
                    "ltp": tick["_parsed_price"],
                    "volume": tick["_parsed_volume"],
                    "timestamp": stamp,
                    "oi": tick.get("oi"),
                })
                with self._lock:
                    state = self._workers.get(symbol)
                    if state and self._stop_events.get(symbol) is stop_event:
                        state["ticks_received"] += 1
                        state["last_tick_at"] = stamp.isoformat()
                        state["status"] = "streaming"

            if not stop_event.is_set():
                raise RuntimeError("Kite CLI tick stream ended unexpectedly.")
        except Exception as exc:
            logger.warning("Kite CLI ingestion stopped for %s: %s", symbol, exc)
            with self._lock:
                state = self._workers.get(symbol)
                if state and self._stop_events.get(symbol) is stop_event:
                    state["last_error"] = str(exc)[:200]
                    state["status"] = "error"
        finally:
            if proc:
                if proc.poll() is None:
                    try:
                        proc.terminate()
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
                    except OSError:
                        logger.debug("Process already exited for %s", symbol)
                if proc.stdout:
                    proc.stdout.close()
            with self._lock:
                state = self._workers.get(symbol)
                if state and self._stop_events.get(symbol) is stop_event:
                    state["running"] = False
                    state.pop("process", None)
                    if state["status"] != "error":
                        state["status"] = "stopped"

    def stop(self, symbols: list[str] | None = None) -> dict:
        with self._lock:
            targets = list(self._workers) if symbols is None else [
                str(s).strip().upper() for s in symbols
            ]
            threads = []
            requested = []
            for symbol in targets:
                if symbol in self._workers:
                    self._request_stop_locked(symbol)
                    requested.append(symbol)
                    thread = self._workers[symbol].get("thread")
                    if thread and thread is not threading.current_thread():
                        threads.append(thread)

        deadline = time.monotonic() + self.STOP_TIMEOUT_SECONDS
        for thread in threads:
            thread.join(timeout=max(0.0, deadline - time.monotonic()))

        return {"stop_requested": requested, "symbols": self.status()["symbols"]}

    def status(self) -> dict:
        with self._lock:
            symbols = [
                {k: v for k, v in state.items() if k not in {"thread", "process"}}
                for state in self._workers.values()
            ]
            return {
                "provider": "zerodha_kite_cli",
                "symbols": symbols,
                "running_count": sum(1 for item in symbols if item["running"]),
                "paper_trading": True,
                "live_execution_enabled": False,
            }


kite_cli_ingestion = KiteCliIngestionManager()
