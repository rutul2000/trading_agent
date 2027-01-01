"""Read-only option instrument metadata and expiry payoff endpoints."""
from __future__ import annotations

import logging
import re
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from .kite_cli import _run_json

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/kite-cli/options", tags=["kite-options-intelligence"])
_INSTRUMENT_RE = re.compile(r"^(NFO|BFO):([A-Z0-9&_-]{1,40})$")


async def _verified_metadata(instrument_key: str) -> dict[str, Any]:
    normalized = instrument_key.strip().upper()
    if not _INSTRUMENT_RE.fullmatch(normalized):
        raise HTTPException(400, "instrument_key must be an NFO: or BFO: option contract.")
    try:
        cache_info = await _run_json("market", "cache", "info")
        resolved = await _run_json("market", "resolve", "--exact", normalized)
    except HTTPException:
        raise
    matches = resolved.get("matches") or []
    exact = [
        item for item in matches
        if f"{str(item.get('exchange') or '').upper()}:{str(item.get('tradingsymbol') or '').upper()}" == normalized
    ]
    if len(exact) != 1:
        return {"status": "unavailable", "reason": "exact_instrument_not_found_or_ambiguous",
                "verified": False, "metadata": None}
    from ..market_data.option_payoff import normalize_option_instrument_metadata
    result = normalize_option_instrument_metadata(exact[0], cache_info)
    if result.get("status") == "ok" and result["metadata"]["instrument_key"] != normalized:
        return {"status": "unavailable", "reason": "resolved_instrument_identity_mismatch",
                "verified": False, "metadata": None}
    return result


@router.get("/contracts/metadata")
async def option_contract_metadata(
    instrument_key: str = Query(..., min_length=5, max_length=80),
):
    """Join an exact option symbol to today's verified Kite instrument master."""
    result = await _verified_metadata(instrument_key)
    return {
        **result,
        "paper_trading": True,
        "live_execution_enabled": False,
    }


@router.get("/contracts/payoff/latest")
async def latest_option_contract_payoff(
    underlying: str = Query(..., min_length=1, max_length=40, pattern=r"^[A-Za-z0-9&_-]+$"),
    expiry: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$"),
    instrument_key: str = Query(..., min_length=5, max_length=80),
    position: str = Query("long", pattern="^(long|short)$"),
    lots: int = Query(1, ge=1, le=100000),
    scenario_spots: str | None = Query(None, max_length=1000),
    max_age_seconds: int = Query(120, ge=1, le=3600),
):
    """Calculate payoff from a screened, stored quote and verified lot metadata."""
    from ..market_data.option_payoff import calculate_expiry_payoff
    from ..market_data.option_snapshots import latest_option_chain_with_oi_changes
    from ..market_data.options_strategy import build_options_engine_input

    try:
        snapshot = latest_option_chain_with_oi_changes(underlying, expiry)
        if snapshot is None:
            raise HTTPException(404, "No persisted option-chain snapshot found.")
        engine_input = build_options_engine_input(snapshot, max_age_seconds=max_age_seconds)
        if not engine_input["chain_fresh"]:
            raise HTTPException(409, "Latest option-chain snapshot is stale or unverified.")
        key = instrument_key.strip().upper()
        candidates = [item for item in engine_input["contract_candidates"]
                      if str(item.get("instrument_key") or "").upper() == key]
        if len(candidates) != 1:
            raise HTTPException(404, "Contract is not present in the current screened candidate set.")
        metadata = await _verified_metadata(key)
        scenarios = []
        if scenario_spots:
            try:
                scenarios = [float(value.strip()) for value in scenario_spots.split(",") if value.strip()]
            except ValueError as exc:
                raise HTTPException(400, "scenario_spots must be comma-separated finite numbers.") from exc
        result = calculate_expiry_payoff(
            candidates[0], metadata, position=position, lots=lots,
            scenario_spot_prices=scenarios,
        )
        if result["status"] != "ok":
            raise HTTPException(409, f"Verified contract metadata unavailable: {result['reason']}")
        return {
            **result,
            "snapshot": {
                "snapshot_id": snapshot.get("snapshot_id"),
                "received_at": snapshot.get("received_at"),
                "provider": snapshot.get("provider"),
                "source": snapshot.get("source"),
                "verified": snapshot.get("verified"),
                "data_status": snapshot.get("data_status"),
            },
            "paper_trading": True,
            "live_execution_enabled": False,
        }
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
