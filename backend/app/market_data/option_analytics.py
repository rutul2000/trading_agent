"""Model-derived European option IV and Greeks with explicit quote provenance.

The Kite CLI chain does not supply IV or Greeks. Every value returned here is
therefore an estimate derived from a selected observed quote and documented
Black-Scholes-Merton assumptions. Values are per underlying unit (no lot-size
multiplier) and are not execution prices or trading instructions.
"""
from __future__ import annotations

import math
from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo
from typing import Any

IST = ZoneInfo("Asia/Kolkata")
EXPIRY_CUTOFF = time(15, 30)
MODEL = "black_scholes_merton_european"
SECONDS_PER_YEAR = 365.0 * 24.0 * 60.0 * 60.0


def _finite(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a finite number")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a finite number") from exc
    if not math.isfinite(result):
        raise ValueError(f"{field} must be a finite number")
    return result


def _normal_cdf(value: float) -> float:
    return 0.5 * (1.0 + math.erf(value / math.sqrt(2.0)))


def _normal_pdf(value: float) -> float:
    return math.exp(-0.5 * value * value) / math.sqrt(2.0 * math.pi)


def time_to_expiry_years(expiry: str | date, as_of: datetime | None = None) -> float:
    """ACT/365 time to the assumed 15:30 Asia/Kolkata expiry cutoff.

    The cutoff is an explicit model convention, not a holiday-calendar
    adjustment. Callers should supply an exchange-calendar-adjusted expiry
    date when the listed contract expires on a shifted session.
    """
    expiry_date = date.fromisoformat(expiry) if isinstance(expiry, str) else expiry
    if not isinstance(expiry_date, date):
        raise ValueError("expiry must be a date or YYYY-MM-DD string")
    now = as_of or datetime.now(IST)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")
    now_utc = now.astimezone(timezone.utc)
    expiry_at = datetime.combine(expiry_date, EXPIRY_CUTOFF, tzinfo=IST).astimezone(timezone.utc)
    return (expiry_at - now_utc).total_seconds() / SECONDS_PER_YEAR


def black_scholes_price(
    spot: float, strike: float, time_years: float, rate: float,
    volatility: float, option_type: str, dividend_yield: float = 0.0,
) -> float:
    """European BSM theoretical price; rates and volatility are decimals."""
    s, k = _finite(spot, "spot"), _finite(strike, "strike")
    t, r = _finite(time_years, "time_years"), _finite(rate, "rate")
    sigma, q = _finite(volatility, "volatility"), _finite(dividend_yield, "dividend_yield")
    side = option_type.upper()
    if s <= 0 or k <= 0 or t <= 0 or sigma <= 0:
        raise ValueError("spot, strike, time and volatility must be positive")
    if side not in {"CE", "PE"}:
        raise ValueError("option_type must be CE or PE")
    root_t = math.sqrt(t)
    d1 = (math.log(s / k) + (r - q + 0.5 * sigma * sigma) * t) / (sigma * root_t)
    d2 = d1 - sigma * root_t
    discounted_spot = s * math.exp(-q * t)
    discounted_strike = k * math.exp(-r * t)
    if side == "CE":
        return discounted_spot * _normal_cdf(d1) - discounted_strike * _normal_cdf(d2)
    return discounted_strike * _normal_cdf(-d2) - discounted_spot * _normal_cdf(-d1)


def implied_volatility(
    market_price: float, spot: float, strike: float, time_years: float,
    rate: float, option_type: str, dividend_yield: float = 0.0,
    *, tolerance: float = 1e-8, max_iterations: int = 200,
) -> dict[str, Any]:
    """Solve IV by bounded bisection; return explicit reasons when unsolvable."""
    price = _finite(market_price, "market_price")
    s, k = _finite(spot, "spot"), _finite(strike, "strike")
    t, r, q = _finite(time_years, "time_years"), _finite(rate, "rate"), _finite(dividend_yield, "dividend_yield")
    side = option_type.upper()
    if side not in {"CE", "PE"}:
        raise ValueError("option_type must be CE or PE")
    if s <= 0 or k <= 0 or t <= 0:
        return {"iv": None, "status": "unavailable", "reason": "non_positive_spot_strike_or_time"}
    if price <= 0:
        return {"iv": None, "status": "unavailable", "reason": "non_positive_option_price"}
    if not 0 < tolerance < 0.01 or not 10 <= max_iterations <= 1000:
        raise ValueError("invalid IV solver tolerance or iteration limit")

    discounted_spot = s * math.exp(-q * t)
    discounted_strike = k * math.exp(-r * t)
    intrinsic = max(0.0, discounted_spot - discounted_strike) if side == "CE" else max(0.0, discounted_strike - discounted_spot)
    upper_bound = discounted_spot if side == "CE" else discounted_strike
    if price <= intrinsic + tolerance:
        return {"iv": None, "status": "unavailable", "reason": "price_at_or_below_model_intrinsic_bound"}
    if price >= upper_bound - tolerance:
        return {"iv": None, "status": "unavailable", "reason": "price_at_or_above_theoretical_upper_bound"}

    low, high = 1e-6, 5.0
    low_price = black_scholes_price(s, k, t, r, low, side, q)
    high_price = black_scholes_price(s, k, t, r, high, side, q)
    if price < low_price - tolerance or price > high_price + tolerance:
        return {"iv": None, "status": "unavailable", "reason": "price_outside_solver_volatility_bracket"}
    for _ in range(max_iterations):
        mid = (low + high) / 2.0
        theoretical = black_scholes_price(s, k, t, r, mid, side, q)
        if abs(theoretical - price) <= tolerance:
            return {"iv": mid, "status": "ok", "reason": None}
        if theoretical < price:
            low = mid
        else:
            high = mid
    mid = (low + high) / 2.0
    residual = abs(black_scholes_price(s, k, t, r, mid, side, q) - price)
    if residual <= max(tolerance * 10, 1e-6):
        return {"iv": mid, "status": "ok", "reason": None}
    return {"iv": None, "status": "unavailable", "reason": "solver_did_not_converge"}


