import asyncio
from datetime import datetime, timezone

from fastapi import HTTPException
import pytest

from app.routes import options_contracts


def _record():
    return {
        "exchange": "NFO", "segment": "NFO-OPT", "instrument_type": "CE",
        "tradingsymbol": "NIFTY27JAN25000CE", "name": "NIFTY",
        "expiry": "2027-01-28", "strike": 25000, "lot_size": 65,
        "tick_size": 0.05, "instrument_token": 123456,
    }


def test_metadata_endpoint_uses_exact_read_only_kite_master_lookup(monkeypatch):
    async def fake_run_json(*args, **kwargs):
        if args == ("market", "cache", "info"):
            return {"exists": True, "stale": False,
                    "modified_unix_seconds": datetime.now(timezone.utc).timestamp()}
        if args == ("market", "resolve", "--exact", "NFO:NIFTY27JAN25000CE"):
            return {"matches": [_record()]}
        raise AssertionError(f"Unexpected CLI call: {args}")

    monkeypatch.setattr(options_contracts, "_run_json", fake_run_json)
    result = asyncio.run(options_contracts.option_contract_metadata("NFO:NIFTY27JAN25000CE"))
    assert result["status"] == "ok"
    assert result["metadata"]["lot_size"] == 65
    assert result["metadata"]["tick_size"] == 0.05
    assert result["live_execution_enabled"] is False


def test_metadata_endpoint_withholds_stale_instrument_master(monkeypatch):
    async def fake_run_json(*args, **kwargs):
        if args == ("market", "cache", "info"):
            return {"exists": True, "stale": True,
                    "modified_unix_seconds": datetime.now(timezone.utc).timestamp()}
        return {"matches": [_record()]}

    monkeypatch.setattr(options_contracts, "_run_json", fake_run_json)
    result = asyncio.run(options_contracts.option_contract_metadata("NFO:NIFTY27JAN25000CE"))
    assert result["status"] == "unavailable"
    assert result["metadata"] is None


def test_metadata_endpoint_rejects_non_option_exchange_symbol():
    with pytest.raises(HTTPException) as exc:
        asyncio.run(options_contracts.option_contract_metadata("NSE:RELIANCE"))
    assert exc.value.status_code == 400


def test_metadata_endpoint_rejects_ambiguous_exact_resolution(monkeypatch):
    async def fake_run_json(*args, **kwargs):
        if args == ("market", "cache", "info"):
            return {"exists": True, "stale": False,
                    "modified_unix_seconds": datetime.now(timezone.utc).timestamp()}
        return {"matches": [_record(), _record()]}

    monkeypatch.setattr(options_contracts, "_run_json", fake_run_json)
    result = asyncio.run(options_contracts.option_contract_metadata("NFO:NIFTY27JAN25000CE"))
    assert result["status"] == "unavailable"
    assert result["reason"] == "exact_instrument_not_found_or_ambiguous"
