"""Conservative, per-unit option-contract screening for research only.

This module ranks liquid, quote-valid contracts on both sides. It does not
select a trade direction, infer lot size, estimate execution fills, or place
orders. All prices and payoff figures are per underlying unit.
"""
from __future__ import annotations

from datetime import datetime
import math
from typing import Any

from .option_analytics import calculate_greeks, implied_volatility, time_to_expiry_years


def screen_option_contracts(
    snapshot: dict[str, Any],
    *,
    as_of: datetime | None = None,
    risk_free_rate: float = 0.06,
    dividend_yield: float = 0.0,
    max_age_seconds: int = 120,
    max_spread_pct: float = 2.0,
    min_open_interest: int = 0,
    min_volume: int = 0,
    delta_min: float = 0.20,
    delta_max: float = 0.70,
    limit_per_side: int = 5,
) -> dict[str, Any]:
    """Return transparent CE/PE shortlists only from a fresh verified chain."""
    if not 1 <= max_age_seconds <= 3600:
        raise ValueError("max_age_seconds must be between 1 and 3600")
    if not math.isfinite(float(max_spread_pct)) or max_spread_pct < 0 or min_open_interest < 0 or min_volume < 0:
        raise ValueError("screening thresholds must be finite and non-negative")
    if not 0 <= delta_min < delta_max <= 1:
        raise ValueError("delta bounds must satisfy 0 <= min < max <= 1")
    if not 1 <= limit_per_side <= 20:
        raise ValueError("limit_per_side must be between 1 and 20")

    reference = as_of or datetime.now().astimezone()
    if reference.tzinfo is None or reference.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")
    received_raw = snapshot.get("received_at")
    try:
        received = datetime.fromisoformat(str(received_raw).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return {"status": "unavailable", "reason": "missing_or_invalid_receipt_timestamp",
                "call_candidates": [], "put_candidates": [], "screened_count": 0}
    if received.tzinfo is None or received.utcoffset() is None:
        return {"status": "unavailable", "reason": "receipt_timestamp_not_timezone_aware",
                "call_candidates": [], "put_candidates": [], "screened_count": 0}
    age = (reference - received).total_seconds()
    if (age < 0 or age > max_age_seconds or not snapshot.get("verified")
            or snapshot.get("data_status") not in {"live", "delayed"}):
        return {"status": "unavailable", "reason": "snapshot_not_fresh_verified_live_or_delayed",
                "call_candidates": [], "put_candidates": [], "screened_count": 0}

    try:
        spot = float(snapshot["spot"])
        expiry = str(snapshot["expiry"])
        time_years = time_to_expiry_years(expiry, reference)
    except (KeyError, TypeError, ValueError):
        return {"status": "unavailable", "reason": "invalid_spot_or_expiry",
                "call_candidates": [], "put_candidates": [], "screened_count": 0}
    if spot <= 0 or time_years <= 0:
        return {"status": "unavailable", "reason": "non_positive_spot_or_expired_contract",
                "call_candidates": [], "put_candidates": [], "screened_count": 0}

    candidates: dict[str, list[dict[str, Any]]] = {"CE": [], "PE": []}
    rejected = {"invalid_quote": 0, "wide_spread": 0, "insufficient_oi_or_volume": 0,
                "iv_or_delta_unavailable": 0, "delta_outside_range": 0}
    for contract in snapshot.get("contracts") or []:
        side = str(contract.get("option_type") or "").upper()
        if side not in candidates:
            continue
        try:
            strike = float(contract["strike"])
            bid, ask = float(contract["bid"]), float(contract["ask"])
            oi, volume = int(contract.get("oi") or 0), int(contract.get("volume") or 0)
        except (KeyError, TypeError, ValueError):
            rejected["invalid_quote"] += 1
            continue
        if (not all(math.isfinite(value) for value in (strike, bid, ask))
                or strike <= 0 or bid <= 0 or ask < bid or oi < 0 or volume < 0):
            rejected["invalid_quote"] += 1
            continue
        midpoint = (bid + ask) / 2.0
        if midpoint <= 0:
            rejected["invalid_quote"] += 1
            continue
        spread_pct = (ask - bid) / midpoint * 100.0
        if spread_pct > max_spread_pct:
            rejected["wide_spread"] += 1
            continue
        if oi < min_open_interest or volume < min_volume:
            rejected["insufficient_oi_or_volume"] += 1
            continue
        try:
            solved = implied_volatility(midpoint, spot, strike, time_years,
                                        risk_free_rate, side, dividend_yield)
        except ValueError:
            rejected["iv_or_delta_unavailable"] += 1
            continue
        if solved.get("iv") is None:
            rejected["iv_or_delta_unavailable"] += 1
            continue
        try:
            greeks = calculate_greeks(spot, strike, time_years, risk_free_rate,
                                      float(solved["iv"]), side, dividend_yield)
        except (TypeError, ValueError):
            rejected["iv_or_delta_unavailable"] += 1
            continue
        abs_delta = abs(float(greeks["delta"]))
        if not delta_min <= abs_delta <= delta_max:
            rejected["delta_outside_range"] += 1
            continue
        # Ranking rewards a mid-range absolute delta and penalizes spread;
        # it is a screening score, not a probability or expected return.
        delta_fit = 1.0 - abs(abs_delta - 0.45) / 0.45
        quality = max(0.0, min(100.0, 70.0 * delta_fit + 30.0 * (1.0 - spread_pct / max(max_spread_pct, 1e-9))))
        breakeven = strike + midpoint if side == "CE" else strike - midpoint
        candidates[side].append({
            "instrument_key": contract.get("instrument_key"),
            "option_type": side,
            "strike": strike,
            "expiry": expiry,
            "spot": spot,
            "bid": bid,
            "ask": ask,
            "midpoint": midpoint,
            "spread_pct": spread_pct,
            "open_interest": oi,
            "volume": volume,
            "iv": float(solved["iv"]),
            "iv_pct": float(solved["iv"]) * 100.0,
            "greeks_per_unit": greeks,
            "absolute_delta": abs_delta,
            "breakeven_at_expiry_before_costs_per_unit": breakeven,
            "premium_at_risk_per_unit_for_long_option": midpoint,
            "screening_score": quality,
            "score_interpretation": "relative quote/liquidity/delta screening score; not a probability",
            "lot_size": None,
            "lot_level_payoff": None,
        })

    for side in candidates:
        candidates[side].sort(key=lambda item: (-item["screening_score"], item["spread_pct"],
                                                 -item["open_interest"], -item["volume"],
                                                 item["strike"]))
        candidates[side] = candidates[side][:limit_per_side]
    return {
        "status": "ok",
        "reason": None,
        "call_candidates": candidates["CE"],
        "put_candidates": candidates["PE"],
        "screened_count": sum(len(items) for items in candidates.values()),
        "rejected_counts": rejected,
        "policy": {
            "both_sides_screened_without_directional_preference": True,
            "max_spread_pct": max_spread_pct,
            "minimum_open_interest": min_open_interest,
            "minimum_volume": min_volume,
            "absolute_delta_range": [delta_min, delta_max],
            "ranking": "delta proximity to 0.45 and quoted spread; no probability claim",
            "payoff_basis": "per underlying unit, midpoint premium, before costs",
            "lot_size_enrichment": "unavailable; lot-level payoff withheld",
            "execution": "research only; no orders or execution prices",
        },
        "paper_trading": True,
        "live_execution_enabled": False,
    }
