"""Futures curve diagnostics over verified normalized observations."""
from __future__ import annotations
from datetime import datetime, timezone
from typing import Any
from .contracts import FuturesContractObservation, MarketIndexObservation
from .derivatives import classify_futures_buildup


def analyze_futures_curve(spot: MarketIndexObservation, contracts: list[FuturesContractObservation], *, max_age_seconds: float = 120.0, max_timestamp_skew_seconds: float = 60.0, min_abs_change_pct: float = 0.0, now: datetime | None = None) -> dict[str, Any]:
    """Compute basis and expiry diagnostics; rollover is only an OI-share proxy."""
    if max_age_seconds <= 0 or max_timestamp_skew_seconds < 0 or min_abs_change_pct < 0:
        raise ValueError("invalid freshness, skew or change threshold")
    if not contracts:
        raise ValueError("at least one futures contract is required")
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None or reference.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if len({c.expiry for c in contracts}) != len(contracts):
        raise ValueError("duplicate futures expiry supplied")
    if any(c.underlying != spot.symbol for c in contracts):
        raise ValueError("spot and futures underlying must match")
    def fresh(p):
        return p.verified and p.data_status in {"live", "delayed"} and p.is_fresh(max_age_seconds, reference)
    spot_ok = fresh(spot.provenance)
    rows = []
    max_skew_seen = 0.0
    for c in sorted(contracts, key=lambda item: item.expiry):
        contract_fresh = fresh(c.provenance)
        same_source = (c.provenance.provider, c.provenance.source) == (spot.provenance.provider, spot.provenance.source)
        contract_skew = abs((c.provenance.observed_at - spot.provenance.observed_at).total_seconds())
        max_skew_seen = max(max_skew_seen, contract_skew)
        aligned = contract_skew <= max_timestamp_skew_seconds
        ok = spot_ok and contract_fresh and same_source and aligned
        days = (c.expiry - reference.date()).days
        basis = c.last_price - spot.last_value if ok else None
        basis_pct = basis / spot.last_value * 100 if basis is not None else None
        annualized = basis_pct * 365 / days if basis_pct is not None and days > 0 else None
        prev_price = c.last_price - c.price_change if c.price_change is not None else None
        prev_oi = c.open_interest - c.oi_change if c.oi_change is not None else None
        price_pct = c.price_change / prev_price * 100 if ok and c.price_change is not None and prev_price is not None and prev_price > 0 else None
        oi_pct = c.oi_change / prev_oi * 100 if ok and c.oi_change is not None and prev_oi is not None and prev_oi > 0 else None
        rows.append({
            "instrument_key": c.instrument_key, "expiry": c.expiry.isoformat(), "days_to_expiry": days,
            "last_price": c.last_price if ok else None, "open_interest": c.open_interest if ok else None,
            "lot_size": c.lot_size, "oi_underlying_units": c.open_interest * c.lot_size if ok else None,
            "volume": c.volume if ok else None, "basis": basis, "basis_pct": basis_pct,
            "annualized_basis_pct": annualized, "price_change_pct": price_pct, "oi_change_pct": oi_pct,
            "buildup_classification": classify_futures_buildup(price_pct, oi_pct, min_abs_change_pct=min_abs_change_pct) if ok else "unclassified",
            "usable": ok, "unavailable_reason": None if ok else (
                "spot is unverified or stale" if not spot_ok else
                "contract is unverified or stale" if not contract_fresh else
                "spot and futures provider/source differ" if not same_source else
                "spot and futures timestamps exceed allowed skew"
            ),
        })
    usable = [r for r in rows if r["usable"]]
    spread = share = None
    if len(usable) >= 2:
        near, far = usable[:2]
        spread = far["last_price"] - near["last_price"]
        total = near["oi_underlying_units"] + far["oi_underlying_units"]
        share = far["oi_underlying_units"] / total * 100 if total else None
    return {
        "underlying": spot.symbol, "spot": spot.last_value if spot_ok else None,
        "spot_usable": spot_ok, "timestamp_skew_seconds": max_skew_seen, "contracts": rows,
        "near_far_calendar_spread": spread, "far_expiry_oi_share_pct": share,
        "rollover_interpretation": "Far-expiry share of OI across the two nearest usable expiries; not confirmed rollover flow.",
        "paper_trading": True, "live_execution_enabled": False,
    }
