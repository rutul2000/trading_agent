import asyncio

import pytest
from fastapi import HTTPException

from app import market_universe


def test_nifty500_accepts_validated_official_count_below_reference(monkeypatch):
    async def fake_download(url, minimum, expected):
        assert url == market_universe.INDEX_CSV_URLS["NIFTY500"]
        assert minimum == 450
        assert expected == 500
        return [f"STOCK{i:03d}" for i in range(496)]

    monkeypatch.setattr(market_universe, "_download_symbols", fake_download)
    monkeypatch.setattr(market_universe, "_cache", {})

    result = asyncio.run(market_universe.get_market_universe("NIFTY500", force_refresh=True))

    assert result["name"] == "NIFTY500"
    assert result["actual_count"] == 496
    assert len(result["symbols"]) == 496
    assert result["stale"] is False
    assert "496" in result["warning"]
    assert "500" in result["warning"]


def test_universe_refresh_uses_only_same_preset_stale_cache(monkeypatch):
    async def first_download(url, minimum, expected):
        return [f"STOCK{i:03d}" for i in range(496)]

    async def failed_download(url, minimum, expected):
        raise HTTPException(status_code=503, detail="NSE temporarily unavailable")

    monkeypatch.setattr(market_universe, "_cache", {})
    monkeypatch.setattr(market_universe, "_download_symbols", first_download)
    initial = asyncio.run(market_universe.get_market_universe("NIFTY500", force_refresh=True))

    monkeypatch.setattr(market_universe, "_download_symbols", failed_download)
    stale = asyncio.run(market_universe.get_market_universe("NIFTY500", force_refresh=True))

    assert stale["symbols"] == initial["symbols"]
    assert stale["cached"] is True
    assert stale["stale"] is True
    assert stale["cache_age_seconds"] >= 0
    assert "temporarily unavailable" in stale["warning"]


def test_universe_refresh_does_not_fallback_to_an_unrelated_preset(monkeypatch):
    async def failed_download(url, minimum, expected):
        raise HTTPException(status_code=503, detail="NSE unavailable")

    monkeypatch.setattr(market_universe, "_cache", {})
    monkeypatch.setattr(market_universe, "_download_symbols", failed_download)

    with pytest.raises(HTTPException) as error:
        asyncio.run(market_universe.get_market_universe("NIFTY500", force_refresh=True))

    assert error.value.status_code == 503
