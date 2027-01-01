"""Read-only adapter for the locally authenticated Zerodha Kite CLI.

Only fixed market-data commands are exposed. No order, GTT, portfolio-write,
or arbitrary command execution is available through this module.
"""
from __future__ import annotations

import asyncio
import json
import subprocess
import logging
import os
import re
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, HTTPException, Query, WebSocket, WebSocketDisconnect

logger = logging.getLogger(__name__)

from ..strategy_engines.candle_quality import validate_and_deduplicate_candles
router = APIRouter(prefix="/api/kite-cli", tags=["kite-cli"])
active_cli_streams: set[str] = set()

_SYMBOL_RE = re.compile(r"^(NSE|BSE|NFO|BFO|CDS|BCD|MCX):([A-Z0-9&_-]{1,40})$")
_ALLOWED_INTERVALS = {"minute", "3minute", "5minute", "10minute", "15minute", "30minute", "60minute", "day"}


def _binary() -> str:
    return os.getenv("KITE_CLI_PATH", "kite")


def _validate_symbol(symbol: str) -> str:
    normalized = symbol.strip().upper()
    if not _SYMBOL_RE.fullmatch(normalized):
        raise HTTPException(400, f"Invalid exchange-qualified symbol: {symbol}")
    return normalized


async def _run_json(*args: str, timeout: int = 20) -> Any:
    """Run a fixed, read-only CLI command in a worker thread.

    asyncio's Windows selector event loop does not implement subprocess
    transports. subprocess.run in a worker thread works with every Windows
    event-loop policy and keeps the FastAPI event loop responsive.
    """
    try:
        proc = await asyncio.to_thread(
            subprocess.run,
            [_binary(), "--json", *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            shell=False,
        )
    except FileNotFoundError:
        raise HTTPException(503, "Kite CLI executable not found. Set KITE_CLI_PATH or add kite.exe to PATH.")
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "Kite CLI command timed out.")
    except OSError as exc:
        logger.warning("Kite CLI process could not start: %s", exc)
        raise HTTPException(503, "Could not start Kite CLI.")

    if proc.returncode != 0:
        # Never return stdout/stderr wholesale: CLI error payloads can contain account context.
        try:
            payload = json.loads(proc.stdout or "{}")
            message = payload.get("error", {}).get("message", "Kite CLI command failed")
        except Exception:
            message = "Kite CLI command failed"
        raise HTTPException(502, str(message)[:240])
    raw = (proc.stdout or "").strip()
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        raise HTTPException(502, "Kite CLI returned an invalid JSON response.")


@router.get("/status")
async def cli_status():
    """Return a redacted health snapshot; never expose the local CLI config or token."""
    data = await _run_json("doctor")
    auth = data.get("auth") or {}
    access = auth.get("access_token") or {}
    return {
        "available": bool(data.get("ok")),
        "version": data.get("version"),
        "authenticated": bool(access.get("present")),
        "api_ok": bool((data.get("api") or {}).get("ok")),
        "config_exists": bool((data.get("config") or {}).get("exists")),
        "provider": "zerodha_kite_cli",
        "paper_trading": True,
        "live_execution_enabled": False,
    }


@router.get("/resolve")
async def resolve_symbol(symbol: str = Query(..., min_length=3, max_length=48)):
    normalized = _validate_symbol(symbol)
    data = await _run_json("market", "resolve", normalized)
    matches = data.get("matches") or []
    if not matches:
        raise HTTPException(404, f"No instrument found for {normalized}")
    item = matches[0]
    return {
        "symbol": normalized,
        "instrument_token": int(item["instrument_token"]),
        "name": item.get("name", ""),
        "exchange": item.get("exchange"),
        "tradingsymbol": item.get("tradingsymbol"),
        "instrument_type": item.get("instrument_type"),
    }


