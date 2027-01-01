"""Research-only options strategy ranking with expiry-aware risk/reward controls.

Only long CE/PE candidates are considered so premium is the defined per-unit
risk. Scores are relative screening heuristics, never probabilities or expected
returns. Scenario analysis is a deterministic sensitivity, not a forecast.
"""
from __future__ import annotations

from datetime import datetime
import math
from typing import Any, Mapping

from ..strategy_engines.core import EngineSignal, finite_number
from .option_payoff import expiry_profile
from .option_analytics import IST

DEFAULT_MAX_SPREAD_PCT = 2.0
DEFAULT_THETA_HORIZON_DAYS = 2.0
DEFAULT_MAX_THETA_BURN_PCT = 25.0
DEFAULT_MAX_IV_RANK = 85.0
DEFAULT_SCENARIO_MOVE_PCT = 1.0
DEFAULT_MIN_SCENARIO_REWARD_RISK = 0.25


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def _risk_metrics(
    item: Mapping[str, Any], *, spot: float, direction: str,
    iv_rank: float | None, theta_horizon_days: float,
    max_theta_burn_pct: float, max_iv_rank: float,
    scenario_move_pct: float, min_scenario_reward_risk: float,
    as_of: datetime | None,
) -> tuple[dict[str, Any] | None, str | None]:
    """Return auditable expiry/time/theta/IV/scenario metrics or a rejection reason."""
    expiry = str(item.get("expiry") or "")
    instrument_key = str(item.get("instrument_key") or "").upper()
    exchange = instrument_key.split(":", 1)[0] if ":" in instrument_key else None
    try:
        profile = expiry_profile(expiry, as_of=as_of, exchange=exchange, segment="FO")
    except (TypeError, ValueError):
        return None, "invalid_expiry"
    remaining_days = finite_number(profile.get("time_to_expiry_days"))
    if remaining_days is None or remaining_days <= 0 or profile.get("status") == "expired":
        return None, "expired_or_non_positive_time_to_expiry"

    premium = finite_number(item.get("midpoint"))
    strike = finite_number(item.get("strike"))
    side = str(item.get("option_type") or "").upper()
    greeks = item.get("greeks_per_unit") or {}
    theta = finite_number(greeks.get("theta_per_day"))
    vega = finite_number(greeks.get("vega_per_vol_point"))
    iv = finite_number(item.get("iv"))
    if premium is None or premium <= 0 or strike is None or strike <= 0 or theta is None or iv is None:
        return None, "missing_required_risk_inputs"
    if side not in {"CE", "PE"}:
        return None, "invalid_option_side"

    effective_horizon = min(theta_horizon_days, remaining_days)
    # Theta is a local model sensitivity, not a linear forecast. This is a
    # transparent stress proxy capped at time remaining, not an expected loss.
    theta_decay = max(0.0, -theta) * effective_horizon
    theta_burn_pct = theta_decay / premium * 100.0
    if theta_burn_pct > max_theta_burn_pct:
        return None, "theta_decay_burden_above_limit"
    if iv_rank is not None and iv_rank >= max_iv_rank:
        return None, "historical_iv_rank_above_limit"

    breakeven = strike + premium if side == "CE" else strike - premium
    breakeven_move_pct = ((breakeven - spot) / spot * 100.0)
    signed_move = scenario_move_pct / 100.0
    scenario_spot = spot * (1.0 + signed_move if direction == "BULLISH" else 1.0 - signed_move)
    intrinsic = max(scenario_spot - strike, 0.0) if side == "CE" else max(strike - scenario_spot, 0.0)
    scenario_pnl = intrinsic - premium
    scenario_reward_risk = max(0.0, scenario_pnl) / premium
    if scenario_reward_risk < min_scenario_reward_risk:
        return None, "expiry_scenario_reward_risk_below_limit"

    # First-order vega sensitivity for a 5-vol-point IV contraction. This is
    # a stress estimate only; it omits gamma/volga and is not a price target.
    vega_down_5pt = None if vega is None else -vega * 5.0
    theta_after_horizon_estimate = premium - theta_decay
    risk_adjustment = min(30.0, theta_burn_pct * 0.5)
    if iv_rank is not None:
        risk_adjustment += min(20.0, max(0.0, iv_rank - 50.0) * 0.4)
    risk_adjusted_score = _clamp(100.0 - risk_adjustment) / 100.0

    return {
        "expiry_profile": profile,
        "time_to_expiry_days": round(remaining_days, 4),
        "breakeven_at_expiry": round(breakeven, 4),
        "breakeven_move_pct_from_spot": round(breakeven_move_pct, 4),
        "theta_horizon_days_assessed": round(effective_horizon, 4),
        "theta_decay_stress_per_unit": round(theta_decay, 4),
        "theta_burn_pct_of_premium": round(theta_burn_pct, 4),
        "premium_after_theta_stress_per_unit": round(theta_after_horizon_estimate, 4),
        "iv_rank": iv_rank,
        "iv_rank_limit": max_iv_rank,
        "vega_pnl_for_5_vol_point_contraction_per_unit": (
            None if vega_down_5pt is None else round(vega_down_5pt, 4)
        ),
        "scenario": {
            "type": "expiry_intrinsic_value_sensitivity_not_forecast",
            "direction": direction,
            "underlying_move_pct": scenario_move_pct,
            "expiry_spot": round(scenario_spot, 4),
            "pnl_per_unit_before_costs": round(scenario_pnl, 4),
            "reward_to_premium_risk": round(scenario_reward_risk, 4),
            "minimum_reward_to_risk": min_scenario_reward_risk,
        },
        "risk_adjustment_points": round(risk_adjustment, 4),
        "risk_adjusted_score_factor": round(risk_adjusted_score, 4),
        "interpretation": (
            "Expiry payoff scenario is a deterministic sensitivity, not a forecast. "
            "Theta and vega are local Black-Scholes model sensitivities, not expected P&L."
        ),
    }, None


