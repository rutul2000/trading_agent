"""Read-only futures analytics endpoint for normalized observations."""
from typing import Any
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, ValidationError
from ..market_data.contracts import FuturesContractObservation, MarketIndexObservation
from ..market_data.futures_analytics import analyze_futures_curve
router=APIRouter(prefix="/api/futures",tags=["futures-intelligence"])
class FuturesAnalysisRequest(BaseModel):
 spot: dict[str,Any]
 contracts: list[dict[str,Any]]=Field(min_length=1,max_length=30)
 max_age_seconds: float=Field(default=120,gt=0,le=3600)
 max_timestamp_skew_seconds: float=Field(default=60,ge=0,le=600)
 min_abs_change_pct: float=Field(default=0,ge=0,le=20)
@router.post("/analyze")
def analyze(request:FuturesAnalysisRequest):
 """Analyze supplied normalized observations; never fetches or places orders."""
 try:
  spot=MarketIndexObservation.model_validate(request.spot)
  contracts=[FuturesContractObservation.model_validate(x) for x in request.contracts]
  return analyze_futures_curve(spot,contracts,max_age_seconds=request.max_age_seconds,max_timestamp_skew_seconds=request.max_timestamp_skew_seconds,min_abs_change_pct=request.min_abs_change_pct)
 except (ValidationError,ValueError) as exc:
  raise HTTPException(status_code=422,detail=str(exc)) from exc


class FuturesHistoricalValidationRequest(BaseModel):
    snapshots: list[dict[str, Any]] = Field(min_length=2, max_length=500)
    max_snapshot_gap_seconds: float = Field(default=86400, gt=0, le=604800)
    max_timestamp_skew_seconds: float = Field(default=60, ge=0, le=600)
    min_abs_change_pct: float = Field(default=0.05, ge=0, le=20)
    expiry_basis_threshold_pct: float = Field(default=0.10, ge=0, le=5)


@router.post("/history/validate")
def validate_futures_history_route(request: FuturesHistoricalValidationRequest):
    """Validate sequential normalized futures observations without look-ahead."""
    from ..market_data.futures_historical_validation import validate_futures_history

    try:
        return validate_futures_history(
            request.snapshots,
            max_snapshot_gap_seconds=request.max_snapshot_gap_seconds,
            max_timestamp_skew_seconds=request.max_timestamp_skew_seconds,
            min_abs_change_pct=request.min_abs_change_pct,
            expiry_basis_threshold_pct=request.expiry_basis_threshold_pct,
        )
    except (ValidationError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc
