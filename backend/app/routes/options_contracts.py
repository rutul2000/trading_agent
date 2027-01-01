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


@router.get("/strategy/compare")
def compare_option_strategies(
    underlying: str = Query(..., min_length=1, max_length=40, pattern=r"^[A-Za-z0-9&_-]+$"),
    max_expiries: int = Query(6, ge=1, le=12),
    max_gap_seconds: int = Query(900, ge=1, le=86400),
    max_age_seconds: int = Query(120, ge=1, le=3600),
    max_spread_pct: float = Query(2.0, gt=0, le=10),
    min_direction_score: float = Query(20.0, ge=0, le=100),
    limit: int = Query(10, ge=1, le=20),
    theta_horizon_days: float = Query(2.0, gt=0, le=30),
    max_theta_burn_pct: float = Query(25.0, ge=0, le=100),
    max_iv_rank: float = Query(85.0, gt=0, le=100),
    scenario_move_pct: float = Query(1.0, gt=0, le=25),
    min_scenario_reward_risk: float = Query(0.25, ge=0, le=20),
):
    """Compare long CE/PE shortlists with expiry-aware risk/reward gates."""
    from ..market_data.option_snapshots import (
        latest_option_chain_with_oi_changes,
        list_stored_option_expiries,
    )
    from ..market_data.options_strategy import build_options_engine_input
    from ..market_data.options_strategy_intelligence import (
        compare_expiry_strategy_results,
        evaluate_options_strategy,
    )
    from ..strategy_engines.options import OptionsEngine

    # Direct Python callers (including route-level tests) receive FastAPI Query
    # parameter objects as defaults; unwrap them to their declared scalar values.
    theta_horizon_days = getattr(theta_horizon_days, "default", theta_horizon_days)
    max_theta_burn_pct = getattr(max_theta_burn_pct, "default", max_theta_burn_pct)
    max_iv_rank = getattr(max_iv_rank, "default", max_iv_rank)
    scenario_move_pct = getattr(scenario_move_pct, "default", scenario_move_pct)
    min_scenario_reward_risk = getattr(
        min_scenario_reward_risk, "default", min_scenario_reward_risk
    )

    normalized = underlying.strip().upper()
    try:
        expiries = list_stored_option_expiries(normalized, limit=max_expiries)
        if not expiries:
            raise HTTPException(404, "No verified live/delayed option-chain expiries are stored for this underlying.")
        per_expiry = []
        for expiry in expiries:
            snapshot = latest_option_chain_with_oi_changes(
                normalized, expiry, max_gap_seconds=max_gap_seconds
            )
            if snapshot is None:
                continue
            engine_input = build_options_engine_input(
                snapshot, max_age_seconds=max_age_seconds
            )
            if not engine_input["chain_fresh"]:
                per_expiry.append({
                    "underlying": normalized, "expiry": expiry,
                    "status": "blocked", "reason": "chain_not_fresh_verified",
                    "candidates": [], "paper_trading": True,
                    "live_execution_enabled": False,
                })
                continue
            signal = OptionsEngine().analyze(engine_input)
            result = evaluate_options_strategy(
                engine_input, signal, max_spread_pct=max_spread_pct,
                min_direction_score=min_direction_score, limit=limit,
                theta_horizon_days=theta_horizon_days,
                max_theta_burn_pct=max_theta_burn_pct, max_iv_rank=max_iv_rank,
                scenario_move_pct=scenario_move_pct,
                min_scenario_reward_risk=min_scenario_reward_risk,
            )
            per_expiry.append(result)
        comparison = compare_expiry_strategy_results(per_expiry, limit=limit)
        return {
            "underlying": normalized,
            "status": comparison["status"],
            "expiries_requested": max_expiries,
            "expiry_results": per_expiry,
            "comparison": comparison,
            "methodology": {
                "directional_engine": "OptionsEngine; heuristic score and confidence are not calibrated probabilities",
                "eligible_positions": "long CE for bullish context; long PE for bearish context",
                "candidate_ranking": "directional alignment, delta fit, quoted spread, historical IV suitability, then expiry-aware theta/IV/scenario risk adjustment",
                "expiry_risk_controls": {
                    "theta_horizon_days": theta_horizon_days,
                    "max_theta_burn_pct": max_theta_burn_pct,
                    "max_iv_rank": max_iv_rank,
                    "scenario_move_pct": scenario_move_pct,
                    "min_scenario_reward_risk": min_scenario_reward_risk,
                    "scenario_is_forecast": False,
                },
                "expiry_source": "distinct expiries with verified live/delayed persisted chain observations",
                "lot_size": "not assumed in strategy ranking; use exact verified instrument metadata for lot-level payoff",
            },
            "paper_trading": True,
            "live_execution_enabled": False,
            "execution_enabled": False,
        }
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/strategy/historical-validation")
def historical_options_strategy_validation(
    underlying: str = Query(..., min_length=1, max_length=40, pattern=r"^[A-Za-z0-9&_-]+$"),
    expiry: str | None = Query(None, pattern=r"^\\d{4}-\\d{2}-\\d{2}$"),
    max_entry_snapshots: int = Query(500, ge=1, le=5000),
    min_samples: int = Query(5, ge=1, le=10000),
):
    """Evaluate stored option observations against verified expiry-session spot."""
    from ..market_data.options_historical_validation import validate_historical_option_expiries

    # Keep direct route-level Python invocation consistent with FastAPI defaults.
    expiry = getattr(expiry, "default", expiry)
    max_entry_snapshots = getattr(max_entry_snapshots, "default", max_entry_snapshots)
    min_samples = getattr(min_samples, "default", min_samples)
    try:
        return validate_historical_option_expiries(
            underlying, expiry, max_entry_snapshots=max_entry_snapshots,
            min_samples=min_samples,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
