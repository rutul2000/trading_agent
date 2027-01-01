"""Chronological, provenance-safe futures curve validation.

This module evaluates caller-supplied normalized observations. It does not
fetch broker data, reconstruct missing quotes, or simulate executable fills.
"""
from __future__ import annotations

from datetime import date, datetime, time
from typing import Any
from zoneinfo import ZoneInfo

from .contracts import FuturesContractObservation, MarketIndexObservation
from .derivatives import classify_futures_buildup

IST = ZoneInfo("Asia/Kolkata")
_ALLOWED_STATUS = {"live", "delayed", "historical"}


def _model(value: Any, model: type):
    return value if isinstance(value, model) else model.model_validate(value)


def validate_futures_history(
    snapshots: list[dict[str, Any]],
    *,
    max_snapshot_gap_seconds: float = 86_400.0,
    max_timestamp_skew_seconds: float = 60.0,
    min_abs_change_pct: float = 0.0,
    expiry_basis_threshold_pct: float = 0.10,
) -> dict[str, Any]:
    """Compare sequential same-contract observations and expiry-session basis.

    OI migration is reported only as a near/far open-interest transfer proxy.
    A same-day basis observation is not represented as official settlement.
    """
    if not 2 <= len(snapshots) <= 500:
        raise ValueError("between 2 and 500 chronological snapshots are required")
    if max_snapshot_gap_seconds <= 0 or max_timestamp_skew_seconds < 0:
        raise ValueError("invalid snapshot gap or timestamp skew")
    if min_abs_change_pct < 0 or expiry_basis_threshold_pct < 0:
        raise ValueError("change and expiry basis thresholds cannot be negative")

    parsed: list[dict[str, Any]] = []
    underlying: str | None = None
    lineage: tuple[str, str] | None = None
    previous_stamp: datetime | None = None

    for index, raw in enumerate(snapshots):
        spot = _model(raw.get("spot"), MarketIndexObservation)
        contracts = [_model(item, FuturesContractObservation) for item in raw.get("contracts", [])]
        if not contracts:
            raise ValueError(f"snapshot {index} has no futures contracts")
        stamp = spot.provenance.observed_at
        if previous_stamp is not None:
            gap = (stamp - previous_stamp).total_seconds()
            if gap <= 0:
                raise ValueError("snapshot timestamps must be strictly increasing")
            if gap > max_snapshot_gap_seconds:
                raise ValueError("snapshot gap exceeds max_snapshot_gap_seconds")
        previous_stamp = stamp

        if underlying is None:
            underlying = spot.symbol
            lineage = (spot.provenance.provider, spot.provenance.source)
        if spot.symbol != underlying:
            raise ValueError("all snapshots must use the same underlying")
        if (spot.provenance.provider, spot.provenance.source) != lineage:
            raise ValueError("spot provider/source lineage changed within history")
        if not spot.provenance.verified or spot.provenance.data_status not in _ALLOWED_STATUS:
            raise ValueError(f"snapshot {index} spot is not verified")
        if spot.provenance.received_at < stamp:
            raise ValueError("spot received_at cannot precede observed_at")

        by_key: dict[str, FuturesContractObservation] = {}
        expiries: set[date] = set()
        for contract in contracts:
            if contract.underlying != underlying:
                raise ValueError("all futures contracts must match the spot underlying")
            if contract.instrument_key in by_key:
                raise ValueError(f"duplicate instrument in snapshot {index}")
            if contract.expiry in expiries:
                raise ValueError(f"duplicate expiry in snapshot {index}")
            expiries.add(contract.expiry)
            by_key[contract.instrument_key] = contract
            provenance = contract.provenance
            if (provenance.provider, provenance.source) != lineage:
                raise ValueError("futures provider/source lineage changed within history")
            if not provenance.verified or provenance.data_status not in _ALLOWED_STATUS:
                raise ValueError(f"snapshot {index} contains an unverified futures contract")
            if abs((provenance.observed_at - stamp).total_seconds()) > max_timestamp_skew_seconds:
                raise ValueError(f"snapshot {index} futures/spot timestamp skew exceeds limit")
        parsed.append({"spot": spot, "stamp": stamp, "contracts": by_key})

    rows: list[dict[str, Any]] = []
    previous_contracts: dict[str, FuturesContractObservation] = {}
    previous_stamp: datetime | None = None
    expiry_observations: list[dict[str, Any]] = []
    rollover_observations: list[dict[str, Any]] = []

    for item in parsed:
        spot: MarketIndexObservation = item["spot"]
        stamp: datetime = item["stamp"]
        current: dict[str, FuturesContractObservation] = item["contracts"]
        contract_rows = []
        for key, contract in sorted(current.items(), key=lambda pair: pair[1].expiry):
            basis = contract.last_price - spot.last_value
            basis_pct = basis / spot.last_value * 100
            dte = (contract.expiry - stamp.astimezone(IST).date()).days
            prior = previous_contracts.get(key)
            price_change_pct = oi_change_pct = None
            buildup = "unclassified"
            if prior is not None and prior.expiry == contract.expiry:
                prior_price = prior.last_price
                prior_oi = prior.open_interest
                price_change_pct = (contract.last_price - prior_price) / prior_price * 100
                if prior_oi > 0:
                    oi_change_pct = (contract.open_interest - prior_oi) / prior_oi * 100
                buildup = classify_futures_buildup(
                    price_change_pct, oi_change_pct,
                    min_abs_change_pct=min_abs_change_pct,
                )
            row = {
                "instrument_key": key,
                "expiry": contract.expiry.isoformat(),
                "days_to_expiry": dte,
                "futures_price": contract.last_price,
                "spot_price": spot.last_value,
                "basis": basis,
                "basis_pct": basis_pct,
                "annualized_basis_pct": basis_pct * 365 / dte if dte > 0 else None,
                "open_interest": contract.open_interest,
                "oi_underlying_units": contract.open_interest * contract.lot_size,
                "lot_size": contract.lot_size,
                "volume": contract.volume,
                "price_change_pct_since_prior_snapshot": price_change_pct,
                "oi_change_pct_since_prior_snapshot": oi_change_pct,
                "buildup_classification": buildup,
            }
            contract_rows.append(row)
            # NSE expiry-session observation is a diagnostic proxy, not settlement.
            local_stamp = stamp.astimezone(IST)
            expiry_cutoff = datetime.combine(contract.expiry, time(15, 30), tzinfo=IST)
            if local_stamp.date() == contract.expiry and local_stamp <= expiry_cutoff:
                expiry_observations.append({
                    "instrument_key": key,
                    "expiry": contract.expiry.isoformat(),
                    "observed_at": stamp.isoformat(),
                    "spot": spot.last_value,
                    "futures_price": contract.last_price,
                    "basis": basis,
                    "basis_pct": basis_pct,
                    "within_convergence_threshold": abs(basis_pct) <= expiry_basis_threshold_pct,
                    "interpretation": "Observed expiry-session spot/futures basis proxy; not official settlement or final traded price.",
                })
        rows.append({
            "observed_at": stamp.isoformat(),
            "spot": spot.last_value,
            "contracts": contract_rows,
        })

        if previous_stamp is not None:
            prior_by_expiry = {c.expiry: c for c in previous_contracts.values()}
            current_by_expiry = {c.expiry: c for c in current.values()}
            expiries = sorted(
                expiry for expiry in set(prior_by_expiry) & set(current_by_expiry)
                if prior_by_expiry[expiry].instrument_key == current_by_expiry[expiry].instrument_key
            )
            if len(expiries) >= 2:
                near_expiry, far_expiry = expiries[:2]
                prior_near, current_near = prior_by_expiry[near_expiry], current_by_expiry[near_expiry]
                prior_far, current_far = prior_by_expiry[far_expiry], current_by_expiry[far_expiry]
                near_delta_units = (
                    current_near.open_interest * current_near.lot_size
                    - prior_near.open_interest * prior_near.lot_size
                )
                far_delta_units = (
                    current_far.open_interest * current_far.lot_size
                    - prior_far.open_interest * prior_far.lot_size
                )
                matched = min(-near_delta_units, far_delta_units) if near_delta_units < 0 and far_delta_units > 0 else 0
                rollover_observations.append({
                    "from_observed_at": previous_stamp.isoformat(),
                    "to_observed_at": stamp.isoformat(),
                    "near_expiry": near_expiry.isoformat(),
                    "far_expiry": far_expiry.isoformat(),
                    "near_oi_change_underlying_units": near_delta_units,
                    "far_oi_change_underlying_units": far_delta_units,
                    "matched_oi_transfer_proxy_units": matched,
                    "rollover_proxy_detected": matched > 0,
                    "interpretation": "Matched near-expiry OI reduction and far-expiry OI increase; OI migration proxy, not confirmed participant rollover flow.",
                })
        previous_contracts = current
        previous_stamp = stamp

    return {
        "status": "ok",
        "underlying": underlying,
        "snapshot_count": len(rows),
        "snapshots": rows,
        "expiry_session_basis_observations": expiry_observations,
        "rollover_observations": rollover_observations,
        "methodology": {
            "price_oi": "Computed from consecutive observations of the exact same instrument key and expiry; no provider-supplied daily change is trusted.",
            "basis": "Same-snapshot futures LTP minus spot observation, with provenance and timestamp alignment enforced.",
            "rollover": "Matched near-expiry OI reduction and far-expiry OI increase in underlying units; a descriptive proxy only.",
            "expiry": "Verified expiry-session observation at or before 15:30 Asia/Kolkata; not official exchange settlement.",
            "fills_and_costs": "No executable fills, transaction costs, slippage, margin or P&L are simulated.",
        },
        "paper_trading": True,
        "live_execution_enabled": False,
        "execution_enabled": False,
    }