@router.get("/quote")
async def quote(symbols: str = Query("NSE:RELIANCE", min_length=3, max_length=1200)):
    requested = [_validate_symbol(item) for item in symbols.split(",") if item.strip()]
    if not requested or len(requested) > 20:
        raise HTTPException(400, "Supply between 1 and 20 exchange-qualified symbols.")
    data = await _run_json("market", "quote", *requested)
    result = {}
    for symbol in requested:
        item = data.get(symbol)
        if not item:
            continue
        ohlc = item.get("ohlc") or {}
        result[symbol] = {
            "symbol": symbol,
            "instrument_token": item.get("instrument_token"),
            "last_price": item.get("last_price"),
            "net_change": (float(item.get("last_price") or 0) - float(ohlc.get("close") or 0)) if ohlc.get("close") is not None else item.get("net_change"),
            "volume": item.get("volume"),
            "average_price": item.get("average_price"),
            "last_trade_time": item.get("last_trade_time"),
            "timestamp": item.get("timestamp"),
            "open": ohlc.get("open"), "high": ohlc.get("high"),
            "low": ohlc.get("low"), "close": ohlc.get("close"),
            "depth": item.get("depth"),
        }
    return {
        "provider": "zerodha_kite_cli",
        "quotes": result,
        "paper_trading": True,
        "live_execution_enabled": False,
    }


@router.get("/options/chain")
async def options_chain(
    underlying: str = Query(..., min_length=1, max_length=40, pattern=r"^[A-Za-z0-9&_-]+$"),
    strikes: int = Query(10, ge=0, le=25),
):
    """Fetch and normalize a read-only Kite option-chain snapshot."""
    normalized = underlying.strip().upper()
    payload = await _run_json("options", "chain", normalized, "--strikes", str(strikes), timeout=30)
    from ..market_data.kite_options import normalize_kite_option_chain
    try:
        return normalize_kite_option_chain(payload)
    except (TypeError, ValueError, KeyError) as exc:
        logger.warning("Kite option-chain payload rejected: %s", exc)
        raise HTTPException(502, "Kite CLI returned an incomplete or invalid option-chain payload.")


@router.post("/options/snapshots/collect")
async def collect_option_chain_snapshot(
    underlying: str = Query(..., min_length=1, max_length=40, pattern=r"^[A-Za-z0-9&_-]+$"),
    strikes: int = Query(10, ge=0, le=25),
):
    """Fetch one read-only chain snapshot and append it to local snapshot history."""
    normalized = underlying.strip().upper()
    payload = await _run_json("options", "chain", normalized, "--strikes", str(strikes), timeout=30)
    from ..market_data.kite_options import normalize_kite_option_chain
    from ..market_data.option_snapshots import persist_option_chain_snapshot
    try:
        snapshot = normalize_kite_option_chain(payload)
        saved = persist_option_chain_snapshot(snapshot)
    except (TypeError, ValueError, KeyError) as exc:
        logger.warning("Kite option snapshot rejected or not persisted: %s", exc)
        raise HTTPException(502, "Kite CLI returned an incomplete or invalid option-chain snapshot.")
    return {
        "status": "stored",
        "snapshot": saved,
        "window_pcr": snapshot.get("window_pcr"),
        "pcr_scope": snapshot.get("pcr_scope"),
        "warnings": snapshot.get("warnings", []),
        "paper_trading": True,
        "live_execution_enabled": False,
    }


