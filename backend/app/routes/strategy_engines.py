"""Read-only API for the four independent strategy engines."""
from __future__ import annotations

from typing import Any
from fastapi import APIRouter
from pydantic import BaseModel, Field

from ..strategy_engines.features import build_feature_snapshot
from ..strategy_engines.evaluation import performance_metrics

from ..strategy_engines import (
    EquityEngine, FuturesEngine, MarketEngine, OptionsEngine,
    RecommendationEngine,
)

router = APIRouter(prefix="/api/strategy-engines", tags=["strategy-engines"])


class FeatureSnapshotRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=40)
    timeframe: str = Field(min_length=1, max_length=20)
    candles: list[dict[str, Any]] = Field(min_length=1)
    max_age_seconds: int | None = Field(default=None, ge=0)


class PerformanceMetricsRequest(BaseModel):
    trade_returns_pct: list[float] = Field(default_factory=list)
    period_returns_pct: list[float] | None = None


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



@router.post("/features")
def feature_snapshot(request: FeatureSnapshotRequest):
    """Validate OHLCV history and return shared technical features."""
    snapshot = build_feature_snapshot(
        request.candles, request.symbol, request.timeframe,
        max_age_seconds=request.max_age_seconds,
    )
    return {
        "symbol": snapshot.symbol,
        "timeframe": snapshot.timeframe,
        "as_of": snapshot.as_of,
        "features": snapshot.features,
        "data_quality": snapshot.data_quality,
    }


@router.post("/performance-metrics")
def calculate_performance(request: PerformanceMetricsRequest):
    """Calculate descriptive backtest metrics from supplied chronological returns."""
    return performance_metrics(
        request.trade_returns_pct, request.period_returns_pct
    )
