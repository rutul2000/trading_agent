"""Official NSE equity and index constituent universe loaders."""
from __future__ import annotations

import csv
import io
import time
from typing import Any

import httpx
from fastapi import HTTPException

NSE_EQUITY_CSV_URL = "https://archives.nseindia.com/content/equities/EQUITY_L.csv"
FNO_CSV_URL = "https://nsearchives.nseindia.com/content/fo/fo_mktlots.csv"
INDEX_CSV_URLS = {
    "NIFTY50": "https://nsearchives.nseindia.com/content/indices/ind_nifty50list.csv",
    "NIFTY100": "https://nsearchives.nseindia.com/content/indices/ind_nifty100list.csv",
    "NIFTY500": "https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv",
}
_CACHE_TTL_SECONDS = 12 * 60 * 60
_cache: dict[str, Any] = {}


async def _download_symbols(url: str, minimum: int, expected: int | None = None) -> list[str]:
    """Download and validate an NSE CSV without assuming a frozen index size."""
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
        if not reader.fieldnames:
            raise ValueError("NSE CSV is empty or has no header")
        columns = {(column or "").strip().upper() for column in reader.fieldnames}
        if "SYMBOL" not in columns:
            raise ValueError(f"NSE CSV is missing SYMBOL column; received headers: {', '.join(reader.fieldnames)}")

        symbols: set[str] = set()
        for row in reader:
            normalized = {(key or "").strip().upper(): (value or "").strip() for key, value in row.items()}
            symbol = normalized.get("SYMBOL", "").upper()
            # Index constituent files normally include SERIES. If absent, the
            # index membership itself is the equity filter; do not drop rows.
            series = normalized.get("SERIES", "EQ").upper()
            if symbol and series == "EQ":
                symbols.add(symbol)

        if len(symbols) < minimum:
            expected_text = f" (expected approximately {expected})" if expected is not None else ""
            raise ValueError(
                f"NSE CSV contained only {len(symbols)} valid EQ symbols; "
                f"minimum required is {minimum}{expected_text}"
            )
        return sorted(symbols)
    except HTTPException:
        raise
    except (httpx.HTTPError, OSError, csv.Error) as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Could not download official NSE universe: {type(exc).__name__}: {str(exc)[:180]}",
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Official NSE universe validation failed: {str(exc)[:240]}",
        ) from exc


async def get_market_universe(preset: str = "ALL", force_refresh: bool = False) -> dict[str, Any]:
    """Resolve a supported scanner preset to official NSE EQ symbols."""
    key = preset.strip().upper()
    if key == "ALL":
        url, minimum, expected, name = NSE_EQUITY_CSV_URL, 500, None, "ALL_NSE_EQ"
    elif key in INDEX_CSV_URLS:
        url = INDEX_CSV_URLS[key]
        minimum = 45 if key == "NIFTY50" else 90 if key == "NIFTY100" else 450
        expected = 50 if key == "NIFTY50" else 100 if key == "NIFTY100" else 500
        name = key
    elif key == "TRENDING":
        url, minimum, expected, name = INDEX_CSV_URLS["NIFTY500"], 450, 500, "TRENDING_NIFTY500"
    else:
        raise HTTPException(status_code=400, detail="Unsupported universe. Use NIFTY50, NIFTY100, NIFTY500, TRENDING, FNO or ALL.")

    now = time.time()
    cached = _cache.get(key)
    if not force_refresh and cached and now < cached["expires_at"]:
        return {**cached["payload"], "cached": True}

    try:
        symbols = await _download_symbols(url, minimum, expected)
    except HTTPException as exc:
        # A stale last-known-good list is safer than replacing it with an
        # unrelated universe. Never use another preset as a silent fallback.
        if cached:
            age = max(0, int(now - cached["fetched_at"]))
            return {
                **cached["payload"],
                "cached": True,
                "stale": True,
                "cache_age_seconds": age,
                "warning": str(exc.detail),
            }
        raise

    warning = None
    if expected is not None and len(symbols) != expected:
        warning = f"Official constituent count is {len(symbols)}; reference count is {expected}. Using the validated official file."
    payload = {
        "name": name,
        "symbols": symbols,
        "source": url,
        "cached": False,
        "stale": False,
        "expected_count": expected,
        "actual_count": len(symbols),
        "warning": warning,
    }
    _cache[key] = {
        "expires_at": now + _CACHE_TTL_SECONDS,
        "fetched_at": now,
        "payload": payload,
    }
    return payload


async def get_nse_equity_universe(force_refresh: bool = False) -> dict[str, Any]:
    """Backward-compatible alias for the complete NSE EQ universe."""
    return await get_market_universe("ALL", force_refresh)
