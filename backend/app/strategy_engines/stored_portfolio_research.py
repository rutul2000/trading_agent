"""End-to-end research portfolio construction and stored-history risk assessment.

Candidate edge, volatility, confidence and sector are explicit caller inputs.
Pairwise correlations and the downstream risk assessment are derived from
exact-aligned stored daily NSE candles. This module never executes trades.
"""
from __future__ import annotations

from math import isfinite, sqrt
from typing import Any

from .portfolio_construction import construct_research_portfolio
from .stored_portfolio_validation import assess_stored_equity_portfolio


def _finite(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be finite numeric data")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be finite numeric data") from exc
    if not isfinite(number):
        raise ValueError(f"{field} must be finite numeric data")
    return number


def _pearson(left: list[float], right: list[float], left_symbol: str, right_symbol: str) -> float:
    if len(left) != len(right) or len(left) < 20:
        raise ValueError("correlation inputs must contain at least 20 exactly aligned returns")
    left_mean = sum(left) / len(left)
    right_mean = sum(right) / len(right)
    left_centered = [value - left_mean for value in left]
    right_centered = [value - right_mean for value in right]
    left_ss = sum(value * value for value in left_centered)
    right_ss = sum(value * value for value in right_centered)
    if left_ss <= 1e-20 or right_ss <= 1e-20:
        raise ValueError(
            f"cannot establish diversification correlation for {left_symbol}/{right_symbol}: "
            "one return series has zero variance"
        )
    covariance = sum(a * b for a, b in zip(left_centered, right_centered))
    correlation = covariance / sqrt(left_ss * right_ss)
    return max(-1.0, min(1.0, correlation))


