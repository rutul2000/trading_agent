"""Historical, observation-backed validation of stored option-chain snapshots.

This is a research markout, not a fill simulator. Entry/exit marks use observed
LTPs, expiry intrinsic value uses a verified expiry-session spot observation,
and all costs/fills are explicitly excluded. No missing history is synthesized.
"""
from __future__ import annotations

import math
from bisect import bisect_right
from collections import defaultdict
from datetime import date, datetime, time
from statistics import mean, median
from typing import Any
from zoneinfo import ZoneInfo

from ..db import get_connection
from .option_analytics import calculate_greeks, implied_volatility, time_to_expiry_years

IST = ZoneInfo("Asia/Kolkata")
EXPIRY_CUTOFF = time(15, 30)
RISK_FREE_RATE = 0.06
DIVIDEND_YIELD = 0.0


def _timestamp(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(IST)


def _finite_positive(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def _contract_iv_and_theta(
    contract: dict[str, Any], spot: float, expiry: str, as_of: datetime
) -> tuple[float | None, float | None]:
    bid = _finite_positive(contract.get("bid"))
    ask = _finite_positive(contract.get("ask"))
    strike = _finite_positive(contract.get("strike"))
    side = str(contract.get("option_type") or "").upper()
    if bid is None or ask is None or ask < bid or strike is None or side not in {"CE", "PE"}:
        return None, None
    years = time_to_expiry_years(expiry, as_of)
    if years <= 0:
        return None, None
    solved = implied_volatility(
        (bid + ask) / 2.0, spot, strike, years,
        RISK_FREE_RATE, side, DIVIDEND_YIELD,
    )
    iv = solved.get("iv")
    if iv is None:
        return None, None
    greeks = calculate_greeks(
        spot, strike, years, RISK_FREE_RATE, float(iv), side, DIVIDEND_YIELD
    )
    return float(iv), float(greeks["theta_per_day"])


def _summary(samples: list[dict[str, Any]]) -> dict[str, Any]:
    if not samples:
        return {"sample_count": 0, "win_rate_pct": None, "mean_return_pct": None,
                "median_return_pct": None, "mean_pnl_per_unit": None,
                "profit_factor": None, "mean_premium_markout_pct": None,
                "mean_iv_change_points": None, "mean_theta_run_rate_per_day": None}
    returns = [float(item["expiry_return_pct_before_costs"]) for item in samples]
    pnls = [float(item["expiry_pnl_per_unit_before_costs"]) for item in samples]
    gains = sum(value for value in pnls if value > 0)
    losses = abs(sum(value for value in pnls if value < 0))
    markouts = [float(item["premium_markout_pct"]) for item in samples
                if item["premium_markout_pct"] is not None]
    iv_changes = [float(item["iv_change_points"]) for item in samples
                  if item["iv_change_points"] is not None]
    thetas = [float(item["entry_theta_per_day"]) for item in samples
              if item["entry_theta_per_day"] is not None]
    return {
        "sample_count": len(samples),
        "win_rate_pct": sum(value > 0 for value in pnls) / len(pnls) * 100.0,
        "mean_return_pct": mean(returns),
        "median_return_pct": median(returns),
        "mean_pnl_per_unit": mean(pnls),
        "profit_factor": gains / losses if losses > 0 else (None if gains == 0 else "unbounded"),
        "mean_premium_markout_pct": mean(markouts) if markouts else None,
        "mean_iv_change_points": mean(iv_changes) if iv_changes else None,
        "mean_theta_run_rate_per_day": mean(thetas) if thetas else None,
    }


def validate_historical_option_expiries(
    underlying: str,
    expiry: str | None = None,
    *,
    max_entry_snapshots: int = 500,
    min_samples: int = 5,
) -> dict[str, Any]:
    """Evaluate observed option premiums against observed expiry-session intrinsic.

    Each eligible stored snapshot/contract is an entry observation. A verified
    spot observation from the same expiry date, no later than 15:30 IST, is
    required. The last observed contract quote before the cutoff supplies a
    separate premium markout. This deliberately does not label LTP as a fill
    or expiry-session spot as the official exchange settlement price.
    """
    normalized = str(underlying or "").strip().upper()
    if not normalized:
        raise ValueError("underlying is required")
    if isinstance(max_entry_snapshots, bool) or not isinstance(max_entry_snapshots, int) or not 1 <= max_entry_snapshots <= 5000:
        raise ValueError("max_entry_snapshots must be between 1 and 5000")
    if isinstance(min_samples, bool) or not isinstance(min_samples, int) or not 1 <= min_samples <= 10000:
        raise ValueError("min_samples must be between 1 and 10000")
    if expiry is not None:
        try:
            date.fromisoformat(expiry)
        except (TypeError, ValueError) as exc:
            raise ValueError("expiry must be YYYY-MM-DD") from exc

    with get_connection() as con:
        tables = {row["name"] for row in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()}
        if not {"option_chain_snapshots", "option_contract_snapshots"}.issubset(tables):
            return {
                "status": "unavailable", "reason": "option_snapshot_history_not_initialized",
                "underlying": normalized, "expiries": [], "paper_trading": True,
                "live_execution_enabled": False,
            }
        sql = """SELECT id, underlying, expiry, spot, provider, source, received_at,
                        data_status, verified
                 FROM option_chain_snapshots
                 WHERE underlying=? AND verified=1 AND data_status IN ('live','delayed')"""
        params: list[Any] = [normalized]
        if expiry:
            sql += " AND expiry=?"
            params.append(expiry)
        sql += " ORDER BY expiry ASC, received_at ASC, id ASC"
        headers = [dict(row) for row in con.execute(sql, params).fetchall()]
        by_expiry: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for header in headers:
            stamp = _timestamp(header.get("received_at"))
            if stamp is not None and _finite_positive(header.get("spot")) is not None:
                header["_stamp"] = stamp
                by_expiry[str(header["expiry"])].append(header)

        expiry_results = []
        for expiry_date, history in sorted(by_expiry.items()):
            try:
                cutoff = datetime.combine(date.fromisoformat(expiry_date), EXPIRY_CUTOFF, tzinfo=IST)
            except ValueError:
                continue
            expiry_headers = [
                item for item in history
                if item["_stamp"].date().isoformat() == expiry_date
                and item["_stamp"] <= cutoff
            ]
            if not expiry_headers:
                expiry_results.append({
                    "expiry": expiry_date, "status": "unavailable",
                    "reason": "verified_expiry_session_spot_observation_missing",
                    "sample_count": 0, "metrics": _summary([]),
                })
                continue
            expiry_header = expiry_headers[-1]
            # Keep the terminal observation and all entry/markout observations
            # within one provider/source lineage; never splice data feeds.
            history = [
                item for item in history
                if item["provider"] == expiry_header["provider"]
                and item["source"] == expiry_header["source"]
            ]
            # Load all contracts for this expiry in one query. This avoids an
            # N-snapshots x N-contracts query pattern on large stored histories.
            contract_rows = con.execute(
                """SELECT c.snapshot_id, c.instrument_key, c.strike, c.option_type,
                          c.ltp, c.bid, c.ask
                   FROM option_contract_snapshots c
                   JOIN option_chain_snapshots s ON s.id=c.snapshot_id
                   WHERE s.underlying=? AND s.expiry=? AND s.provider=? AND s.source=?
                     AND s.verified=1 AND s.data_status IN ('live','delayed')
                   ORDER BY s.received_at ASC, s.id ASC""",
                (normalized, expiry_date, expiry_header["provider"], expiry_header["source"]),
            ).fetchall()
            contracts_by_snapshot: dict[int, list[dict[str, Any]]] = defaultdict(list)
            contracts_by_snapshot_and_key: dict[int, dict[str, dict[str, Any]]] = defaultdict(dict)
            for row in contract_rows:
                item = dict(row)
                sid = int(item.pop("snapshot_id"))
                contracts_by_snapshot[sid].append(item)
                contracts_by_snapshot_and_key[sid][str(item["instrument_key"])] = item
            expiry_contracts = contracts_by_snapshot_and_key.get(int(expiry_header["id"]), {})
            quote_history: dict[str, list[tuple[datetime, dict[str, Any], dict[str, Any]]]] = defaultdict(list)
            for quote_header in history:
                for quote_contract in contracts_by_snapshot.get(int(quote_header["id"]), []):
                    quote_history[str(quote_contract["instrument_key"])].append(
                        (quote_header["_stamp"], quote_header, quote_contract)
                    )
            quote_timestamps = {
                key: [item[0] for item in quotes]
                for key, quotes in quote_history.items()
            }

            eligible = [item for item in history if item["_stamp"] < cutoff]
            eligible = eligible[-max_entry_snapshots:]
            samples: list[dict[str, Any]] = []
            for entry_header in eligible:
                entry_id = int(entry_header["id"])
                entry_contracts = contracts_by_snapshot.get(entry_id, [])
                for contract in entry_contracts:
                    key = str(contract["instrument_key"])
                    terminal = expiry_contracts.get(key)
                    premium = _finite_positive(contract.get("ltp"))
                    strike = _finite_positive(contract.get("strike"))
                    side = str(contract.get("option_type") or "").upper()
                    if terminal is None or premium is None or strike is None or side not in {"CE", "PE"}:
                        continue
                    terminal_strike = _finite_positive(terminal.get("strike"))
                    if terminal_strike is None or terminal.get("option_type") != side or terminal_strike != strike:
                        continue
                    intrinsic = max(
                        float(expiry_header["spot"]) - strike, 0.0
                    ) if side == "CE" else max(strike - float(expiry_header["spot"]), 0.0)
                    pnl = intrinsic - premium
                    iv, theta = _contract_iv_and_theta(
                        contract, float(entry_header["spot"]), expiry_date, entry_header["_stamp"]
                    )
                    quotes = quote_history.get(key, [])
                    stamps = quote_timestamps.get(key, [])
                    first_later = bisect_right(stamps, entry_header["_stamp"])
                    last_before_cutoff = bisect_right(stamps, cutoff)
                    markout_pct = None
                    iv_change_points = None
                    exit_header = None
                    iv_observation_at = None
                    if first_later < last_before_cutoff:
                        _, exit_header, exit_contract = quotes[last_before_cutoff - 1]
                        exit_ltp = _finite_positive(exit_contract.get("ltp"))
                        if exit_ltp is not None:
                            markout_pct = (exit_ltp - premium) / premium * 100.0
                        # Use the last later quote with a solvable IV; the final
                        # expiry-near quote can sit at intrinsic and be unsolvable.
                        for quote_index in range(last_before_cutoff - 1, first_later - 1, -1):
                            quote_stamp, iv_header, iv_contract = quotes[quote_index]
                            exit_iv, _ = _contract_iv_and_theta(
                                iv_contract, float(iv_header["spot"]), expiry_date, quote_stamp
                            )
                            if exit_iv is not None:
                                iv_observation_at = iv_header["received_at"]
                                if iv is not None:
                                    iv_change_points = (exit_iv - iv) * 100.0
                                break
                    days = max(0.0, (cutoff - entry_header["_stamp"]).total_seconds() / 86400.0)
                    samples.append({
                        "instrument_key": key, "option_type": side, "strike": strike,
                        "entry_snapshot_id": entry_id,
                        "entry_received_at": entry_header["received_at"],
                        "entry_premium_ltp": premium,
                        "entry_spot": float(entry_header["spot"]),
                        "expiry_observed_spot": float(expiry_header["spot"]),
                        "expiry_intrinsic_per_unit": intrinsic,
                        "expiry_pnl_per_unit_before_costs": pnl,
                        "expiry_return_pct_before_costs": pnl / premium * 100.0,
                        "premium_markout_pct": markout_pct,
                        "markout_snapshot_id": exit_header["id"] if exit_header else None,
                        "iv_at_entry": iv,
                        "iv_change_points": iv_change_points,\n                        "iv_comparison_observed_at": iv_observation_at,
                        "entry_theta_per_day": theta,
                        "linear_theta_run_rate_sensitivity": theta * days if theta is not None else None,
                        "calendar_days_to_expiry_cutoff": days,
                    })

            by_side: dict[str, list[dict[str, Any]]] = defaultdict(list)
            for sample in samples:
                by_side[sample["option_type"]].append(sample)
            expiry_results.append({
                "expiry": expiry_date,
                "status": "ok" if len(samples) >= min_samples else "insufficient_samples",
                "reason": None if len(samples) >= min_samples else "below_minimum_sample_count",
                "sample_count": len(samples),
                "expiry_spot_observation": {
                    "snapshot_id": expiry_header["id"],
                    "received_at": expiry_header["received_at"],
                    "spot": float(expiry_header["spot"]),
                    "provider": expiry_header["provider"],
                    "source": expiry_header["source"],
                    "settlement_reference": "observed expiry-session spot proxy; not verified official settlement",
                },
                "metrics": _summary(samples),
                "by_option_type": {side: _summary(values) for side, values in sorted(by_side.items())},
                "samples": samples[:500],\n                "samples_truncated": len(samples) > 500,
                "sample_policy": "each eligible stored snapshot/contract is an entry observation; repeated observations of one contract are overlapping and not statistically independent",
            })

    total_samples = sum(item["sample_count"] for item in expiry_results)
    has_expiry_spot = any(item.get("expiry_spot_observation") for item in expiry_results)
    overall_status = "ok" if total_samples >= min_samples else (
        "insufficient_history" if has_expiry_spot else "unavailable"
    )
    overall_reason = None if overall_status == "ok" else (
        "below_minimum_sample_count" if has_expiry_spot else "verified_expiry_session_spot_history_unavailable"
    )
    return {
        "status": overall_status,
        "reason": overall_reason,
        "underlying": normalized,
        "expiries_evaluated": len(expiry_results),
        "sample_count": total_samples,
        "minimum_samples": min_samples,
        "expiries": expiry_results,
        "methodology": {
            "entry_mark": "observed contract LTP; not a simulated or guaranteed fill",
            "exit_mark": "last later observed contract LTP before expiry cutoff",
            "expiry_outcome": "intrinsic value using last verified live/delayed spot snapshot received on expiry date at or before 15:30 IST",
            "theta": "entry-time BSM theta per calendar day and linear run-rate sensitivity; not realized theta attribution",
            "iv": "entry BSM IV compared with the last later valid bid/ask-midpoint IV observation before expiry cutoff; fixed 6% continuously compounded rate and 0% dividend yield",
            "costs": "excluded; gross per-unit outcomes only, before brokerage, taxes, exchange charges, spread impact and slippage",
            "statistical_caveat": "snapshot/contract observations overlap and are not independent trades; use chronological grouped walk-forward validation before drawing performance conclusions",
            "official_settlement": "not claimed; exchange settlement price is not inferred from the stored spot observation",
        },
        "paper_trading": True,
        "live_execution_enabled": False,
        "execution_enabled": False,
    }