def evaluate_options_strategy(
    engine_input: Mapping[str, Any],
    signal: EngineSignal,
    *,
    max_spread_pct: float = DEFAULT_MAX_SPREAD_PCT,
    min_direction_score: float = 20.0,
    min_data_quality: float = 0.25,
    limit: int = 5,
    theta_horizon_days: float = DEFAULT_THETA_HORIZON_DAYS,
    max_theta_burn_pct: float = DEFAULT_MAX_THETA_BURN_PCT,
    max_iv_rank: float = DEFAULT_MAX_IV_RANK,
    scenario_move_pct: float = DEFAULT_SCENARIO_MOVE_PCT,
    min_scenario_reward_risk: float = DEFAULT_MIN_SCENARIO_REWARD_RISK,
    as_of: datetime | None = None,
) -> dict[str, Any]:
    """Rank defined-risk long option candidates after expiry-aware risk gates."""
    if not math.isfinite(max_spread_pct) or max_spread_pct <= 0:
        raise ValueError("max_spread_pct must be finite and positive")
    if not 0 <= min_direction_score <= 100 or not 0 <= min_data_quality <= 1:
        raise ValueError("strategy thresholds are outside their valid ranges")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 20:
        raise ValueError("limit must be between 1 and 20")
    numeric_thresholds = (theta_horizon_days, max_theta_burn_pct, max_iv_rank,
                          scenario_move_pct, min_scenario_reward_risk)
    if not all(math.isfinite(value) for value in numeric_thresholds):
        raise ValueError("risk thresholds must be finite")
    if (theta_horizon_days <= 0 or not 0 <= max_theta_burn_pct <= 100
            or not 0 < max_iv_rank <= 100 or not 0 < scenario_move_pct <= 25
            or not 0 <= min_scenario_reward_risk <= 20):
        raise ValueError("expiry-aware risk thresholds are outside their valid ranges")
    if as_of is not None and (as_of.tzinfo is None or as_of.utcoffset() is None):
        raise ValueError("as_of must be timezone-aware")

    base = {
        "underlying": engine_input.get("underlying"),
        "expiry": engine_input.get("expiry"),
        "spot": finite_number(engine_input.get("spot")),
        "directional_score": signal.score,
        "directional_confidence": signal.confidence,
        "directional_data_quality": signal.data_quality,
        "paper_trading": True,
        "live_execution_enabled": False,
        "execution_enabled": False,
    }
    if not engine_input.get("chain_fresh"):
        return {**base, "status": "blocked", "reason": "chain_not_fresh_verified",
                "direction": "HOLD", "candidates": [], "rejected_counts": {}}
    screening = engine_input.get("contract_screening") or {}
    if screening.get("status") != "ok":
        return {**base, "status": "blocked", "reason": "contract_screening_unavailable",
                "direction": "HOLD", "candidates": [], "rejected_counts": {}}
    if signal.data_quality < min_data_quality:
        return {**base, "status": "blocked", "reason": "insufficient_directional_data_quality",
                "direction": "HOLD", "candidates": [], "rejected_counts": {}}
    if abs(signal.score) < min_direction_score:
        return {**base, "status": "no_candidate", "reason": "directional_signal_below_threshold",
                "direction": "HOLD", "candidates": [], "rejected_counts": {}}
    spot = finite_number(engine_input.get("spot"))
    if spot is None or spot <= 0:
        return {**base, "status": "blocked", "reason": "invalid_underlying_spot",
                "direction": "HOLD", "candidates": [], "rejected_counts": {}}

    direction = "BULLISH" if signal.score > 0 else "BEARISH"
    desired_side = "CE" if direction == "BULLISH" else "PE"
    raw_candidates = screening.get("call_candidates" if desired_side == "CE" else "put_candidates") or []
    iv_rank = finite_number(engine_input.get("iv_rank"))
    candidates: list[dict[str, Any]] = []
    rejected = {
        "invalid_candidate": 0, "spread_above_limit": 0, "missing_greeks": 0,
        "expired_or_non_positive_time_to_expiry": 0, "invalid_expiry": 0,
        "missing_required_risk_inputs": 0, "theta_decay_burden_above_limit": 0,
        "historical_iv_rank_above_limit": 0, "expiry_scenario_reward_risk_below_limit": 0,
    }
    for item in raw_candidates:
        if not isinstance(item, Mapping):
            rejected["invalid_candidate"] += 1
            continue
        strike = finite_number(item.get("strike"))
        premium = finite_number(item.get("midpoint"))
        spread = finite_number(item.get("spread_pct"))
        delta = finite_number(item.get("absolute_delta"))
        oi = finite_number(item.get("open_interest"))
        volume = finite_number(item.get("volume"))
        iv = finite_number(item.get("iv"))
        if (not item.get("instrument_key") or strike is None or strike <= 0
                or premium is None or premium <= 0 or spread is None
                or delta is None or iv is None or oi is None or volume is None):
            rejected["invalid_candidate"] += 1
            continue
        if spread > max_spread_pct:
            rejected["spread_above_limit"] += 1
            continue
        greeks = item.get("greeks_per_unit") or {}
        theta = finite_number(greeks.get("theta_per_day"))
        if theta is None:
            rejected["missing_greeks"] += 1
            continue

        risk, rejection = _risk_metrics(
            item, spot=spot, direction=direction, iv_rank=iv_rank,
            theta_horizon_days=theta_horizon_days,
            max_theta_burn_pct=max_theta_burn_pct, max_iv_rank=max_iv_rank,
            scenario_move_pct=scenario_move_pct,
            min_scenario_reward_risk=min_scenario_reward_risk, as_of=as_of,
        )
        if rejection:
            rejected[rejection] = rejected.get(rejection, 0) + 1
            continue

        directional_component = _clamp(abs(signal.score))
        delta_component = _clamp(100.0 - abs(delta - 0.50) * 200.0)
        spread_component = _clamp(100.0 * (1.0 - spread / max_spread_pct))
        components = {
            "directional_alignment": directional_component,
            "delta_fit": delta_component,
            "quoted_spread": spread_component,
        }
        weights = {"directional_alignment": 0.40, "delta_fit": 0.25, "quoted_spread": 0.25}
        if iv_rank is not None:
            components["historical_iv_suitability"] = _clamp(100.0 - max(0.0, iv_rank - 50.0) * 1.5)
            weights["historical_iv_suitability"] = 0.10
        else:
            weights = {key: value / 0.90 for key, value in weights.items()}

        score = sum(components[key] * weight for key, weight in weights.items())
        risk_adjusted_score = score * risk["risk_adjusted_score_factor"]
        candidates.append({
            "instrument_key": str(item["instrument_key"]),
            "option_type": desired_side,
            "strike": strike,
            "expiry": str(item.get("expiry") or engine_input.get("expiry")),
            "premium_midpoint_per_unit": premium,
            "maximum_premium_risk_per_unit_before_costs": premium,
            "breakeven_at_expiry_per_unit_before_costs": finite_number(
                item.get("breakeven_at_expiry_before_costs_per_unit")
            ),
            "absolute_delta": delta,
            "iv": iv,
            "iv_rank": iv_rank,
            "spread_pct": spread,
            "open_interest": int(oi),
            "volume": int(volume),
            "theta_per_day_per_unit": theta,
            "score": round(score, 2),
            "risk_adjusted_score": round(risk_adjusted_score, 2),
            "score_components": {key: round(value, 2) for key, value in components.items()},
            "score_weights": {key: round(value, 4) for key, value in weights.items()},
            "expiry_aware_risk": risk,
            "interpretation": "relative research ranking; not a probability, forecast, or expected return",
            "lot_size": None,
            "lot_level_risk": None,
        })

    candidates.sort(key=lambda row: (-row["risk_adjusted_score"], -row["score"],
                                     row["expiry"], row["spread_pct"],
                                     -row["open_interest"], row["strike"]))
    return {
        **base,
        "status": "shortlist" if candidates else "no_candidate",
        "reason": None if candidates else "no_contract_passed_directional_side_and_expiry_risk_gates",
        "direction": direction,
        "selected_option_side": desired_side,
        "candidates": candidates[:limit],
        "rejected_counts": rejected,
        "risk_policy": {
            "theta_horizon_days": theta_horizon_days,
            "max_theta_burn_pct_of_premium": max_theta_burn_pct,
            "max_historical_iv_rank": max_iv_rank,
            "scenario_move_pct": scenario_move_pct,
            "minimum_expiry_scenario_reward_to_premium_risk": min_scenario_reward_risk,
            "scenario_is_forecast": False,
            "theta_and_vega_are_model_sensitivities": True,
            "costs_and_taxes_included": False,
        },
        "policy": {
            "position_bias": "long options only; premium is maximum per-unit loss before costs",
            "direction_source": "OptionsEngine heuristic score; not a calibrated probability",
            "ranking": "directional alignment, delta fit, spread, historical IV suitability, then expiry-aware risk adjustment",
            "missing_iv_rank": "historical IV component omitted and remaining weights renormalized; no IV-rank gate can be applied",
            "theta": "local model sensitivity stress over configured calendar-day horizon; not an expected holding-period loss",
            "volatility": "historical IV rank gate when available; 5-vol-point vega contraction shown as sensitivity only",
            "scenario": "configured directional underlying move applied to expiry intrinsic payoff; not a forecast",
            "lot_size": "not assumed; lot-level risk withheld pending exact verified instrument-master join",
            "execution": "research shortlist only; no order or execution capability",
        },
    }


