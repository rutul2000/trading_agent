"""Shared recommendation and risk layer for independent engine outputs."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from .core import EngineSignal, EngineType, finite_number


@dataclass(frozen=True)
class Recommendation:
    action: str
    score: float
    confidence: float
    entry: float | None
    stop_loss: float | None
    targets: tuple[float, ...]
    risk_reward: float | None
    engine_scores: dict[str, float] = field(default_factory=dict)
    reasons: tuple[str, ...] = field(default_factory=tuple)
    risks: tuple[str, ...] = field(default_factory=tuple)
    paper_trading: bool = True
    live_execution_enabled: bool = False


class RecommendationEngine:
    """Combine available engines, then apply data-quality and ATR risk gates.

    Weights are renormalized only across engines actually supplied. The resulting
    confidence is a heuristic quality score, never a calibrated probability.
    """

    DEFAULT_WEIGHTS = {
        EngineType.EQUITY: 0.40,
        EngineType.OPTIONS: 0.25,
        EngineType.FUTURES: 0.20,
        EngineType.MARKET: 0.15,
    }

    def __init__(self, weights: dict[EngineType, float] | None = None,
                 buy_threshold: float = 30, sell_threshold: float = -30,
                 minimum_data_quality: float = 0.35):
        self.weights = weights or self.DEFAULT_WEIGHTS.copy()
        if any(v < 0 for v in self.weights.values()) or sum(self.weights.values()) <= 0:
            raise ValueError("Engine weights must be non-negative and have a positive sum.")
        self.buy_threshold = buy_threshold
        self.sell_threshold = sell_threshold
        self.minimum_data_quality = minimum_data_quality

    def recommend(self, signals: Iterable[EngineSignal], price: float | None = None,
                  atr: float | None = None) -> Recommendation:
        valid = [s for s in signals if s.engine in self.weights and s.data_quality > 0]
        # A caller cannot increase an engine's influence by submitting duplicates.
        by_engine: dict[EngineType, EngineSignal] = {}
        for signal in valid:
            current = by_engine.get(signal.engine)
            if current is None or signal.data_quality > current.data_quality:
                by_engine[signal.engine] = signal
        valid = list(by_engine.values())
        if not valid:
            return Recommendation("HOLD", 0, 0, None, None, (), None,
                                  reasons=("No valid engine data available.",),
                                  risks=("No recommendation can be formed without verified market data.",))
        total_weight = sum(self.weights[s.engine] * s.data_quality for s in valid)
        if total_weight <= 0:
            return Recommendation("HOLD", 0, 0, None, None, (), None)
        score = sum(s.score * self.weights[s.engine] * s.data_quality for s in valid) / total_weight
        coverage = sum(self.weights[s.engine] * s.data_quality for s in valid) / sum(self.weights.values())
        confidence = sum(s.confidence * self.weights[s.engine] * s.data_quality for s in valid) / total_weight
        confidence *= min(1.0, coverage)
        action = "BUY" if score >= self.buy_threshold else "SELL" if score <= self.sell_threshold else "HOLD"
        reasons = tuple(f"{s.engine.value}: {s.score:+.1f} ({s.confidence:.0%} heuristic confidence)" for s in valid)
        risks = tuple(dict.fromkeys(r for s in valid for r in s.risks))
        entry = finite_number(price)
        atr_value = finite_number(atr)
        stop = None
        targets: tuple[float, ...] = ()
        risk_reward = None
        if action != "HOLD":
            if entry is None or entry <= 0 or atr_value is None or atr_value <= 0:
                action = "HOLD"
                risks += ("Positive entry price and ATR are required before publishing risk levels.",)
            else:
                distance = 1.5 * atr_value
                stop = entry - distance if action == "BUY" else entry + distance
                targets = ((entry + 2 * distance, entry + 3 * distance) if action == "BUY"
                           else (entry - 2 * distance, entry - 3 * distance))
                risk_reward = 2.0
        return Recommendation(action, round(score, 2), round(confidence, 3), entry,
                              round(stop, 4) if stop is not None else None,
                              tuple(round(v, 4) for v in targets), risk_reward,
                              {s.engine.value: round(s.score, 2) for s in valid},
                              reasons, risks)
