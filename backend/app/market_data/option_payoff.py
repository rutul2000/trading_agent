"""Verified Kite instrument-master enrichment and expiry payoff analytics.

All payoff calculations are deterministic expiry scenarios, before costs and
settlement/tax effects. Lot-level values are withheld unless an exact contract
match is joined to a fresh, non-stale Kite instrument master record.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
import math
from typing import Any

from .option_analytics import IST, time_to_expiry_years
from .exchange_calendar import inspect_trading_date, previous_trading_day


def _finite(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be finite numeric")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be finite numeric") from exc
    if not math.isfinite(number):
        raise ValueError(f"{field} must be finite numeric")
    return number


def normalize_option_instrument_metadata(
    record: dict[str, Any],
    cache_info: dict[str, Any],
    *,
    as_of: datetime | None = None,
    max_age_seconds: int = 36 * 60 * 60,
) -> dict[str, Any]:
    """Validate one Kite master row and its cache freshness/provenance."""
    if not isinstance(record, dict) or not isinstance(cache_info, dict):
        raise ValueError("record and cache_info must be objects")
    if isinstance(max_age_seconds, bool) or not isinstance(max_age_seconds, int) or not 60 <= max_age_seconds <= 7 * 86400:
        raise ValueError("max_age_seconds must be between 60 seconds and 7 days")
    reference = as_of or datetime.now(timezone.utc)
    if reference.tzinfo is None or reference.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")

    modified = cache_info.get("modified_unix_seconds")
    try:
        modified_at = datetime.fromtimestamp(float(modified), tz=timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return {"status": "unavailable", "reason": "instrument_master_timestamp_missing_or_invalid",
                "verified": False, "metadata": None}
    age = (reference.astimezone(timezone.utc) - modified_at).total_seconds()
    if (cache_info.get("exists") is not True or cache_info.get("stale") is not False
            or age < 0 or age > max_age_seconds):
        return {"status": "unavailable", "reason": "instrument_master_cache_stale_or_unverified",
                "verified": False, "metadata": None, "cache_age_seconds": round(age, 3)}

    exchange = str(record.get("exchange") or "").upper()
    segment = str(record.get("segment") or "").upper()
    instrument_type = str(record.get("instrument_type") or "").upper()
    tradingsymbol = str(record.get("tradingsymbol") or "").strip().upper()
    underlying = str(record.get("name") or "").strip().upper()
    try:
        expiry = date.fromisoformat(str(record.get("expiry"))).isoformat()
        strike = _finite(record.get("strike"), "strike")
        lot_size_raw = record.get("lot_size")
        tick_size = _finite(record.get("tick_size"), "tick_size")
        token = int(record.get("instrument_token"))
        lot_size = int(lot_size_raw)
    except (TypeError, ValueError, OverflowError):
        return {"status": "unavailable", "reason": "instrument_master_row_incomplete",
                "verified": False, "metadata": None}
    if (exchange not in {"NFO", "BFO"} or instrument_type not in {"CE", "PE"}
            or not tradingsymbol or not underlying or strike <= 0
            or lot_size <= 0 or tick_size <= 0 or token <= 0
            or float(lot_size_raw) != lot_size):
        return {"status": "unavailable", "reason": "instrument_master_row_invalid",
                "verified": False, "metadata": None}
    if segment and not segment.endswith("OPT"):
        return {"status": "unavailable", "reason": "instrument_master_segment_not_options",
                "verified": False, "metadata": None}
    metadata = {
        "instrument_key": f"{exchange}:{tradingsymbol}",
        "tradingsymbol": tradingsymbol,
        "exchange": exchange,
        "segment": segment or None,
        "underlying": underlying,
        "expiry": expiry,
        "strike": strike,
        "option_type": instrument_type,
        "instrument_token": token,
        "lot_size": lot_size,
        "tick_size": tick_size,
        "source": "zerodha_kite_cli_daily_instrument_master",
        "source_modified_at": modified_at.isoformat(),
        "verified": True,
    }
    return {"status": "ok", "reason": None, "verified": True, "metadata": metadata,
            "cache_age_seconds": round(age, 3), "max_age_seconds": max_age_seconds}


def match_option_instrument(candidate: dict[str, Any], metadata_result: dict[str, Any]) -> dict[str, Any]:
    """Join screening candidate to metadata only on exact identity fields."""
    metadata = (metadata_result or {}).get("metadata")
    if (not isinstance(candidate, dict) or not isinstance(metadata, dict)
            or metadata_result.get("status") != "ok" or metadata.get("verified") is not True):
        return {"status": "unavailable", "reason": "verified_instrument_metadata_unavailable",
                "metadata": None}
    try:
        strike_matches = _finite(candidate.get("strike"), "candidate strike") == metadata["strike"]
    except ValueError:
        strike_matches = False
    checks = {
        "instrument_key": str(candidate.get("instrument_key") or "").upper() == metadata["instrument_key"],
        "expiry": str(candidate.get("expiry")) == metadata["expiry"],
        "strike": strike_matches,
        "option_type": str(candidate.get("option_type") or "").upper() == metadata["option_type"],
    }
    if not all(checks.values()):
        return {"status": "mismatch", "reason": "instrument_identity_mismatch",
                "identity_checks": checks, "metadata": None}
    return {"status": "ok", "reason": None, "identity_checks": checks, "metadata": metadata}


def expiry_profile(
    expiry: str, *, as_of: datetime | None = None,
    exchange: str | None = None, segment: str = "FO",
) -> dict[str, Any]:
    """Describe time remaining to the documented 15:30 IST expiry convention.

    Does not label weekly/monthly or change the listed contract expiry. A
    versioned exchange calendar is attached when an exact exchange/segment
    calendar is available; otherwise calendar status remains unknown.
    """
    reference = as_of or datetime.now(IST)
    if reference.tzinfo is None or reference.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")
    expiry_date = date.fromisoformat(expiry)
    years = time_to_expiry_years(expiry_date, reference)
    seconds = years * 365.0 * 24.0 * 60.0 * 60.0
    calendar_exchange = {"NFO": "NSE", "BFO": "BSE"}.get(
        str(exchange or "").strip().upper(), str(exchange or "").strip().upper()
    )
    calendar = (
        inspect_trading_date(calendar_exchange, expiry_date, segment=segment)
        if calendar_exchange else {
            "status": "unknown", "is_trading_day": None,
            "reason": "exchange_not_supplied",
        }
    )
    prior_session = None
    if calendar.get("status") == "holiday":
        prior_session = previous_trading_day(calendar_exchange, expiry_date, segment=segment)
    special_session = calendar.get("status") == "special_session"
    return {
        "expiry": expiry_date.isoformat(),
        "as_of": reference.isoformat(),
        "time_to_expiry_years_act_365": years,
        "time_to_expiry_days": seconds / 86400.0,
        "calendar_days_remaining": (expiry_date - reference.astimezone(IST).date()).days,
        "status": "expired" if seconds <= 0 else "expiry_day" if expiry_date == reference.astimezone(IST).date() else "upcoming",
        "cutoff_convention": "15:30 Asia/Kolkata",
        "cutoff_status": "special_session_timings_not_yet_published" if special_session else "model_convention",
        "exchange": calendar_exchange or None,
        "segment": segment,
        "exchange_calendar": calendar,
        "previous_trading_day_candidate": prior_session,
        "expiry_date_adjustment_applied": False,
        "holiday_adjustment": "not applied; listed expiry remains the exact verified instrument-master date",
        "weekly_or_monthly_classification": None,
    }


def calculate_expiry_payoff(
    candidate: dict[str, Any],
    metadata_result: dict[str, Any],
    *,
    position: str = "long",
    lots: int = 1,
    scenario_spot_prices: list[float] | None = None,
    as_of: datetime | None = None,
) -> dict[str, Any]:
    """Calculate long/short expiry P&L per unit and per verified lot."""
    joined = match_option_instrument(candidate, metadata_result)
    if joined["status"] != "ok":
        return {"status": joined["status"], "reason": joined["reason"],
                "per_unit": None, "per_lot": None, "scenarios": [],
                "paper_trading": True, "live_execution_enabled": False}
    side = str(candidate["option_type"]).upper()
    position = str(position).lower()
    if position not in {"long", "short"}:
        raise ValueError("position must be long or short")
    if isinstance(lots, bool) or not isinstance(lots, int) or not 1 <= lots <= 100000:
        raise ValueError("lots must be an integer between 1 and 100000")
    strike = _finite(candidate["strike"], "strike")
    premium = _finite(candidate.get("midpoint"), "midpoint")
    if premium <= 0:
        raise ValueError("midpoint premium must be positive")
    lot_size = joined["metadata"]["lot_size"]
    quantity = lot_size * lots
    breakeven = strike + premium if side == "CE" else strike - premium
    max_loss_per_unit = premium if position == "long" else (
        max(strike - premium, 0.0) if side == "PE" else None
    )
    max_profit_per_unit = (
        None if side == "CE" and position == "long"
        else (max(strike - premium, 0.0) if side == "PE" and position == "long" else premium)
    )
    scenarios = []
    for raw_spot in scenario_spot_prices or []:
        scenario_spot = _finite(raw_spot, "scenario_spot_price")
        if scenario_spot < 0:
            raise ValueError("scenario spot prices cannot be negative")
        intrinsic = max(scenario_spot - strike, 0.0) if side == "CE" else max(strike - scenario_spot, 0.0)
        pnl_per_unit = intrinsic - premium if position == "long" else premium - intrinsic
        scenarios.append({
            "expiry_spot": scenario_spot,
            "intrinsic_value_per_unit": intrinsic,
            "pnl_per_unit_before_costs": pnl_per_unit,
            "pnl_per_lot_before_costs": pnl_per_unit * lot_size,
            "pnl_for_requested_lots_before_costs": pnl_per_unit * quantity,
        })
    return {
        "status": "ok", "reason": None, "underlying": joined["metadata"]["underlying"],
        "instrument_key": joined["metadata"]["instrument_key"], "expiry": joined["metadata"]["expiry"],
        "expiry_profile": expiry_profile(
            joined["metadata"]["expiry"], as_of=as_of,
            exchange=joined["metadata"]["exchange"], segment="FO",
        ),
        "strike": strike, "option_type": side, "position": position,
        "instrument_metadata": joined["metadata"],
        "per_unit": {
            "premium": premium, "breakeven_at_expiry": breakeven,
            "max_loss": max_loss_per_unit, "max_profit": max_profit_per_unit,
            "payoff_basis": "expiry intrinsic value less/plus midpoint premium; before costs",
        },
        "per_lot": {
            "lot_size": lot_size, "lots": lots, "quantity": quantity,
            "premium_value": premium * quantity,
            "max_loss": None if max_loss_per_unit is None else max_loss_per_unit * quantity,
            "max_profit": None if max_profit_per_unit is None else max_profit_per_unit * quantity,
            "unbounded_risk": side == "CE" and position == "short",
        },
        "scenarios": scenarios,
        "assumptions": {
            "premium_source": "observed bid_ask midpoint from screened snapshot",
            "expiry_payoff": "European intrinsic value at expiry",
            "costs_and_taxes_included": False,
            "early_exercise_or_assignment": "not modelled",
            "expiry_calendar_adjustment": "not applied; uses verified listed expiry date",
        },
        "paper_trading": True, "live_execution_enabled": False,
    }
