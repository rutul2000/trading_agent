"""Futures curve and positioning diagnostics over verified normalized observations.

Rollover is deliberately reported as an open-interest distribution proxy, not
as confirmed participant rollover flow. No provider data is fetched here.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from math import isfinite
from typing import Any

from .contracts import FuturesContractObservation, MarketIndexObservation
from .derivatives import classify_futures_buildup


def analyze_futures_curve(
    spot: MarketIndexObservation,
    contracts: list[FuturesContractObservation],
    *,
    max_age_seconds: float = 120.0,
    max_timestamp_skew_seconds: float = 60.0,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Calculate basis, annualized basis and expiry/OI diagnostics.

    All inputs must be verified, fresh and timestamp-aligned. Annualized basis
    is omitted for expiry-day/past contracts. OI distribution uses OI units
    multiplied by lot size and is not proof of rollover transactions.
    """
    if max_age_seconds <= 0 or max_timestamp_skew_seconds < 0:
        raise ValueError("freshness limits must be positive/non-negative")
    if not contracts:
        raise ValueError("at least one futures contract is required")
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None or reference.utcoffset() is None:
        raise ValueError("now must be timezone-aware")

    if len({c.expiry for c in contracts}) != len(contracts):
        raise ValueError("duplicate futures expiry supplied")
    if any(c.underlying != spot.symbol for c in contracts):
        raise ValueError("spot and futures underlying must match")

    observations = [spot.provenance, *(c.provenance for c in contracts)]
    provider_pairs = {(p.provider, p.source) for p in observations}
    if len(provider_pairs) != 1:
        raise ValueError("spot and futures observations must share provider and source")
    timestamps = [p.observed_at for p in observations]
    skew = (max(timestamps) - min(timestamps)).total_seconds()
    if skew > max_timestamp_skew_seconds:
        raise ValueError("spot and futures timestamps exceed allowed skew")

    def usable(provenance) -> bool:
        return (
            provenance.verified
            and provenance.data_status in {"live", "delayed"}
            and provenance.is_fresh(max_age_seconds, reference)
        )

    spot_usable = usable(spot.provenance)
    rows: list[dict[str, Any]] = []
    for contract in sorted(contracts, key=lambda item: item.expiry):
        fresh = spot_usable and usable(contract.provenance)
        days = (contract.expiry - reference.date()).days
        basis = contract.last_price - spot.last_value if fresh else None
        basis_pct = basis / spot.last_value * 100.0 if basis is not None else None
        annualized = (
            basis_pct * 365.0 / days
            if basis_pct is not None and days > 0 else None
        )
        price_change_pct = (
            contract.price_change / (contract.last_price - contract.price_change) * 100.0
            if fresh and contract.price_change is not None
            and contract.last_price > contract.price_change
            and contract.last_price - contract.price_change > 0 else None
        )
        oi_change_pct = (
            contract.oi_change / (contract.open_interest - contract.oi_change) * 100.0
            if fresh and contract.oi_change is not None
            and contract.open_interest - contract.oi_change > 0 else None
        )
        buildup = classify_futures_buildup(price_change_pct, oi_change_pct) if fresh else "unclassified"
        rows.append({
            "instrument_key": contract.instrument_key,
            "expiry": contract.expiry.isoformat(),
            "days_to_expiry": days,
            "last_price": contract.last_price if fresh else None,
            "open_interest": contract.open_interest if fresh else None,
            "lot_size": contract.lot_size,
            "oi_underlying_units": contract.open_interest * contract.lot_size if fresh else None,
            "volume": contract.volume if fresh else None,
            "basis": basis,
            "basis_pct": basis_pct,
            "annualized_basis_pct": annualized,
            "price_change_pct": price_change_pct,
            "oi_change_pct": oi_change_pct,
            "buildup_classification": buildup,
            "usable": fresh,
            "unavailable_reason": None if fresh else "unverified, stale, delayed-status unsupported, or stale spot",
        })

    usable_rows = [r for r in rows if r["usable"]]
    rollover_proxy = None
    calendar_spread = None
    if len(usable_rows) >= 2:
        near, far = usable_rows[0], usable_rows[1]
        total_oi = near["oi_underlying_units"] + far["oi_underlying_units"]
        rollover_proxy = (
            far["oi_underlying_units"] / total_oi * 100.0 if total_oi > 0 else None
        )
        calendar_spread = far["last_price"] - near["last_price"]

    return {
        "underlying": spot.symbol,
        "spot": spot.last_value if spot_usable else None,
        "spot_usable": spot_usable,
        "timestamp_skew_seconds": skew,
        "contracts": rows,
        "near_far_calendar_spread": calendar_spread,
        "far_expiry_oi_share_pct": rollover_proxy,
        "rollover_interpretation": (
            "Open-interest distribution proxy across the two nearest usable expiries; "
            "not confirmed rollover flow or participant intent."
        ),
        "paper_trading": True,
        "live_execution_enabled": False,
    }
