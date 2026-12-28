"""Official NIFTY 50 constituent loader.

The constituent universe is downloaded from the NSE Indices archive and cached
in-process. No ticker list is hardcoded, so index rebalances are reflected after
the cache expires.
"""
from __future__ import annotations

import csv
import io
import time
from typing import Any

import httpx
from fastapi import HTTPException

NIFTY50_CSV_URL = "https://nsearchives.nseindia.com/content/indices/ind_nifty50list.csv"
_CACHE_TTL_SECONDS = 12 * 60 * 60
_cache: dict[str, Any] = {"expires_at": 0.0, "symbols": []}


async def get_nifty50_universe(force_refresh: bool = False) -> dict[str, Any]:
    now = time.time()
    if not force_refresh and _cache["symbols"] and now < _cache["expires_at"]:
        return {
            "name": "NIFTY50",
            "symbols": list(_cache["symbols"]),
            "source": NIFTY50_CSV_URL,
            "cached": True,
        }

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
        "Accept": "text/csv,text/plain,*/*",
        "Referer": "https://www.niftyindices.com/",
    }
    try:
        async with httpx.AsyncClient(timeout=20, follow_redirects=True, headers=headers) as client:
            response = await client.get(NIFTY50_CSV_URL)
            response.raise_for_status()
        reader = csv.DictReader(io.StringIO(response.text.lstrip("\ufeff")))
        symbols = []
        for row in reader:
            symbol = (row.get("Symbol") or row.get("symbol") or "").strip().upper()
            series = (row.get("Series") or row.get("series") or "EQ").strip().upper()
            if symbol and series == "EQ" and symbol not in symbols:
                symbols.append(symbol)
        if len(symbols) != 50:
            raise ValueError(f"Expected 50 NIFTY constituents, received {len(symbols)}")
    except Exception as exc:
        # Never silently fall back to a stale or hardcoded constituent list.
        raise HTTPException(
            status_code=503,
            detail=f"Could not refresh the official NIFTY 50 constituent list: {type(exc).__name__}. Retry later.",
        )

    _cache["symbols"] = symbols
    _cache["expires_at"] = now + _CACHE_TTL_SECONDS
    return {
        "name": "NIFTY50",
        "symbols": list(symbols),
        "source": NIFTY50_CSV_URL,
        "cached": False,
    }