@router.get("/options/snapshots/latest")
def latest_option_snapshot(
    underlying: str = Query(..., min_length=1, max_length=40, pattern=r"^[A-Za-z0-9&_-]+$"),
    expiry: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    max_gap_seconds: int = Query(900, ge=1, le=86400),
    min_abs_change_pct: float = Query(0.0, ge=0, le=100),
):
    """Read the latest stored chain and calculate deltas only from a comparable prior snapshot."""
    from ..market_data.option_snapshots import latest_option_chain_with_oi_changes
    try:
        result = latest_option_chain_with_oi_changes(
            underlying, expiry, max_gap_seconds=max_gap_seconds,
            min_abs_change_pct=min_abs_change_pct,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    if result is None:
        raise HTTPException(404, "No persisted option-chain snapshots found for this underlying/expiry.")
    return result


@router.get("/options/analytics/latest")
def latest_option_analytics(
    underlying: str = Query(..., min_length=1, max_length=40, pattern=r"^[A-Za-z0-9&_-]+$"),
    expiry: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    max_gap_seconds: int = Query(900, ge=1, le=86400),
    risk_free_rate: float = Query(0.06, ge=-0.05, le=0.50),
    dividend_yield: float = Query(0.0, ge=-0.05, le=0.50),
    max_age_seconds: int = Query(120, ge=1, le=3600),
):
    """Calculate model-derived IV/Greeks from the latest persisted option snapshot."""
    from ..market_data.option_snapshots import latest_option_chain_with_oi_changes
    from ..market_data.option_analytics import analyze_option_chain
    try:
        snapshot = latest_option_chain_with_oi_changes(
            underlying, expiry, max_gap_seconds=max_gap_seconds
        )
        if snapshot is None:
            raise HTTPException(404, "No persisted option-chain snapshots found for this underlying/expiry.")
        return analyze_option_chain(
            snapshot, risk_free_rate=risk_free_rate,
            dividend_yield=dividend_yield, max_age_seconds=max_age_seconds,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@router.get("/options/strategy/latest")
def latest_options_strategy(
    underlying: str = Query(..., min_length=1, max_length=40, pattern=r"^[A-Za-z0-9&_-]+$"),
    expiry: str | None = Query(None, pattern=r"^\\d{4}-\\d{2}-\\d{2}$"),
    max_gap_seconds: int = Query(900, ge=1, le=86400),
    max_age_seconds: int = Query(120, ge=1, le=3600),
):
    """Build read-only OptionsEngine context from the latest comparable stored chain."""
    from ..market_data.option_snapshots import latest_option_chain_with_oi_changes
    from ..market_data.options_strategy import build_options_engine_input
    from ..strategy_engines.options import OptionsEngine

    try:
        snapshot = latest_option_chain_with_oi_changes(
            underlying, expiry, max_gap_seconds=max_gap_seconds
        )
        if snapshot is None:
            raise HTTPException(404, "No persisted option-chain snapshots found for this underlying/expiry.")
        engine_input = build_options_engine_input(snapshot, max_age_seconds=max_age_seconds)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

    if not engine_input["chain_fresh"]:
        return {
            "status": "unusable_snapshot",
            "reason": "Latest option-chain snapshot is stale, unverified, or lacks a valid receipt timestamp.",
            "snapshot": {
                "snapshot_id": engine_input["snapshot_id"],
                "underlying": engine_input["underlying"],
                "expiry": engine_input["expiry"],
                "received_at": engine_input["snapshot_received_at"],
                "age_seconds": engine_input["snapshot_age_seconds"],
            },
            "engine": None,
            "engine_input": engine_input,
            "paper_trading": True,
            "live_execution_enabled": False,
        }

    signal = OptionsEngine().analyze(engine_input)
    return {
        "status": "directional_context_only",
        "snapshot": {
            "snapshot_id": engine_input["snapshot_id"],
            "underlying": engine_input["underlying"],
            "expiry": engine_input["expiry"],
            "received_at": engine_input["snapshot_received_at"],
            "age_seconds": engine_input["snapshot_age_seconds"],
        },
        "engine": {
            "score": signal.score,
            "confidence": signal.confidence,
            "data_quality": signal.data_quality,
            "evidence": list(signal.evidence),
            "risks": list(signal.risks),
            "metrics": dict(signal.metrics),
        },
        "engine_input": engine_input,
        "contract_recommendations_enabled": False,
        "paper_trading": True,
        "live_execution_enabled": False,
    }


@router.get("/history")
async def history(
    symbol: str = Query(..., min_length=3, max_length=48),
    interval: str = Query("5minute"),
    days: int = Query(5, ge=1, le=365),
):
    normalized = _validate_symbol(symbol)
    if interval not in _ALLOWED_INTERVALS:
        raise HTTPException(400, "Unsupported candle interval.")
    resolved = await _run_json("market", "resolve", normalized)
    matches = resolved.get("matches") or []
    if not matches:
        raise HTTPException(404, f"No instrument found for {normalized}")
    token = int(matches[0]["instrument_token"])
    end = datetime.now().astimezone()
    start = end - timedelta(days=days)
    data = await _run_json(
        "historical", "candles",
        "--instrument-token", str(token),
        "--interval", interval,
        "--from", start.strftime("%Y-%m-%d %H:%M:%S"),
        "--to", end.strftime("%Y-%m-%d %H:%M:%S"),
        timeout=45,
    )
    rows = data if isinstance(data, list) else data.get("candles", data.get("data", []))
    candles = []
    parse_rejected = 0
    for row in rows or []:
        try:
            if isinstance(row, dict):
                stamp = row.get("date", row.get("time", row.get("timestamp")))
                o, h, l, c, v = row["open"], row["high"], row["low"], row["close"], row.get("volume", 0)
            else:
                stamp, o, h, l, c, v = row[:6]
            if isinstance(stamp, (int, float)):
                epoch = int(stamp)
            else:
                epoch = int(datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).timestamp())
            candles.append({"time": epoch, "open": float(o), "high": float(h),
                            "low": float(l), "close": float(c), "volume": float(v or 0)})
        except (KeyError, TypeError, ValueError, IndexError, OverflowError):
            parse_rejected += 1
            continue
    candles, ingestion = validate_and_deduplicate_candles(candles)
    ingestion["rejected"] += parse_rejected
    ingestion["received"] += parse_rejected
    if candles:
        from ..db import get_connection
        with get_connection() as con:
            con.executemany(
                "INSERT OR REPLACE INTO candles (symbol, timeframe, time, open, high, low, close, volume) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [(normalized, interval if interval != "minute" else "1minute", c["time"], c["open"],
                  c["high"], c["low"], c["close"], c["volume"]) for c in candles],
            )
    return {
        "symbol": normalized, "interval": interval, "candles": candles,
        "provider": "zerodha_kite_cli", "source": "historical_market_data",
        "ingestion": {**ingestion, "stored": len(candles), "write_mode": "upsert_by_symbol_timeframe_timestamp"},
        "paper_trading": True, "live_execution_enabled": False,
    }


