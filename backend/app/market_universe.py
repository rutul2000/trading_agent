"""Official NSE-listed equity universe loader (EQ series)."""
from __future__ import annotations
import csv
import io
import time
from typing import Any
import httpx
from fastapi import HTTPException

NSE_EQUITY_CSV_URL = "https://archives.nseindia.com/content/equities/EQUITY_L.csv"
_CACHE_TTL_SECONDS = 12 * 60 * 60
_cache: dict[str, Any] = {"expires_at": 0.0, "symbols": []}

async def get_nse_equity_universe(force_refresh: bool = False) -> dict[str, Any]:
    """Load current NSE EQ-series symbols. Never silently fall back to stale/hardcoded data."""
    now = time.time()
    if not force_refresh and _cache["symbols"] and now < _cache["expires_at"]:
        return {"name": "ALL_NSE_EQ", "symbols": list(_cache["symbols"]), "source": NSE_EQUITY_CSV_URL, "cached": True}
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
        "Accept": "text/csv,text/plain,*/*", "Referer": "https://www.nseindia.com/",
    }
    try:
        async with httpx.AsyncClient(timeout=30, follow_redirects=True, headers=headers) as client:
            response = await client.get(NSE_EQUITY_CSV_URL)
            response.raise_for_status()
        reader = csv.DictReader(io.StringIO(response.text.lstrip("\ufeff")))
        symbols: list[str] = []
        for row in reader:
            normalized = {(key or "").strip().upper(): (value or "").strip() for key, value in row.items()}
            symbol = normalized.get("SYMBOL", "").upper()
            series = normalized.get("SERIES", "EQ").upper()
            if symbol and series == "EQ" and symbol not in symbols:
                symbols.append(symbol)
        if len(symbols) < 500:
            raise ValueError(f"Unexpectedly small NSE EQ universe: {len(symbols)} symbols")
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Could not refresh official NSE EQ list: {type(exc).__name__}. Retry later.")
    symbols.sort()
    _cache["symbols"], _cache["expires_at"] = symbols, now + _CACHE_TTL_SECONDS
    return {"name": "ALL_NSE_EQ", "symbols": list(symbols), "source": NSE_EQUITY_CSV_URL, "cached": False}
