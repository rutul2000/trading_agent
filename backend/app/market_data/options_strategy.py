"""Build conservative OptionsEngine inputs from persisted, verified chain snapshots.

Historical ATM IV context is derived only from provenance-matched, earlier
stored observations. Missing history, lot size and exchange timestamps remain unavailable.
"""
from __future__ import annotations

from datetime import datetime, timezone
from statistics import median
from typing import Any


def build_options_engine_input(
    snapshot: dict[str, Any],
    *,
    max_age_seconds: int = 120,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Convert a persisted chain snapshot into auditable directional context."""
    if isinstance(max_age_seconds, bool) or not isinstance(max_age_seconds, int) or not 1 <= max_age_seconds <= 3600:
        raise ValueError("max_age_seconds must be between 1 and 3600")
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None or reference.utcoffset() is None:
        raise ValueError("now must be timezone-aware")

    received_raw = snapshot.get("received_at")
    received_at = None
    age_seconds = None
    if received_raw:
        try:
            received_at = datetime.fromisoformat(str(received_raw).replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("snapshot received_at must be a valid ISO-8601 timestamp") from exc
        if received_at.tzinfo is None or received_at.utcoffset() is None:
            raise ValueError("snapshot received_at must be timezone-aware")
        age_seconds = (reference - received_at).total_seconds()

    freshness_ok = (
        age_seconds is not None
        and 0 <= age_seconds <= max_age_seconds
        and bool(snapshot.get("verified"))
        and snapshot.get("data_status") in {"live", "delayed"}
    )
    contracts = snapshot.get("contracts") or []
    if not isinstance(contracts, list):
        raise ValueError("snapshot contracts must be a list")

    totals = {
        side: {
            "oi": 0,
            "volume": 0,
            "contracts": 0,
            "comparable": 0,
            "oi_change": 0,
            "baseline_oi": 0,
        }
        for side in ("CE", "PE")
    }
    spreads: list[float] = []
    for contract in contracts:
        if not isinstance(contract, dict):
            continue
        side = contract.get("option_type")
        if side not in totals:
            continue
        bucket = totals[side]
        oi = contract.get("oi")
        volume = contract.get("volume")
        if isinstance(oi, int) and not isinstance(oi, bool) and oi >= 0:
            bucket["oi"] += oi
            bucket["contracts"] += 1
        if isinstance(volume, int) and not isinstance(volume, bool) and volume >= 0:
            bucket["volume"] += volume
        bid, ask = contract.get("bid"), contract.get("ask")
        if isinstance(bid, (int, float)) and isinstance(ask, (int, float)) and 0 <= bid <= ask:
            midpoint = (float(bid) + float(ask)) / 2.0
            if midpoint > 0:
                spreads.append((float(ask) - float(bid)) / midpoint * 100.0)
        comparison = contract.get("comparison") or {}
        change = contract.get("oi_change")
        if comparison.get("comparable") and isinstance(change, int) and not isinstance(change, bool):
            baseline = oi - change if isinstance(oi, int) else -1
            if baseline >= 0:
                bucket["comparable"] += 1
                bucket["oi_change"] += change
                bucket["baseline_oi"] += baseline

    call, put = totals["CE"], totals["PE"]
    pcr_oi = put["oi"] / call["oi"] if call["oi"] > 0 else None
    pcr_volume = put["volume"] / call["volume"] if call["volume"] > 0 else None

    def oi_change_pct(bucket: dict[str, int]) -> float | None:
        # Do not extrapolate partial strike coverage into a chain-wide OI signal.
        if bucket["contracts"] == 0 or bucket["comparable"] != bucket["contracts"] or bucket["baseline_oi"] <= 0:
            return None
        return bucket["oi_change"] / bucket["baseline_oi"] * 100.0

    from .historical_iv import historical_atm_iv_context
    from .option_contract_screening import screen_option_contracts
    iv_context = historical_atm_iv_context(snapshot)
    contract_screening = screen_option_contracts(snapshot, as_of=reference, max_age_seconds=max_age_seconds)

    return {
        "underlying": snapshot.get("underlying"),
        "expiry": snapshot.get("expiry"),
        "spot": snapshot.get("spot"),
        "pcr_oi": pcr_oi,
        "pcr_volume": pcr_volume,
        "call_oi_change_pct": oi_change_pct(call),
        "put_oi_change_pct": oi_change_pct(put),
        "median_spread_pct": median(spreads) if spreads else None,
        "iv_rank": iv_context.get("iv_rank"),
        "iv_percentile": iv_context.get("iv_percentile"),
        "historical_iv": iv_context,
        "chain_fresh": freshness_ok,
        "contract_candidates": contract_screening.get("call_candidates", []) + contract_screening.get("put_candidates", []),
        "contract_screening": contract_screening,
        "snapshot_id": snapshot.get("snapshot_id"),
        "snapshot_received_at": received_raw,
        "snapshot_age_seconds": round(age_seconds, 3) if age_seconds is not None else None,
        "freshness_max_age_seconds": max_age_seconds,
        "pcr_scope": "displayed_strike_window",
        "oi_change_coverage": {
            "call_comparable_contracts": call["comparable"],
            "call_contracts": call["contracts"],
            "put_comparable_contracts": put["comparable"],
            "put_contracts": put["contracts"],
        },
        "limitations": [
            "PCR and spread statistics cover only strikes present in the captured chain window.",
            "OI-change percentages are emitted only when every displayed contract on that side has a comparable prior snapshot.",
            "IV rank is unavailable because a sufficiently long, comparable historical IV series of verified prior midpoint observations is not yet available." if iv_context.get("status") != "ok" else "Historical ATM IV uses prior verified snapshots only; it is expiry-specific and model-assumption dependent.",
            "Contract screening is per underlying unit; lot-size enrichment and lot-level payoff remain unavailable, so no contract recommendation is enabled.",
            "Kite CLI chain freshness uses local receipt time because the provider snapshot has no exchange timestamp.",
        ],
        "paper_trading": True,
        "live_execution_enabled": False,
    }