def compare_expiry_strategy_results(results: list[dict[str, Any]], *, limit: int = 10) -> dict[str, Any]:
    """Compare expiry-aware candidates; scores remain heuristic, not returns."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
        raise ValueError("limit must be between 1 and 50")
    ranked: list[dict[str, Any]] = []
    for result in results:
        if result.get("status") != "shortlist":
            continue
        for candidate in result.get("candidates") or []:
            ranked.append({
                **candidate,
                "underlying": result.get("underlying"),
                "expiry_direction": result.get("direction"),
                "expiry_score": result.get("directional_score"),
                "expiry_data_quality": result.get("directional_data_quality"),
            })
    ranked.sort(key=lambda row: (-row.get("risk_adjusted_score", row["score"]),
                                 row["expiry"], row["spread_pct"],
                                 -row["open_interest"], row["strike"]))
    return {
        "status": "shortlist" if ranked else "no_candidate",
        "candidates": ranked[:limit],
        "expiries_evaluated": len(results),
        "expiries_with_candidates": sum(1 for result in results if result.get("status") == "shortlist"),
        "comparison_warning": "Risk-adjusted scores rank research suitability under stated assumptions; they are not expected returns, calibrated probabilities, or forecasts across expiries.",
        "paper_trading": True,
        "live_execution_enabled": False,
        "execution_enabled": False,
    }