@router.websocket("/ws")
async def cli_tick_stream(websocket: WebSocket, symbol: str = "NSE:RELIANCE"):
    """One read-only CLI tick stream per browser connection."""
    try:
        normalized = _validate_symbol(symbol)
    except HTTPException:
        await websocket.close(code=1008)
        return
    await websocket.accept()
    proc = None
    stderr_task = None
    try:
        proc = await asyncio.to_thread(
            subprocess.Popen,
            [_binary(), "--json", "stream", "ticks", normalized,
             "--mode", "full", "--limit", "0", "--timeout-seconds", "0"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
        )
        async def drain_stderr():
            if proc and proc.stderr:
                while await asyncio.to_thread(proc.stderr.readline):
                    pass
        stderr_task = asyncio.create_task(drain_stderr())
        active_cli_streams.add(normalized)
        await websocket.send_json({"type": "provider", "provider": "zerodha_kite_cli", "symbol": normalized})
        while proc.stdout:
            line = await asyncio.to_thread(proc.stdout.readline)
            if not line:
                break
            try:
                tick = json.loads(line.decode("utf-8", errors="replace"))
                epoch = tick.get("exchange_time") or tick.get("last_trade_time")
                tick_datetime = datetime.fromtimestamp(float(epoch)).astimezone() if epoch else datetime.now().astimezone()
                timestamp = tick_datetime.isoformat()
                # Feed the same live cache/candle store used by existing analysis endpoints.
                from ..data.manager import data_manager
                data_manager._handle_tick({
                    "symbol": normalized,
                    "token": int(tick.get("instrument_token") or 0),
                    "ltp": float(tick.get("last_price") or 0),
                    "volume": int(tick.get("volume") or 0),
                    "timestamp": tick_datetime,
                    "oi": tick.get("oi"),
                })
                await websocket.send_json({
                    "type": "tick",
                    "data": {
                        "symbol": normalized,
                        "price": float(tick.get("last_price") or 0),
                        "volume": int(tick.get("volume") or 0),
                        "timestamp": timestamp,
                        "depth": tick.get("depth"),
                    },
                })
            except (json.JSONDecodeError, TypeError, ValueError):
                continue
    except WebSocketDisconnect:
        pass
    except FileNotFoundError:
        try:
            await websocket.send_json({"type": "error", "message": "Kite CLI executable not found."})
        except Exception:
            pass
    except Exception:
        logger.exception("Kite CLI tick stream failed")
    finally:
        active_cli_streams.discard(normalized)
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                await asyncio.to_thread(proc.wait, timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                await asyncio.to_thread(proc.wait)
        if stderr_task:
            stderr_task.cancel()
        try:
            await websocket.close()
        except Exception:
            pass
