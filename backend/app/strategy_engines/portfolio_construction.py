"""Constrained, research-only portfolio allocation from caller-supplied candidates.

This module produces target capital weights only. It does not estimate alpha,
fetch prices, calculate order quantities, or execute broker actions. Candidate
edge/confidence/volatility are inputs and are not independently authenticated.
"""
from __future__ import annotations

from math import isfinite
from typing import Any


def _number(value: Any, field: str, *, minimum: float | None = None,
            maximum: float | None = None, strictly_positive: bool = False) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a finite number")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a finite number") from exc
    if not isfinite(result):
        raise ValueError(f"{field} must be a finite number")
    if strictly_positive and result <= 0:
        raise ValueError(f"{field} must be greater than zero")
    if minimum is not None and result < minimum:
        raise ValueError(f"{field} must be at least {minimum}")
    if maximum is not None and result > maximum:
        raise ValueError(f"{field} must be at most {maximum}")
    return result


def _correlation_value(correlations: dict[str, dict[str, Any]],
                       left: str, right: str) -> float | None:
    value = correlations.get(left, {}).get(right)
    reverse = correlations.get(right, {}).get(left)
    if value is None and reverse is None:
        return None
    if value is None or reverse is None:
        raise ValueError(f"correlation matrix must be symmetric for {left}/{right}")
    first = _number(value, f"correlation[{left}][{right}]", minimum=-1, maximum=1)
    second = _number(reverse, f"correlation[{right}][{left}]", minimum=-1, maximum=1)
    if abs(first - second) > 1e-8:
        raise ValueError(f"correlation matrix must be symmetric for {left}/{right}")
    return first


