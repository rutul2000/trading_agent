"""Read-only API for the four independent strategy engines."""
from __future__ import annotations

from typing import Any
from fastapi import APIRouter
from pydantic import BaseModel, Field

from ..strategy_engines import (
    EquityEngine, FuturesEngine, MarketEngine, OptionsEngine,
    RecommendationEngine,
)

router = APIRouter(prefix="/api/strategy-engines", tags=["strategy-engines"])


class EngineAnalysisRequest(BaseModel):
    equity: dict[str, Any] | None = None
    options: dict[str, Any] | None = None
    futures: dict[str, Any] | None = None
    market: dict[str, Any] | None = None
    price: float | None = Field(default=None, gt=0)
    atr: float | None = Field(default=None, gt=0)


@router.post("/analyze")
def analyze_engines(request: EngineAnalysisRequest):
    """Analyze supplied, already-normalized data; no broker writes or orders."""
    signals = []
    results = {}
    for name, engine, payload in (
        ("equity", EquityEngine(), request.equity),
        ("options", OptionsEngine(), request.options),
        ("futures", FuturesEngine(), request.futures),
        ("market", MarketEngine(), request.market),
    ):
        if payload is not None:
            signal = engine.analyze(payload)
            signals.append(signal)
            results[name] = {
                "score": signal.score,
                "confidence": signal.confidence,
                "data_quality": signal.data_quality,
                "evidence": list(signal.evidence),
                "risks": list(signal.risks),
                "metrics": dict(signal.metrics),
            }
    recommendation = RecommendationEngine().recommend(
        signals, price=request.price, atr=request.atr
    )
    return {
        "engines": results,
        "recommendation": {
            "action": recommendation.action,
            "score": recommendation.score,
            "confidence": recommendation.confidence,
            "entry": recommendation.entry,
            "stop_loss": recommendation.stop_loss,
            "targets": list(recommendation.targets),
            "risk_reward": recommendation.risk_reward,
            "engine_scores": recommendation.engine_scores,
            "reasons": list(recommendation.reasons),
            "risks": list(recommendation.risks),
        },
        "paper_trading": True,
        "live_execution_enabled": False,
        "confidence_note": "Heuristic signal strength and data coverage, not probability of profit.",
    }
