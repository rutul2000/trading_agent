"""Deterministic derivatives diagnostics requiring both price and OI changes.

These classify the contract's own price/OI relationship. They do not infer
underlying-market direction from option-contract positioning.
"""
from __future__ import annotations

from typing import Literal

Buildup = Literal["long_buildup", "short_buildup", "short_covering", "long_unwinding", "unchanged", "unclassified"]


def classify_price_oi_change(
    price_change_pct: float | None,
    oi_change_pct: float | None,
    *,
    min_abs_change_pct: float = 0.0,
) -> Buildup:
    """Classify futures/contract positioning from comparable price and OI changes.

    A missing input, or a move inside the configured noise threshold, is not
    guessed. Callers must ensure both observations refer to the same contract
    and comparable time windows.
    """
    if min_abs_change_pct < 0:
        raise ValueError("min_abs_change_pct cannot be negative")
    if price_change_pct is None or oi_change_pct is None:
        return "unclassified"
    if not all(map(_finite, (price_change_pct, oi_change_pct))):
        return "unclassified"

    price_up = price_change_pct > min_abs_change_pct
    price_down = price_change_pct < -min_abs_change_pct
    oi_up = oi_change_pct > min_abs_change_pct
    oi_down = oi_change_pct < -min_abs_change_pct

    if not (price_up or price_down) or not (oi_up or oi_down):
        return "unchanged"
    if price_up and oi_up:
        return "long_buildup"
    if price_down and oi_up:
        return "short_buildup"
    if price_up and oi_down:
        return "short_covering"
    return "long_unwinding"


def classify_futures_buildup(
    price_change_pct: float | None,
    oi_change_pct: float | None,
    *,
    min_abs_change_pct: float = 0.0,
) -> Buildup:
    """Named futures wrapper for the standard price/OI buildup matrix."""
    return classify_price_oi_change(
        price_change_pct, oi_change_pct, min_abs_change_pct=min_abs_change_pct
    )


def _finite(value: float) -> bool:
    try:
        return value == value and abs(value) != float("inf")
    except (TypeError, ValueError):
        return False
