"""Broker market-data ingestion and cache management."""
from __future__ import annotations

import asyncio
import logging
import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable, Optional

from ..brokers.base import Candle, Quote, Exchange
from ..brokers.factory import broker_factory
from ..db import get_connection
from ..strategy_engines.candle_quality import validate_and_deduplicate_candles, validate_candle_ohlcv

logger = logging.getLogger(__name__)


@dataclass
class TickData:
    symbol: str
    ltp: float
    volume: int
    timestamp: datetime


class DataManager:
    """Normalizes broker ticks, maintains the latest quote cache and stores history."""

    def __init__(self) -> None:
        self._running = False
        self._quote_cache: dict[str, Quote] = {}
        self._subscriptions: set[str] = set()
        self._attached_brokers: set[int] = set()
        self._live_candles: dict[tuple[str, str], dict] = {}
        self._last_cumulative_volume: dict[str, int] = {}
        self.on_tick: Optional[Callable[[TickData], None]] = None

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        for broker in broker_factory.get_all_brokers().values():
            self.attach_broker(broker)
        logger.info("Market data manager started")

    async def stop(self) -> None:
        self._running = False
        for broker in broker_factory.get_all_brokers().values():
            try:
                if broker.is_connected and getattr(broker, "_ws_connected", False):
                    await broker.stop_websocket()
            except Exception:
                logger.exception("Error stopping broker market-data stream")
        self._attached_brokers.clear()
        logger.info("Market data manager stopped")

    def attach_broker(self, broker) -> None:
        """Register this manager with a broker once it has been connected."""
        broker_id = id(broker)
        if broker_id in self._attached_brokers:
            return
        broker.on_tick(self._handle_tick)
        self._attached_brokers.add(broker_id)
        for symbol in tuple(self._subscriptions):
            self._schedule_subscription(broker, symbol)

    def _handle_tick(self, raw: dict) -> None:
        symbol = str(raw.get("symbol") or "")
        if not symbol:
            return
        timestamp = raw.get("timestamp") or datetime.now()
        if not isinstance(timestamp, datetime):
            timestamp = datetime.now()
        previous = self._quote_cache.get(symbol)
        try:
            ltp = float(raw.get("ltp") or raw.get("last_price") or 0)
            raw_volume = raw.get("volume")
            volume = int(raw_volume) if raw_volume is not None else (previous.volume if previous else 0)
            if not math.isfinite(ltp) or ltp <= 0 or volume < 0:
                raise ValueError("invalid tick price or volume")
        except (TypeError, ValueError, OverflowError):
            logger.warning("Rejected malformed tick before quote-cache update for %s", symbol)
            return
        quote = Quote(
            symbol=symbol,
            token=int(raw.get("token") or (previous.token if previous else 0)),
            ltp=ltp,
            open=previous.open if previous else ltp,
            high=max(previous.high, ltp) if previous else ltp,
            low=min(previous.low, ltp) if previous else ltp,
            close=previous.close if previous else ltp,
            volume=volume,
            oi=raw.get("oi"),
            timestamp=timestamp,
        )
        self._quote_cache[symbol] = quote
        self._update_live_candles(symbol, ltp, quote.volume, timestamp)
        if self.on_tick:
            try:
                self.on_tick(TickData(symbol=symbol, ltp=ltp, volume=quote.volume, timestamp=timestamp))
            except Exception:
                logger.exception("Market-data tick callback failed")

    def _update_live_candles(self, symbol: str, price: float, cumulative_volume: int, timestamp: datetime) -> None:
        """Aggregate each incoming tick into local OHLCV bars and persist them."""
        try:
            price = float(price)
            cumulative_volume = int(cumulative_volume)
            if not math.isfinite(price) or price <= 0 or cumulative_volume < 0:
                raise ValueError("invalid tick price or cumulative volume")
        except (TypeError, ValueError, OverflowError):
            logger.warning("Rejected invalid market tick for %s", symbol)
            return
        previous_volume = self._last_cumulative_volume.get(symbol, cumulative_volume)
        volume_delta = max(0, int(cumulative_volume) - int(previous_volume))
        self._last_cumulative_volume[symbol] = int(cumulative_volume)
        epoch = int(timestamp.timestamp())
        intervals = {
            "1minute": 60, "3minute": 180, "5minute": 300, "10minute": 600,
            "15minute": 900, "30minute": 1800, "60minute": 3600, "day": 86400,
        }
        rows = []
        for timeframe, seconds in intervals.items():
            bucket = (epoch // seconds) * seconds
            key = (symbol, timeframe)
            current = self._live_candles.get(key)
            invalid_persisted_time = None
            if current is None:
                with get_connection() as con:
                    row = con.execute(
                        "SELECT time, open, high, low, close, volume FROM candles "
                        "WHERE symbol=? AND timeframe=? ORDER BY time DESC LIMIT 1",
                        (symbol, timeframe),
                    ).fetchone()
                if row:
                    try:
                        current = validate_candle_ohlcv(dict(row))
                    except (TypeError, ValueError, OverflowError):
                        logger.error(
                            "Ignoring malformed persisted candle while initializing live aggregation: %s %s time=%s",
                            symbol, timeframe, row["time"],
                        )
                        # Do not repair or overwrite the bad historical row. Start
                        # a new bar only when the next valid tick advances its bucket.
                        current = None
                        invalid_persisted_time = int(row["time"])
                    else:
                        self._live_candles[key] = current
            if current and bucket < int(current["time"]):
                continue
            if invalid_persisted_time is not None and bucket <= invalid_persisted_time:
                # Never replace a malformed historical row in its own bucket.
                continue
            if not current or bucket > int(current["time"]):
                opening_price = float(current["close"]) if current else price
                candle = {
                    "time": bucket, "open": opening_price,
                    "high": max(opening_price, price), "low": min(opening_price, price),
                    "close": price, "volume": volume_delta,
                }
            else:
                candle = {
                    "time": bucket, "open": float(current["open"]),
                    "high": max(float(current["high"]), price),
                    "low": min(float(current["low"]), price), "close": price,
                    "volume": float(current.get("volume", 0)) + volume_delta,
                }
            try:
                candle = validate_candle_ohlcv(candle)
            except (TypeError, ValueError, OverflowError):
                logger.error("Rejected invalid aggregated candle for %s %s bucket=%s", symbol, timeframe, bucket)
                continue
            self._live_candles[key] = candle
            rows.append((symbol, timeframe, candle["time"], candle["open"], candle["high"],
                         candle["low"], candle["close"], candle["volume"]))
        if rows:
            with get_connection() as con:
                con.executemany(
                    "INSERT OR REPLACE INTO candles "
                    "(symbol, timeframe, time, open, high, low, close, volume) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    rows,
                )

    def subscribe_symbol(self, symbol: str) -> None:
        symbol = symbol.strip().upper()
        if not symbol:
            return
        self._subscriptions.add(symbol)
        for broker in broker_factory.get_all_brokers().values():
            self._schedule_subscription(broker, symbol)

    def unsubscribe_symbol(self, symbol: str) -> None:
        symbol = symbol.strip().upper()
        self._subscriptions.discard(symbol)
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        for broker in broker_factory.get_all_brokers().values():
            exchange = Exchange.NSE
            instrument_symbol = symbol
            if ":" in symbol:
                exchange_name, instrument_symbol = symbol.split(":", 1)
                try:
                    exchange = Exchange(exchange_name.upper())
                except ValueError:
                    continue
            instrument = broker.get_instrument(instrument_symbol, exchange)
            if instrument:
                loop.create_task(broker.unsubscribe([instrument.token]))

    def _schedule_subscription(self, broker, symbol: str) -> None:
        if not broker.is_connected:
            return
        exchange = Exchange.NSE
        instrument_symbol = symbol
        if ":" in symbol:
            exchange_name, instrument_symbol = symbol.split(":", 1)
            try:
                exchange = Exchange(exchange_name.upper())
            except ValueError:
                logger.warning("Unsupported exchange in subscription: %s", exchange_name)
                return
        instrument = broker.get_instrument(instrument_symbol, exchange)
        if not instrument:
            logger.warning("Instrument not found for subscription: %s", symbol)
            return
        try:
            asyncio.get_running_loop().create_task(broker.subscribe([instrument.token], mode="full"))
        except RuntimeError:
            logger.debug("No running event loop; deferred subscription for %s", symbol)

    async def fetch_and_store_history(self, symbol: str, timeframe: str, days: int = 30) -> int:
        """Fetch historical candles from the first connected broker and persist them."""
        brokers = [b for b in broker_factory.get_all_brokers().values() if b.is_connected]
        if not brokers:
            return 0
        end = datetime.now()
        start = end - timedelta(days=max(1, min(int(days), 3650)))
        exchange = Exchange.NSE
        instrument_symbol = symbol.upper()
        if ":" in instrument_symbol:
            exchange_name, instrument_symbol = instrument_symbol.split(":", 1)
            exchange = Exchange(exchange_name)
        candles: list[Candle] = await brokers[0].get_historical_data(
            instrument_symbol, timeframe, start, end, exchange=exchange
        )
        rows = []
        for candle in candles or []:
            candle_time = candle.time
            timestamp = int(candle_time.timestamp()) if isinstance(candle_time, datetime) else int(candle_time)
            rows.append((
                symbol.upper(), timeframe, timestamp,
                float(candle.open), float(candle.high), float(candle.low),
                float(candle.close), float(candle.volume),
            ))
        normalized, ingestion = validate_and_deduplicate_candles([
            {"time": row[2], "open": row[3], "high": row[4], "low": row[5],
             "close": row[6], "volume": row[7]}
            for row in rows
        ])
        rows = [
            (symbol.upper(), timeframe, item["time"], item["open"], item["high"],
             item["low"], item["close"], item["volume"])
            for item in normalized
        ]
        if ingestion["rejected"] or ingestion["duplicates"]:
            logger.warning(
                "Historical candle quality for %s %s: received=%s accepted=%s rejected=%s duplicates=%s",
                symbol, timeframe, ingestion["received"], ingestion["accepted"],
                ingestion["rejected"], ingestion["duplicates"],
            )
        if rows:
            with get_connection() as con:
                con.executemany(
                    "INSERT OR REPLACE INTO candles "
                    "(symbol, timeframe, time, open, high, low, close, volume) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    rows,
                )
        return len(rows)


data_manager = DataManager()