def construct_research_portfolio(
    candidates: list[dict[str, Any]],
    *,
    capital: float,
    max_gross_exposure_pct: float = 80.0,
    max_net_exposure_pct: float = 80.0,
    max_position_pct: float = 10.0,
    max_sector_exposure_pct: float = 25.0,
    max_correlation: float = 0.85,
    correlations: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build capped target weights using edge/confidence/volatility scores.

    Candidates require symbol, side (LONG/SHORT), expected_return_pct,
    volatility_pct, confidence (0..1), and sector. The caller must provide
    expected return and volatility estimates on comparable horizons.
    """
    capital_value = _number(capital, "capital", strictly_positive=True)
    gross_cap = _number(max_gross_exposure_pct, "max_gross_exposure_pct", minimum=0, maximum=100)
    net_cap = _number(max_net_exposure_pct, "max_net_exposure_pct", minimum=0, maximum=100)
    position_cap = _number(max_position_pct, "max_position_pct", minimum=0, maximum=100)
    sector_cap = _number(max_sector_exposure_pct, "max_sector_exposure_pct", minimum=0, maximum=100)
    corr_limit = _number(max_correlation, "max_correlation", minimum=0, maximum=1)
    if not isinstance(candidates, list) or not candidates:
        raise ValueError("candidates must contain at least one candidate")
    if len(candidates) > 100:
        raise ValueError("at most 100 candidates are supported")
    corr = correlations or {}
    if not isinstance(corr, dict):
        raise ValueError("correlations must be a nested symbol-to-symbol object")

    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in candidates:
        if not isinstance(raw, dict):
            raise ValueError("each candidate must be an object")
        symbol = str(raw.get("symbol", "")).strip().upper()
        side = str(raw.get("side", "")).strip().upper()
        sector = str(raw.get("sector", "")).strip().upper()
        if not symbol or len(symbol) > 40:
            raise ValueError("candidate symbol must be non-empty and at most 40 characters")
        if symbol in seen:
            raise ValueError(f"duplicate candidate symbol: {symbol}")
        if side not in {"LONG", "SHORT"}:
            raise ValueError(f"candidate {symbol} side must be LONG or SHORT")
        if not sector or len(sector) > 80:
            raise ValueError(f"candidate {symbol} sector must be non-empty and at most 80 characters")
        edge = _number(raw.get("expected_return_pct"), f"{symbol}.expected_return_pct", minimum=0)
        volatility = _number(raw.get("volatility_pct"), f"{symbol}.volatility_pct", strictly_positive=True)
        confidence = _number(raw.get("confidence"), f"{symbol}.confidence", minimum=0, maximum=1)
        seen.add(symbol)
        quality = edge * confidence / (volatility * volatility)
        normalized.append({
            "symbol": symbol, "side": side, "sector": sector,
            "expected_return_pct": edge, "volatility_pct": volatility,
            "confidence": confidence, "quality_score": quality,
        })

    # Reject malformed correlation entries before allocating any candidate.
    for left, row in corr.items():
        if not isinstance(left, str) or not isinstance(row, dict):
            raise ValueError("correlations must map symbols to nested correlation objects")
        for right, value in row.items():
            if left == right:
                diagonal = _number(value, f"correlation[{left}][{right}]", minimum=-1, maximum=1)
                if abs(diagonal - 1.0) > 1e-8:
                    raise ValueError("correlation diagonal values must equal 1")
            elif left in seen and right in seen:
                _correlation_value(corr, left, right)

    ranked = sorted(normalized, key=lambda item: (-item["quality_score"], item["symbol"]))
    allocations: list[dict[str, Any]] = []
    sector_used: dict[str, float] = {}
    gross_used = 0.0
    net_used = 0.0
    rejected: list[dict[str, str]] = []

    for item in ranked:
        if item["quality_score"] <= 0:
            rejected.append({"symbol": item["symbol"], "reason": "zero_edge_or_confidence"})
            continue
        if gross_used >= gross_cap or position_cap <= 0 or sector_cap <= 0:
            rejected.append({"symbol": item["symbol"], "reason": "portfolio_or_position_limit_reached"})
            continue
        correlated_with = None
        for accepted in allocations:
            rho = _correlation_value(corr, item["symbol"], accepted["symbol"])
            if rho is not None and abs(rho) >= corr_limit:
                correlated_with = accepted["symbol"]
                break
        if correlated_with is not None:
            rejected.append({
                "symbol": item["symbol"],
                "reason": f"correlation_limit_with_{correlated_with}",
            })
            continue

        remaining_gross = gross_cap - gross_used
        remaining_sector = sector_cap - sector_used.get(item["sector"], 0.0)
        if item["side"] == "LONG":
            remaining_net = net_cap - net_used
        else:
            remaining_net = net_cap + net_used
        weight = min(position_cap, remaining_gross, remaining_sector, max(0.0, remaining_net))
        if weight <= 1e-12:
            rejected.append({"symbol": item["symbol"], "reason": "exposure_limit_reached"})
            continue

        signed_weight = weight if item["side"] == "LONG" else -weight
        allocations.append({
            "symbol": item["symbol"],
            "side": item["side"],
            "sector": item["sector"],
            "weight_pct": round(signed_weight, 6),
            "gross_exposure_pct": round(weight, 6),
            "target_notional": round(capital_value * weight / 100.0, 2),
            "expected_return_pct": item["expected_return_pct"],
            "volatility_pct": item["volatility_pct"],
            "confidence": item["confidence"],
            "quality_score": round(item["quality_score"], 8),
        })
        gross_used += weight
        net_used += signed_weight
        sector_used[item["sector"]] = sector_used.get(item["sector"], 0.0) + weight

    gross_pct = sum(item["gross_exposure_pct"] for item in allocations)
    net_pct = sum(item["weight_pct"] for item in allocations)
    return {
        "allocation_method": "greedy_capped_edge_confidence_over_variance",
        "allocations": allocations,
        "rejected_candidates": rejected,
        "summary": {
            "capital": round(capital_value, 2),
            "gross_exposure_pct": round(gross_pct, 6),
            "net_exposure_pct": round(net_pct, 6),
            "gross_notional": round(capital_value * gross_pct / 100.0, 2),
            "net_notional": round(capital_value * net_pct / 100.0, 2),
            "position_count": len(allocations),
            "sector_exposure_pct": {key: round(value, 6) for key, value in sorted(sector_used.items())},
            "limits": {
                "max_gross_exposure_pct": gross_cap,
                "max_net_exposure_pct": net_cap,
                "max_position_pct": position_cap,
                "max_sector_exposure_pct": sector_cap,
                "max_abs_correlation": corr_limit,
            },
        },
        "limitations": [
            "Expected return, volatility, confidence, sector and correlation inputs are caller-supplied and unauthenticated.",
            "The greedy allocation is a transparent constrained heuristic, not a mean-variance optimizer or a profitability claim.",
            "Correlation is a hard exclusion guard; missing pairwise correlations are not treated as zero-risk evidence.",
            "No portfolio volatility, tail risk, liquidity, market impact, derivatives margin or stop-loss risk is estimated.",
            "Target notionals are research outputs only; no quantities or broker orders are produced.",
        ],
        "paper_trading": True,
        "live_execution_enabled": False,
        "execution_allowed": False,
    }
