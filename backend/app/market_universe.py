"""Official NSE equity and index constituent universe loaders."""
from __future__ import annotations

import csv
import io
import time
from typing import Any

import httpx
from fastapi import HTTPException

NSE_EQUITY_CSV_URL = "https://archives.nseindia.com/content/equities/EQUITY_L.csv"
FNO_CSV_URL = "https://nsearchives.nseindia.com/content/fo/fo_mktlots.csv"\nINDEX_CSV_URLS = {
    "NIFTY50": "https://nsearchives.nseindia.com/content/indices/ind_nifty50list.csv",
    "NIFTY100": "https://nsearchives.nseindia.com/content/indices/ind_nifty100list.csv",
    "NIFTY500": "https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv",
}
_CACHE_TTL_SECONDS = 12 * 60 * 60
_cache: dict[str, Any] = {}


async def _download_symbols(url: str, minimum: int, expected: int | None = None) -> list[str]:
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
        "Accept": "text/csv,text/plain,*/*",
        "Referer": "https://www.nseindia.com/",
    }
    try:
        async with httpx.AsyncClient(timeout=30, follow_redirects=True, headers=headers) as client:
            response = await client.get(url)
            response.raise_for_status()
        reader = csv.DictReader(io.StringIO(response.text.lstrip("\ufeff")))
        symbols: list[str] = []
        for row in reader:
            normalized = {(key or "").strip().upper(): (value or "").strip() for key, value in row.items()}
            symbol = normalized.get("SYMBOL", "").upper()
            series = normalized.get("SERIES", "EQ").upper()
            if symbol and series == "EQ" and symbol not in symbols:
                symbols.append(symbol)
        if len(symbols) < minimum or (expected is not None and len(symbols) != expected):
            raise ValueError(f"Unexpected constituent count: {len(symbols)}")
        return sorted(symbols)
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Could not refresh official NSE universe ({type(exc).__name__}). Retry later.",
        )


async def get_market_universe(preset: str = "ALL", force_refresh: bool = False) -> dict[str, Any]:
    """Resolve a supported scanner preset to official NSE EQ symbols."""
    key = preset.strip().upper()
    if key == "ALL":
        url, minimum, expected, name = NSE_EQUITY_CSV_URL, 500, None, "ALL_NSE_EQ"
    elif key in INDEX_CSV_URLS:
        url = INDEX_CSV_URLS[key]
        minimum = 50 if key == "NIFTY50" else 90 if key == "NIFTY100" else 450
        expected = 50 if key == "NIFTY50" else 100 if key == "NIFTY100" else 500
        name = key
    elif key == "TRENDING":
        # Trending is a ranked NIFTY 500 scan; the scanner returns the strongest
        # momentum/volume candidates after processing the official constituents.
        url, minimum, expected, name = INDEX_CSV_URLS["NIFTY500"], 450, 500, "TRENDING_NIFTY500"
    else:
        raise HTTPException(status_code=400, detail="Unsupported universe. Use NIFTY50, NIFTY100, NIFTY500, TRENDING, FNO or ALL.")

    now = time.time()
    cached = _cache.get(key)
    if not force_refresh and cached and now < cached["expires_at"]:
        return {**cached["payload"], "cached": True}
    symbols = await _download_symbols(url, minimum, expected)
    payload = {"name": name, "symbols": symbols, "source": url, "cached": False}
    _cache[key] = {"expires_at": now + _CACHE_TTL_SECONDS, "payload": payload}
    return payload


async def get_nse_equity_universe(force_refresh: bool = False) -> dict[str, Any]:
    """Backward-compatible alias for the complete NSE EQ universe."""
    return await get_market_universe("ALL", force_refresh)