def calculate_greeks(
    spot: float, strike: float, time_years: float, rate: float,
    volatility: float, option_type: str, dividend_yield: float = 0.0,
) -> dict[str, float]:
    """Return per-unit Greeks; theta and rho/vega are scaled per calendar day / 1%."""
    s, k = _finite(spot, "spot"), _finite(strike, "strike")
    t, r = _finite(time_years, "time_years"), _finite(rate, "rate")
    sigma, q = _finite(volatility, "volatility"), _finite(dividend_yield, "dividend_yield")
    side = option_type.upper()
    if s <= 0 or k <= 0 or t <= 0 or sigma <= 0 or side not in {"CE", "PE"}:
        raise ValueError("invalid inputs for Greeks")
    root_t = math.sqrt(t)
    d1 = (math.log(s / k) + (r - q + 0.5 * sigma * sigma) * t) / (sigma * root_t)
    d2 = d1 - sigma * root_t
    pdf = _normal_pdf(d1)
    discount_q, discount_r = math.exp(-q * t), math.exp(-r * t)
    gamma = discount_q * pdf / (s * sigma * root_t)
    vega_per_vol_point = s * discount_q * pdf * root_t / 100.0
    if side == "CE":
        delta = discount_q * _normal_cdf(d1)
        theta_year = (
            -(s * discount_q * pdf * sigma) / (2.0 * root_t)
            - r * k * discount_r * _normal_cdf(d2)
            + q * s * discount_q * _normal_cdf(d1)
        )
        rho_per_point = k * t * discount_r * _normal_cdf(d2) / 100.0
    else:
        delta = discount_q * (_normal_cdf(d1) - 1.0)
        theta_year = (
            -(s * discount_q * pdf * sigma) / (2.0 * root_t)
            + r * k * discount_r * _normal_cdf(-d2)
            - q * s * discount_q * _normal_cdf(-d1)
        )
        rho_per_point = -k * t * discount_r * _normal_cdf(-d2) / 100.0
    return {
        "delta": delta, "gamma": gamma, "theta_per_day": theta_year / 365.0,
        "vega_per_vol_point": vega_per_vol_point, "rho_per_rate_point": rho_per_point,
    }


