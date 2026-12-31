"""Read-only market regime and sector-rotation analysis endpoint."""
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, ValidationError

from ..market_data.contracts import BreadthObservation
from ..market_data.market_analytics import (
    IndiaVixSnapshot, IndexSnapshot, SectorSnapshot, analyze_market_regime,
)

router = APIRouter(prefix="/api/market-intelligence", tags=["market-intelligence"])


class MarketIntelligenceRequest(BaseModel):
    indices: list[dict[str, Any]] = Field(min_length=1, max_length=2)
    breadth: list[dict[str, Any]] = Field(min_length=1, max_length=10)
    india_vix: dict[str, Any]
    sectors: list[dict[str, Any]] = Field(default_factory=list, max_length=30)
    max_age_seconds: float = Field(default=300, gt=0, le=3600)
    max_timestamp_skew_seconds: float = Field(default=300, ge=0, le=3600)


@router.post("/analyze")
def analyze(request: MarketIntelligenceRequest):
    """Analyze supplied normalized observations; never fetches or places orders."""
    try:
        indices = [IndexSnapshot.model_validate(item) for item in request.indices]
        breadth = [BreadthObservation.model_validate(item) for item in request.breadth]
        vix = IndiaVixSnapshot.model_validate(request.india_vix)
        sectors = [SectorSnapshot.model_validate(item) for item in request.sectors]
        return analyze_market_regime(
            indices, breadth, vix, sectors,
            max_age_seconds=request.max_age_seconds,
            max_timestamp_skew_seconds=request.max_timestamp_skew_seconds,
        )
    except (ValidationError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
