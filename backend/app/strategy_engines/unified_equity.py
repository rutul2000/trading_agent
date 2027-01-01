"""Unified, read-only equity assessment over independently computed research inputs.

The aggregator does not fetch data, resample timeframes, infer missing observations,
or place orders. Inputs must be produced by the existing validated feature,
microstructure, multi-timeframe, and market-intelligence layers.
"""
from __future__ import annotations

from typing import Any, Mapping

from .core import finite_number
from .equity import EquityEngine


def _bounded(value: Any, low: float, high: float) -> float | None:
    number = finite_number(value)
    return max(low, min(high, number)) if number is not None else None


def _component(score: float | None, coverage: float | None, weight: float) -> tuple[float, float]:
    quality = max(0.0, min(1.0, coverage or 0.0))
    if score is None or quality <= 0:
        return 0.0, 0.0
    return score * weight * quality, weight * quality


def analyze_unified_equity(
    *,
    features: Mapping[str, Any],
    microstructure: Mapping[str, Any] | None = None,
    timeframe_alignment: Mapping[str, Any] | None = None,
    market_context: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Combine independent equity evidence with explicit coverage and conflict gates."""
    feature_values = dict(features)
    quality_input = feature_values.pop("data_quality", {})
    if not isinstance(quality_input, Mapping):
        quality_input = {}
    freshness_ok = quality_input.get("freshness_ok", True) is not False

    # Session VWAP belongs to the session-aware microstructure layer. Do not
    # reuse the generic feature snapshot's cumulative-series VWAP here.
    feature_values.pop("vwap", None)
    feature_values.pop("timeframe_scores", None)
    equity_signal = EquityEngine().analyze(feature_values)
    equity_score = equity_signal.score if freshness_ok else None
    equity_coverage = equity_signal.data_quality * (
        _bounded(quality_input.get("feature_coverage"), 0.0, 1.0)
        if quality_input.get("feature_coverage") is not None else 1.0
    )
    if not freshness_ok:
        equity_coverage = 0.0

    micro_score = micro_coverage = None
    micro_evidence: list[str] = []
    micro_risks: list[str] = []
    if microstructure is not None:
        signal = microstructure.get("signal", {})
        if isinstance(signal, Mapping):
            micro_score = _bounded(signal.get("score"), -100, 100)
            micro_coverage = _bounded(signal.get("data_quality"), 0, 1)
            micro_evidence = [str(x) for x in signal.get("evidence", [])]
            micro_risks = [str(x) for x in signal.get("risks", [])]

    mtf_score = mtf_coverage = None
    mtf_state = "not_supplied"
    if timeframe_alignment is not None:
        mtf_state = str(timeframe_alignment.get("state", "unavailable"))
        available = _bounded(timeframe_alignment.get("available_timeframe_count"), 0, 20) or 0
        if mtf_state == "confirmed_bullish":
            mtf_score, mtf_coverage = 75.0, min(1.0, available / 2.0)
        elif mtf_state == "confirmed_bearish":
            mtf_score, mtf_coverage = -75.0, min(1.0, available / 2.0)
        elif mtf_state == "not_confirmed":
            mtf_score, mtf_coverage = 0.0, min(0.5, available / 4.0)
        elif mtf_state == "conflicting":
            mtf_score, mtf_coverage = 0.0, min(1.0, available / 2.0)

    market_score = market_coverage = None
    market_regime = "unavailable"
    market_risks: list[str] = []
    if market_context is not None:
        market_regime = str(market_context.get("regime", "unavailable"))
        regime_score = _bounded(market_context.get("regime_score"), -100, 100)
        market_coverage = _bounded(
            (finite_number(market_context.get("component_coverage_pct")) or 0.0) / 100.0,
            0, 1,
        )
        sector_rs = _bounded(market_context.get("sector_relative_strength_pct"), -20, 20)
        if regime_score is not None:
            market_score = regime_score
            if sector_rs is not None:
                market_score = 0.75 * regime_score + 0.25 * (sector_rs * 5.0)
        if market_regime == "unavailable" or market_coverage == 0:
            market_score = market_coverage = None
        if str(market_context.get("india_vix_zone", "")).lower() == "high":
            market_risks.append("India VIX is in the supplied high-risk zone; gap and volatility risk may be elevated.")

    components: dict[str, dict[str, float | None]] = {}
    weighted_total = weight_total = 0.0
    for name, score, coverage, weight in (
        ("equity_technical", equity_score, equity_coverage, 0.45),
        ("microstructure", micro_score, micro_coverage, 0.25),
        ("multi_timeframe", mtf_score, mtf_coverage, 0.20),
        ("market_context", market_score, market_coverage, 0.10),
    ):
        weighted, used = _component(score, coverage, weight)
        weighted_total += weighted
        weight_total += used
        components[name] = {
            "score": round(score, 2) if score is not None else None,
            "coverage": round(coverage or 0.0, 3),
            "weight": weight,
        }

    score = weighted_total / weight_total if weight_total else 0.0
    coverage = min(1.0, weight_total)
    risks = list(equity_signal.risks) + micro_risks + market_risks
    if not freshness_ok:
        risks.append("Latest equity feature candle is stale; directional recommendation is blocked.")
    if mtf_state == "conflicting":
        risks.append("Independent timeframes conflict; final action is forced to HOLD.")
    if weight_total < 0.35:
        risks.append("Insufficient independent evidence coverage for a directional assessment.")

    # Opposing broad-market regime is a caution, not a hidden reversal of the
    # stock-level evidence. Reduce score and expose the conflict explicitly.
    if market_score is not None and score > 0 and market_score <= -25:
        score *= 0.75
        risks.append("Bullish stock evidence conflicts with a bearish market regime; score reduced.")
    elif market_score is not None and score < 0 and market_score >= 25:
        score *= 0.75
        risks.append("Bearish stock evidence conflicts with a bullish market regime; score reduced.")

    action = "BUY" if score >= 30 else "SELL" if score <= -30 else "HOLD"
    mtf_confirmation_missing = timeframe_alignment is not None and mtf_state not in {
        "confirmed_bullish", "confirmed_bearish"
    }
    if mtf_state == "conflicting":
        risks.append("Independent timeframes conflict; final action is forced to HOLD.")
    elif mtf_confirmation_missing:
        risks.append("Independent multi-timeframe confirmation is unavailable; final action is forced to HOLD.")
    if not freshness_ok or mtf_confirmation_missing or coverage < 0.35:
        action = "HOLD"

    price = finite_number(feature_values.get("price"))
    atr = finite_number(feature_values.get("atr"))
    entry = stop = None
    targets: list[float] = []
    if action in {"BUY", "SELL"} and price is not None and price > 0 and atr is not None and atr > 0:
        distance = 1.5 * atr
        entry = round(price, 4)
        stop = round(price - distance if action == "BUY" else price + distance, 4)
        targets = [
            round(price + 2 * distance if action == "BUY" else price - 2 * distance, 4),
            round(price + 3 * distance if action == "BUY" else price - 3 * distance, 4),
        ]
    elif action != "HOLD":
        action = "HOLD"
        risks.append("Positive price and ATR are required to publish directional risk references.")

    evidence = list(equity_signal.evidence) + micro_evidence
    evidence.append(f"Multi-timeframe state: {mtf_state}.")
    evidence.append(f"Market regime: {market_regime}.")
    return {
        "action": action,
        "score": round(max(-100.0, min(100.0, score)), 2),
        "confidence": round(min(1.0, abs(score) / 100.0) * coverage, 3),
        "confidence_note": "Heuristic signal strength and independent input coverage; not a calibrated probability or probability of profit.",
        "data_coverage": round(coverage, 3),
        "components": components,
        "context": {"timeframe_state": mtf_state, "market_regime": market_regime},
        "entry_reference": entry,
        "stop_loss_reference": stop,
        "target_references": targets,
        "evidence": list(dict.fromkeys(evidence)),
        "risks": list(dict.fromkeys(risks)),
        "paper_trading": True,
        "live_execution_enabled": False,
        "orders_placed": False,
    }