def analyze_option_chain(
    snapshot: dict[str, Any], *, risk_free_rate: float = 0.06,
    dividend_yield: float = 0.0, as_of: datetime | None = None,
    max_age_seconds: int = 120,
) -> dict[str, Any]:
    """Add separately sourced bid/ask/midpoint/LTP model analytics to a stored chain."""
    rate = _finite(risk_free_rate, "risk_free_rate")
    dividend = _finite(dividend_yield, "dividend_yield")
    if not -0.05 <= rate <= 0.50:
        raise ValueError("risk_free_rate must be between -0.05 and 0.50")
    if not -0.05 <= dividend <= 0.50:
        raise ValueError("dividend_yield must be between -0.05 and 0.50")
    if isinstance(max_age_seconds, bool) or not isinstance(max_age_seconds, int) or not 1 <= max_age_seconds <= 3600:
        raise ValueError("max_age_seconds must be between 1 and 3600")
    reference_time = as_of or datetime.now(IST)
    if reference_time.tzinfo is None or reference_time.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")
    received_at = snapshot.get("received_at")
    freshness = {"status": "unknown", "age_seconds": None, "max_age_seconds": max_age_seconds,
                 "usable_for_current_market_research": False}
    if received_at:
        try:
            received_time = datetime.fromisoformat(str(received_at).replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("snapshot received_at must be a valid ISO-8601 timestamp") from exc
        if received_time.tzinfo is None or received_time.utcoffset() is None:
            raise ValueError("snapshot received_at must be timezone-aware")
        age_seconds = max(0.0, (reference_time - received_time).total_seconds())
        is_fresh = age_seconds <= max_age_seconds
        freshness = {"status": "fresh" if is_fresh else "stale", "age_seconds": round(age_seconds, 3),
                     "max_age_seconds": max_age_seconds,
                     "usable_for_current_market_research": bool(snapshot.get("verified")) and is_fresh
                         and snapshot.get("data_status") in {"live", "delayed"}}
    expiry = snapshot.get("expiry")
    time_years = time_to_expiry_years(expiry, reference_time)
    spot = _finite(snapshot.get("spot"), "spot")
    if spot <= 0:
        raise ValueError("spot must be positive")

    enriched = []
    for contract in snapshot.get("contracts") or []:
        strike = _finite(contract.get("strike"), "strike")
        side = str(contract.get("option_type") or "").upper()
        if side not in {"CE", "PE"}:
            raise ValueError("contract option_type must be CE or PE")
        bid, ask, ltp = contract.get("bid"), contract.get("ask"), contract.get("ltp")
        quotes: dict[str, float | None] = {
            "bid": None if bid is None else _finite(bid, "bid"),
            "ask": None if ask is None else _finite(ask, "ask"),
            "midpoint": None if bid is None or ask is None else (_finite(bid, "bid") + _finite(ask, "ask")) / 2.0,
            "ltp": None if ltp is None else _finite(ltp, "ltp"),
        }
        analytics: dict[str, Any] = {}
        for source, market_price in quotes.items():
            if market_price is None:
                analytics[source] = {"market_price": None, "status": "unavailable", "reason": "quote_not_supplied", "iv": None, "greeks": None}
                continue
            solved = implied_volatility(market_price, spot, strike, time_years, rate, side, dividend)
            item = {"market_price": market_price, **solved, "greeks": None}
            if solved["iv"] is not None:
                item["greeks"] = calculate_greeks(spot, strike, time_years, rate, solved["iv"], side, dividend)
            analytics[source] = item
        warnings = []
        if quotes["bid"] is not None and quotes["ask"] is not None and quotes["bid"] > quotes["ask"]:
            warnings.append("crossed_or_invalid_bid_ask")
        if quotes["ltp"] is not None and quotes["bid"] is not None and quotes["ask"] is not None:
            if not quotes["bid"] <= quotes["ltp"] <= quotes["ask"]:
                warnings.append("ltp_outside_current_bid_ask; LTP analytics may reflect an older trade")
        enriched.append({**contract, "model_analytics": analytics, "analytics_warnings": warnings})

    source_warnings = list(snapshot.get("warnings") or [])
    source_warnings = [
        "Provider snapshot does not supply lot size, IV or Greeks; IV/Greeks below are model-derived, while OI changes are calculated from comparable persisted snapshots."
        if "Lot size, IV, Greeks, and OI change are not supplied" in warning else warning
        for warning in source_warnings
    ]
    if freshness["status"] == "stale":
        source_warnings.append("Persisted option-chain snapshot is stale; refresh it before using analytics for current-market research.")
    elif freshness["status"] == "unknown":
        source_warnings.append("Snapshot receipt timestamp is unavailable; freshness cannot be established.")

    return {
        **snapshot,
        "warnings": source_warnings,
        "source_warnings": source_warnings,
        "freshness": freshness,
        "contracts": enriched,
        "analytics_model": MODEL,
        "analytics_assumptions": {
            "risk_free_rate_annual_continuously_compounded": rate,
            "dividend_yield_annual_continuously_compounded": dividend,
            "time_to_expiry_convention": "ACT/365 to 15:30 Asia/Kolkata on supplied expiry date; no holiday-calendar adjustment",
            "option_style": "European",
            "greeks_units": "per underlying unit; theta per calendar day; vega and rho per one percentage point",
            "iv_solver": "bisection; volatility bracket 0.0001% to 500%",
            "as_of": (as_of or datetime.now(IST)).isoformat(),
            "source_values_are_not_overwritten": True,
        },
        "analytics_warnings": [
            "IV and Greeks are model-derived estimates, not provider-supplied values.",
            "Risk-free rate and dividend yield are assumptions and should be updated from verified sources.",
            "Expiry cutoff uses 15:30 Asia/Kolkata and does not adjust for exchange holidays.",
            "Greeks are per underlying unit because lot size is unavailable in the Kite CLI chain.",
        ],
        "paper_trading": True,
        "live_execution_enabled": False,
    }