def construct_and_assess_stored_equity_portfolio(
    candidates: list[dict[str, Any]],
    candles_by_symbol: dict[str, list[dict[str, Any]]],
    *,
    capital: float,
    max_gross_exposure_pct: float = 80.0,
    max_net_exposure_pct: float = 80.0,
    max_position_pct: float = 10.0,
    max_sector_exposure_pct: float = 25.0,
    max_correlation: float = 0.85,
    max_annual_volatility_pct: float = 25.0,
    max_drawdown_pct: float = 10.0,
    max_stress_loss_pct: float = 5.0,
    max_liquidation_days: float = 3.0,
    max_margin_utilization_pct: float = 70.0,
    max_participation_rate: float = 0.05,
) -> dict[str, Any]:
    """Construct constrained equity weights, then assess selected weights on stored history.

    Candidate expected return, volatility, confidence, side and sector remain
    caller-supplied. Correlations are calculated from exact-grid daily close
    returns. The risk assessment is historical and is not an OOS forecast.
    """
    if not isinstance(candidates, list) or not candidates or len(candidates) > 100:
        raise ValueError("candidates must contain between 1 and 100 candidates")
    if not isinstance(candles_by_symbol, dict):
        raise ValueError("candles_by_symbol must map NSE symbols to stored daily candles")

    normalized_candidates: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in candidates:
        if not isinstance(raw, dict):
            raise ValueError("each candidate must be an object")
        symbol = str(raw.get("symbol", "")).strip().upper()
        if not symbol or len(symbol) > 40:
            raise ValueError("candidate symbols must be non-empty and at most 40 characters")
        if ":" in symbol and not symbol.startswith("NSE:"):
            raise ValueError("stored portfolio research accepts NSE equity symbols only")
        qualified = symbol if symbol.startswith("NSE:") else f"NSE:{symbol}"
        if qualified in seen:
            raise ValueError(f"duplicate candidate symbol: {qualified}")
        seen.add(qualified)
        normalized_candidates.append({**raw, "symbol": qualified})

    if set(candles_by_symbol) != seen:
        raise ValueError("candles_by_symbol must exactly match candidate symbols")

    normalized_candles: dict[str, list[dict[str, Any]]] = {}
    returns_by_symbol: dict[str, list[float]] = {}
    reference_grid: list[int] | None = None
    for symbol in sorted(seen):
        raw_rows = candles_by_symbol[symbol]
        if not isinstance(raw_rows, list) or len(raw_rows) < 21:
            raise ValueError(f"{symbol} requires at least 21 stored daily candles")
        rows: list[dict[str, Any]] = []
        grid: list[int] = []
        previous_time: int | None = None
        for index, candle in enumerate(raw_rows):
            if not isinstance(candle, dict):
                raise ValueError(f"{symbol} candle {index} must be an object")
            timestamp_value = _finite(candle.get("time"), f"{symbol}.time[{index}]")
            if not timestamp_value.is_integer() or timestamp_value <= 0:
                raise ValueError(f"{symbol} timestamps must be positive integers")
            timestamp = int(timestamp_value)
            if previous_time is not None and timestamp <= previous_time:
                raise ValueError(f"{symbol} timestamps must be unique and chronological")
            values = {
                key: _finite(candle.get(key), f"{symbol}.{key}[{index}]")
                for key in ("open", "high", "low", "close", "volume")
            }
            if min(values["open"], values["high"], values["low"], values["close"]) <= 0:
                raise ValueError(f"{symbol} candle {index} prices must be positive")
            if values["volume"] < 0:
                raise ValueError(f"{symbol} candle {index} volume must be non-negative")
            if values["high"] < max(values["open"], values["low"], values["close"]):
                raise ValueError(f"{symbol} candle {index} has inconsistent high")
            if values["low"] > min(values["open"], values["high"], values["close"]):
                raise ValueError(f"{symbol} candle {index} has inconsistent low")
            rows.append({"time": timestamp, **values})
            grid.append(timestamp)
            previous_time = timestamp
        if reference_grid is None:
            reference_grid = grid
        elif grid != reference_grid:
            raise ValueError(
                "stored daily candle timestamps must exactly match across all candidates; "
                "missing sessions are not filled"
            )
        normalized_candles[symbol] = rows
        returns_by_symbol[symbol] = [
            rows[i]["close"] / rows[i - 1]["close"] - 1.0
            for i in range(1, len(rows))
        ]

    correlations: dict[str, dict[str, float]] = {
        symbol: {symbol: 1.0} for symbol in sorted(seen)
    }
    symbols = sorted(seen)
    for index, left in enumerate(symbols):
        for right in symbols[index + 1:]:
            value = _pearson(
                returns_by_symbol[left], returns_by_symbol[right], left, right
            )
            correlations[left][right] = value
            correlations[right][left] = value

    construction = construct_research_portfolio(
        normalized_candidates,
        capital=capital,
        max_gross_exposure_pct=max_gross_exposure_pct,
        max_net_exposure_pct=max_net_exposure_pct,
        max_position_pct=max_position_pct,
        max_sector_exposure_pct=max_sector_exposure_pct,
        max_correlation=max_correlation,
        correlations=correlations,
    )
    allocations = construction["allocations"]
    risk_assessment = None
    status = "no_allocations"
    if allocations:
        selected_symbols = {item["symbol"] for item in allocations}
        selected_candles = {
            symbol: normalized_candles[symbol] for symbol in sorted(selected_symbols)
        }
        risk_assessment = assess_stored_equity_portfolio(
            allocations,
            selected_candles,
            capital=capital,
            max_annual_volatility_pct=max_annual_volatility_pct,
            max_drawdown_pct=max_drawdown_pct,
            max_stress_loss_pct=max_stress_loss_pct,
            max_liquidation_days=max_liquidation_days,
            max_margin_utilization_pct=max_margin_utilization_pct,
            max_participation_rate=max_participation_rate,
        )
        status = "risk_passed" if risk_assessment["research_risk_passed"] else "risk_breached"

    return {
        "status": status,
        "portfolio_research_passed": bool(
            risk_assessment is not None and risk_assessment["research_risk_passed"]
        ),
        "construction": construction,
        "risk_assessment": risk_assessment,
        "correlation_provenance": {
            "method": "pearson_correlation_of_simple_daily_close_returns",
            "source": "caller_supplied_exact_aligned_stored_daily_candles",
            "observation_count": max(0, len(reference_grid or []) - 1),
            "exact_timestamp_grid_required": True,
            "zero_variance_pairs_rejected": True,
        },
        "candidate_input_contract": {
            "expected_return_pct_is_caller_supplied": True,
            "volatility_pct_is_caller_supplied": True,
            "confidence_is_caller_supplied_not_calibrated_probability": True,
            "sector_is_caller_supplied": True,
            "candidate_estimates_are_not_independently_authenticated": True,
        },
        "limitations": [
            "Candidate expected return, volatility, confidence, side and sector are caller-supplied and unauthenticated.",
            "Historical daily correlations and risk diagnostics do not establish future diversification or out-of-sample performance.",
            "The construction score is a transparent greedy heuristic, not a mean-variance optimizer.",
            "Historical stress scenarios and turnover proxies do not model executable order-book depth or market impact.",
            "This workflow does not select strategies, derive candidate alpha, calculate quantities, rebalance, or execute orders.",
        ],
        "paper_trading": True,
        "live_execution_enabled": False,
        "execution_allowed": False,
    }
