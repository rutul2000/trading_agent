"""Leakage-safe historical ATM implied-volatility context from stored option quotes.

Only verified prior snapshots with the same underlying, expiry, provider and
source are compared. IV is derived from valid bid/ask midpoints with the
existing European BSM model and fixed, explicit assumptions.
"""
from __future__ import annotations

from datetime import datetime, timezone
from statistics import median
from typing import Any

from .option_analytics import implied_volatility, time_to_expiry_years
from ..db import get_connection

DEFAULT_RISK_FREE_RATE = 0.06
DEFAULT_DIVIDEND_YIELD = 0.0
MIN_HISTORY_OBSERVATIONS = 20
MODEL = "black_scholes_merton_european"
QUOTE_SOURCE = "bid_ask_midpoint"


def _parse_timestamp(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None and parsed.utcoffset() is not None else None


def _atm_iv(spot: float, expiry: str, received_at: str, contracts: list[dict[str, Any]]) -> dict[str, Any]:
    as_of = _parse_timestamp(received_at)
    if as_of is None or spot <= 0:
        return {"iv": None, "reason": "invalid_snapshot_timestamp_or_spot", "strike": None, "sides": []}
    try:
        time_years = time_to_expiry_years(expiry, as_of)
    except (TypeError, ValueError):
        return {"iv": None, "reason": "invalid_expiry_or_timestamp", "strike": None, "sides": []}
    if time_years <= 0:
        return {"iv": None, "reason": "expired_contract", "strike": None, "sides": []}

    valid_strikes = sorted({
        float(item["strike"]) for item in contracts
        if item.get("strike") is not None and float(item["strike"]) > 0
        and item.get("option_type") in {"CE", "PE"}
    })
    if not valid_strikes:
        return {"iv": None, "reason": "no_valid_strikes", "strike": None, "sides": []}
    strike = min(valid_strikes, key=lambda value: (abs(value - spot), value))
    side_ivs: list[float] = []
    sides: list[str] = []
    for side in ("CE", "PE"):
        matching = [
            item for item in contracts
            if item.get("option_type") == side
            and float(item.get("strike") or 0) == strike
        ]
        if len(matching) != 1:
            continue
        item = matching[0]
        bid, ask = item.get("bid"), item.get("ask")
        if isinstance(bid, bool) or isinstance(ask, bool):
            continue
        if not isinstance(bid, (int, float)) or not isinstance(ask, (int, float)):
            continue
        if not (0 < float(bid) <= float(ask)):
            continue
        midpoint = (float(bid) + float(ask)) / 2.0
        solved = implied_volatility(
            midpoint, spot, strike, time_years,
            DEFAULT_RISK_FREE_RATE, side, DEFAULT_DIVIDEND_YIELD,
        )
        if solved.get("iv") is not None:
            side_ivs.append(float(solved["iv"]))
            sides.append(side)
    if not side_ivs:
        return {"iv": None, "reason": "no_valid_atm_midpoint_iv", "strike": strike, "sides": []}
    return {"iv": median(side_ivs), "reason": None, "strike": strike, "sides": sides}


def historical_atm_iv_context(
    snapshot: dict[str, Any],
    *,
    min_observations: int = MIN_HISTORY_OBSERVATIONS,
) -> dict[str, Any]:
    """Compare current ATM IV with strictly earlier, provenance-matched snapshots."""
    if isinstance(min_observations, bool) or not isinstance(min_observations, int) or min_observations < 2:
        raise ValueError("min_observations must be an integer of at least 2")
    required = ("underlying", "expiry", "provider", "source", "received_at", "spot", "snapshot_id")
    if any(snapshot.get(key) is None for key in required):
        return {
            "status": "unavailable", "reason": "snapshot_provenance_incomplete",
            "current_atm_iv": None, "iv_rank": None, "iv_percentile": None,
            "history_observations": 0, "minimum_observations": min_observations,
            "model": MODEL, "quote_source": QUOTE_SOURCE,
        }
    current_at = _parse_timestamp(snapshot["received_at"])
    if current_at is None:
        raise ValueError("snapshot received_at must be timezone-aware")
    if not snapshot.get("verified") or snapshot.get("data_status") not in {"live", "delayed"}:
        return {
            "status": "unavailable", "reason": "current_snapshot_not_verified_live_or_delayed",
            "current_atm_iv": None, "iv_rank": None, "iv_percentile": None,
            "history_observations": 0, "minimum_observations": min_observations,
            "model": MODEL, "quote_source": QUOTE_SOURCE,
        }
    current = _atm_iv(float(snapshot["spot"]), str(snapshot["expiry"]),
                      str(snapshot["received_at"]), snapshot.get("contracts") or [])
    base = {
        "current_atm_iv": current["iv"],
        "current_atm_iv_pct": current["iv"] * 100 if current["iv"] is not None else None,
        "atm_strike": current["strike"],
        "current_sides": current["sides"],
        "history_observations": 0,
        "minimum_observations": min_observations,
        "model": MODEL,
        "quote_source": QUOTE_SOURCE,
        "assumptions": {
            "risk_free_rate_annual_continuously_compounded": DEFAULT_RISK_FREE_RATE,
            "dividend_yield_annual_continuously_compounded": DEFAULT_DIVIDEND_YIELD,
            "time_to_expiry": "ACT/365 to 15:30 Asia/Kolkata; no holiday-calendar adjustment",
            "history_policy": "same underlying, exact expiry, provider and source; verified live/delayed snapshots strictly earlier than current",
            "percentile_policy": "percentage of prior observations less than or equal to current ATM IV",
            "rank_policy": "(current IV - prior minimum) / (prior maximum - prior minimum) * 100",
        },
    }
    if current["iv"] is None:
        return {**base, "status": "unavailable", "reason": current["reason"],
                "iv_rank": None, "iv_percentile": None}

    with get_connection() as con:
        headers = con.execute(
            """SELECT id, spot, expiry, received_at
               FROM option_chain_snapshots
               WHERE underlying=? AND expiry=? AND provider=? AND source=?
                 AND verified=1 AND data_status IN ('live', 'delayed')
                 AND received_at < ?
               ORDER BY received_at ASC, id ASC""",
            (snapshot["underlying"], snapshot["expiry"], snapshot["provider"],
             snapshot["source"], snapshot["received_at"]),
        ).fetchall()
        observations: list[tuple[str, float]] = []
        seen_timestamps: set[str] = set()
        for header in headers:
            # A single observation per receipt timestamp avoids duplicate weighting.
            stamp = str(header["received_at"])
            if stamp in seen_timestamps:
                continue
            seen_timestamps.add(stamp)
            rows = con.execute(
                """SELECT strike, option_type, bid, ask
                   FROM option_contract_snapshots WHERE snapshot_id=?""",
                (header["id"],),
            ).fetchall()
            derived = _atm_iv(float(header["spot"]), str(header["expiry"]), stamp,
                              [dict(row) for row in rows])
            if derived["iv"] is not None:
                observations.append((stamp, float(derived["iv"])))

    values = [value for _, value in observations]
    base["history_observations"] = len(values)
    base["history_start"] = observations[0][0] if observations else None
    base["history_end"] = observations[-1][0] if observations else None
    if len(values) < min_observations:
        return {**base, "status": "insufficient_history",
                "reason": "not_enough_comparable_prior_iv_observations",
                "iv_rank": None, "iv_percentile": None}
    low, high = min(values), max(values)
    if high - low <= 1e-10:
        return {**base, "status": "unavailable", "reason": "degenerate_historical_iv_range",
                "iv_rank": None, "iv_percentile": sum(v <= current["iv"] for v in values) / len(values) * 100}
    rank = (current["iv"] - low) / (high - low) * 100.0
    return {
        **base, "status": "ok", "reason": None,
        "iv_rank": max(0.0, min(100.0, rank)),
        "iv_percentile": sum(value <= current["iv"] for value in values) / len(values) * 100.0,
        "historical_min_iv": low, "historical_max_iv": high,
    }
