"""Research-only options strategy ranking across verified stored expiries.

Only long CE/PE candidates are considered so premium is the defined per-unit
risk. Scores are relative screening scores, never probabilities or expected
returns. No broker execution is exposed by this module.
"""
from __future__ import annotations

import math
from typing import Any, Mapping

from ..strategy_engines.core import EngineSignal, finite_number

DEFAULT_MAX_SPREAD_PCT = 2.0


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def evaluate_options_strategy(
    engine_input: Mapping[str, Any],
    signal: EngineSignal,
    *,
    max_spread_pct: float = DEFAULT_MAX_SPREAD_PCT,
    min_direction_score: float = 20.0,
    min_data_quality: float = 0.25,
    limit: int = 5,
) -> dict[str, Any]:
    """Rank defined-risk long option candidates for one expiry."""
    if not math.isfinite(max_spread_pct) or max_spread_pct <= 0:
        raise ValueError("max_spread_pct must be finite and positive")
    if not 0 <= min_direction_score <= 100 or not 0 <= min_data_quality <= 1:
        raise ValueError("strategy thresholds are outside their valid ranges")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 20:
        raise ValueError("limit must be between 1 and 20")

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

    direction = "BULLISH" if signal.score > 0 else "BEARISH"
    desired_side = "CE" if direction == "BULLISH" else "PE"
    raw_candidates = screening.get("call_candidates" if desired_side == "CE" else "put_candidates") or []
    iv_rank = finite_number(engine_input.get("iv_rank"))
    candidates: list[dict[str, Any]] = []
    rejected = {"invalid_candidate": 0, "spread_above_limit": 0, "missing_greeks": 0}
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
            # Screening is expected to supply complete model Greeks. Do not
            # silently substitute zero theta when it is absent.
            rejected["missing_greeks"] += 1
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
            # Renormalize transparently when historical IV rank is unavailable.
            weights = {key: value / 0.90 for key, value in weights.items()}

        score = sum(components[key] * weight for key, weight in weights.items())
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
            "score_components": {key: round(value, 2) for key, value in components.items()},
            "score_weights": {key: round(value, 4) for key, value in weights.items()},
            "interpretation": "relative research ranking; not a probability, forecast, or expected return",
            "lot_size": None,
            "lot_level_risk": None,
        })

    candidates.sort(key=lambda row: (-row["score"], row["spread_pct"], -row["open_interest"],
                                     -row["volume"], row["strike"]))
    return {
        **base,
        "status": "shortlist" if candidates else "no_candidate",
        "reason": None if candidates else "no_contract_passed_directional_side_and_quality_gates",
        "direction": direction,
        "selected_option_side": desired_side,
        "candidates": candidates[:limit],
        "rejected_counts": rejected,
        "policy": {
            "position_bias": "long options only; premium is maximum per-unit loss before costs",
            "direction_source": "OptionsEngine heuristic score; not a calibrated probability",
            "ranking": "40% directional alignment, 25% delta fit, 25% quoted spread, 10% historical IV suitability when available",
            "missing_iv_rank": "historical IV component omitted and remaining weights renormalized",
            "theta": "reported as a model-derived daily sensitivity; not converted into an expected holding-period loss",
            "lot_size": "not assumed; lot-level risk withheld pending exact verified instrument-master join",
            "execution": "research shortlist only; no order or execution capability",
        },
    }


def compare_expiry_strategy_results(results: list[dict[str, Any]], *, limit: int = 10) -> dict[str, Any]:
    """Compare per-expiry shortlists without treating scores as cross-expiry returns."""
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
    ranked.sort(key=lambda row: (-row["score"], row["expiry"], row["spread_pct"],
                                 -row["open_interest"], row["strike"]))
    return {
        "status": "shortlist" if ranked else "no_candidate",
        "candidates": ranked[:limit],
        "expiries_evaluated": len(results),
        "expiries_with_candidates": sum(1 for result in results if result.get("status") == "shortlist"),
        "comparison_warning": "Scores rank research suitability within the stated heuristic; they are not expected returns and should not be interpreted as a forecast across expiries.",
        "paper_trading": True,
        "live_execution_enabled": False,
        "execution_enabled": False,
    }
