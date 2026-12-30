"""Shared contracts for independent strategy engines.

Engine inputs are normalized feature dictionaries from the common market-data
and analysis layer. Engines never access broker APIs or place orders.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from math import isfinite
from typing import Any, Mapping


class EngineType(str, Enum):
    EQUITY = "equity"
    OPTIONS = "options"
    FUTURES = "futures"
    MARKET = "market"


def finite_number(value: Any) -> float | None:
    """Return a finite float, rejecting booleans, NaN and infinities."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if isfinite(number) else None


@dataclass(frozen=True)
class EngineSignal:
    engine: EngineType
    score: float
    confidence: float
    data_quality: float
    evidence: tuple[str, ...] = field(default_factory=tuple)
    risks: tuple[str, ...] = field(default_factory=tuple)
    metrics: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not -100 <= self.score <= 100:
            raise ValueError("score must be between -100 and 100")
        if not 0 <= self.confidence <= 1:
            raise ValueError("confidence must be between 0 and 1")
        if not 0 <= self.data_quality <= 1:
            raise ValueError("data_quality must be between 0 and 1")


class BaseEngine:
    """Stateless engine contract. Input must be normalized and timestamped upstream."""

    engine_type: EngineType

    def analyze(self, data: Mapping[str, Any]) -> EngineSignal:
        raise NotImplementedError

    @staticmethod
    def _signal(engine: EngineType, score: float, evidence: list[str],
                risks: list[str], available_weight: float, total_weight: float,
                metrics: Mapping[str, Any] | None = None) -> EngineSignal:
        score = max(-100.0, min(100.0, score))
        quality = max(0.0, min(1.0, available_weight / total_weight)) if total_weight else 0.0
        # This is a heuristic signal-strength/coverage score, not a win probability.
        confidence = min(1.0, abs(score) / 100.0) * quality
        return EngineSignal(engine, round(score, 2), round(confidence, 3),
                            round(quality, 3), tuple(evidence), tuple(risks), metrics or {})
