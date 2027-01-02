"""Read-only API for the portfolio research risk gateway."""
from __future__ import annotations

from typing import Any
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..strategy_engines.portfolio_risk import assess_portfolio_risk

router = APIRouter(prefix="/api/quantitative", tags=["quantitative-research"])


class PortfolioRiskRequest(BaseModel):
    holdings: list[dict[str, Any]] = Field(min_length=1, max_length=100)
    capital: float = Field(gt=0)
    returns_by_symbol: dict[str, list[float]]
    equity_curve: list[float] = Field(min_length=2)
    stress_scenarios: dict[str, dict[str, float]]
    max_annual_volatility_pct: float = Field(default=25.0, ge=0)
    max_drawdown_pct: float = Field(default=10.0, ge=0, le=100)
    max_stress_loss_pct: float = Field(default=5.0, ge=0, le=100)
    max_liquidation_days: float = Field(default=3.0, gt=0)
    max_margin_utilization_pct: float = Field(default=70.0, ge=0, le=100)
    max_participation_rate: float = Field(default=0.05, gt=0, le=0.25)
    periods_per_year: int = Field(default=252, ge=1, le=10000)


@router.post("/portfolio/risk-assess")
def assess_portfolio(request: PortfolioRiskRequest):
    """Assess research portfolio risks; never authorizes or places orders."""
    try:
        return assess_portfolio_risk(
            request.holdings,
            capital=request.capital,
            returns_by_symbol=request.returns_by_symbol,
            equity_curve=request.equity_curve,
            stress_scenarios=request.stress_scenarios,
            max_annual_volatility_pct=request.max_annual_volatility_pct,
            max_drawdown_pct=request.max_drawdown_pct,
            max_stress_loss_pct=request.max_stress_loss_pct,
            max_liquidation_days=request.max_liquidation_days,
            max_margin_utilization_pct=request.max_margin_utilization_pct,
            max_participation_rate=request.max_participation_rate,
            periods_per_year=request.periods_per_year,
        )
    except (TypeError, ValueError, KeyError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
