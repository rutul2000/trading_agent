"""Chronological backtest metrics; no parameter fitting or future-data access."""
from __future__ import annotations

from math import isfinite, sqrt
from typing import Iterable


def _clean(values: Iterable[float]) -> list[float]:
    cleaned = []
    for value in values:
        if isinstance(value, bool):
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if isfinite(number):
            cleaned.append(number)
    return cleaned


def performance_metrics(trade_returns_pct: Iterable[float],
                        period_returns_pct: Iterable[float] | None = None) -> dict[str, float | int | None]:
    """Return interpretable metrics from chronological percentage returns."""
    trades = _clean(trade_returns_pct)
    periods = _clean(period_returns_pct if period_returns_pct is not None else trades)
    wins = [value for value in trades if value > 0]
    losses = [value for value in trades if value < 0]
    gross_profit, gross_loss = sum(wins), abs(sum(losses))
    expectancy = sum(trades) / len(trades) if trades else None
    equity = 1.0
    peak = 1.0
    max_drawdown = 0.0
    for value in periods:
        equity *= max(0.0, 1 + value / 100)
        peak = max(peak, equity)
        if peak:
            max_drawdown = max(max_drawdown, (peak - equity) / peak)
    sharpe = None
    if len(periods) > 1:
        mean = sum(periods) / len(periods)
        variance = sum((x - mean) ** 2 for x in periods) / (len(periods) - 1)
        if variance > 0:
            sharpe = mean / sqrt(variance)
    return {
        "trade_count": len(trades),
        "win_rate_pct": round(len(wins) / len(trades) * 100, 2) if trades else None,
        "profit_factor": round(gross_profit / gross_loss, 3) if gross_loss else (None if not wins else float("inf")),
        "expectancy_pct": round(expectancy, 4) if expectancy is not None else None,
        "max_drawdown_pct": round(max_drawdown * 100, 3),
        "period_sharpe_unannualized": round(sharpe, 3) if sharpe is not None else None,
    }
