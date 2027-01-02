"""Read-only quantitative research endpoints."""
from __future__ import annotations

from typing import Any
import hashlib
import json
from datetime import datetime, timezone
import pandas as pd
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..strategy_engines.quantitative import evaluate_strategies, backtest_close_to_close
from ..strategy_engines.multi_timeframe import summarize_timeframe_alignment
from ..strategy_engines.candle_quality import analyze_candle_quality
from ..db import get_connection
from ..strategy_engines import experiment_registry
from ..strategy_engines.research_runs import start_trial_run, finish_trial_run, get_trial_run, result_digest
from ..strategy_engines.research_runner import run_multi_strategy_research
from ..strategy_engines.research_lifecycle import run_research_lifecycle
from ..strategy_engines.portfolio_construction import construct_research_portfolio
from ..strategy_engines.stored_portfolio_validation import assess_stored_equity_portfolio
from ..strategy_engines.stored_multi_symbol_research import run_stored_multi_symbol_research, run_stored_multi_symbol_research_lifecycle
from ..strategy_engines.stored_portfolio_research import construct_and_assess_stored_equity_portfolio
from ..strategy_engines.stored_multi_symbol_portfolio import run_stored_multi_symbol_portfolio_lifecycle

router = APIRouter(prefix="/api/quantitative", tags=["quantitative-research"])


def _resolve_stored_symbol(con, symbol: str, timeframe: str) -> str:
    """Prefer exchange-qualified NSE equity history, retaining legacy fallback.

    Explicitly qualified symbols are never rewritten: derivative contracts and
    non-NSE instruments must retain their exchange identity.
    """
    normalized = symbol.strip().upper()
    if ":" in normalized:
        return normalized

    qualified = f"NSE:{normalized}"
    row = con.execute(
        "SELECT 1 FROM candles WHERE symbol=? AND timeframe=? LIMIT 1",
        (qualified, timeframe),
    ).fetchone()
    if row:
        return qualified
    return normalized


class CandleResearchRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=40)
    timeframe: str = Field(min_length=1, max_length=20)
    candles: list[dict[str, Any]] = Field(min_length=60)
    fee_bps: float = Field(default=10.0, ge=0, le=500)
    slippage_bps: float = Field(default=5.0, ge=0, le=500)


@router.post("/analyze")
def analyze_candles(request: CandleResearchRequest):
    """Run all independent OHLCV strategies and the regime-aware ensemble."""
    try:
        frame = pd.DataFrame(request.candles)
        frame.attrs["timeframe"] = request.timeframe
        result = evaluate_strategies(frame, request.timeframe)
        result["symbol"] = request.symbol.strip().upper()
        return result
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/backtest")
def backtest_candles(request: CandleResearchRequest):
    """Run a chronological close-to-close research baseline with explicit costs."""
    try:
        frame = pd.DataFrame(request.candles)
        frame.attrs["timeframe"] = request.timeframe
        result = backtest_close_to_close(
            frame, fee_bps=request.fee_bps, slippage_bps=request.slippage_bps
        )
        result["symbol"] = request.symbol.strip().upper()
        result["timeframe"] = request.timeframe
        return result
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))



@router.get("/stored/analyze")
def analyze_stored_candles(
    symbol: str,
    timeframe: str = "5minute",
    limit: int = 500,
):
    """Analyze the latest locally stored candles; does not fabricate missing data."""
    if not symbol.strip() or len(symbol) > 40 or len(timeframe) > 20:
        raise HTTPException(status_code=400, detail="Invalid symbol or timeframe.")
    if limit < 60 or limit > 2000:
        raise HTTPException(status_code=400, detail="limit must be between 60 and 2000.")
    with get_connection() as con:
        resolved_symbol = _resolve_stored_symbol(con, symbol, timeframe)
        rows = con.execute(
            "SELECT time, open, high, low, close, volume FROM candles "
            "WHERE symbol=? AND timeframe=? ORDER BY time DESC LIMIT ?",
            (resolved_symbol, timeframe, limit),
        ).fetchall()
    candles = [dict(row) for row in reversed(rows)]
    if len(candles) < 60:
        raise HTTPException(
            status_code=422,
            detail=f"Only {len(candles)} stored candles available; at least 60 are required.",
        )
    try:
        result = evaluate_strategies(pd.DataFrame(candles), timeframe)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    result["symbol"] = symbol.strip().upper()
    result["data_source"] = "local_candles_database"
    result["latest_candle_time"] = candles[-1]["time"]
    return result


@router.get("/stored/backtest")
def backtest_stored_candles(
    symbol: str,
    timeframe: str = "5minute",
    limit: int = 1000,
    fee_bps: float = 10.0,
    slippage_bps: float = 5.0,
):
    """Backtest locally stored candles chronologically with explicit cost assumptions."""
    if not symbol.strip() or len(symbol) > 40 or len(timeframe) > 20:
        raise HTTPException(status_code=400, detail="Invalid symbol or timeframe.")
    if limit < 100 or limit > 2000:
        raise HTTPException(status_code=400, detail="limit must be between 100 and 2000.")
    with get_connection() as con:
        resolved_symbol = _resolve_stored_symbol(con, symbol, timeframe)
        rows = con.execute(
            "SELECT time, open, high, low, close, volume FROM candles "
            "WHERE symbol=? AND timeframe=? ORDER BY time DESC LIMIT ?",
            (resolved_symbol, timeframe, limit),
        ).fetchall()
    candles = [dict(row) for row in reversed(rows)]
    if len(candles) < 100:
        raise HTTPException(
            status_code=422,
            detail=f"Only {len(candles)} stored candles available; at least 100 are required.",
        )
    try:
        result = backtest_close_to_close(
            pd.DataFrame(candles), fee_bps=fee_bps, slippage_bps=slippage_bps
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    result["symbol"] = symbol.strip().upper()
    result["timeframe"] = timeframe
    result["data_source"] = "local_candles_database"
    result["history"] = {
        "available_valid_candles": len(candles),
        "requested_limit": limit,
        "requested_history_fully_available": len(candles) >= limit,
        "latest_candle_time": candles[-1]["time"],
    }
    return result


@router.get("/stored/data-quality")
def inspect_stored_candle_quality(
    symbol: str,
    timeframe: str = "5minute",
    limit: int = 500,
    max_age_hours: float = 24.0,
):
    """Inspect stored OHLCV integrity, history coverage, gaps and freshness."""
    normalized_symbol = symbol.strip().upper()
    allowed = {"minute", "1minute", "3minute", "5minute", "10minute",
               "15minute", "30minute", "60minute", "day"}
    if not normalized_symbol or len(normalized_symbol) > 40:
        raise HTTPException(status_code=400, detail="Invalid symbol.")
    if timeframe not in allowed:
        raise HTTPException(status_code=400, detail="Unsupported timeframe.")
    if limit < 1 or limit > 2000:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 2000.")
    if not 0 < max_age_hours <= 24 * 365:
        raise HTTPException(status_code=400, detail="max_age_hours must be greater than 0 and at most 8760.")
    with get_connection() as con:
        resolved_symbol = _resolve_stored_symbol(con, normalized_symbol, timeframe)
        rows = con.execute(
            "SELECT time, open, high, low, close, volume FROM candles "
            "WHERE symbol=? AND timeframe=? ORDER BY time DESC LIMIT ?",
            (resolved_symbol, timeframe, limit),
        ).fetchall()
    candles = [dict(row) for row in reversed(rows)]
    try:
        quality = analyze_candle_quality(
            candles, timeframe, requested_limit=limit, max_age_hours=max_age_hours
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {
        "symbol": normalized_symbol,
        "resolved_storage_symbol": resolved_symbol,
        "data_source": "local_candles_database",
        "quality": quality,
        "paper_trading": True,
        "live_execution_enabled": False,
    }


@router.get("/stored/multi-timeframe")
def analyze_stored_multi_timeframe(
    symbol: str,
    timeframes: str = "5minute,15minute,60minute,day",
    limit: int = 500,
    max_age_hours: float = 168.0,
):
    """Analyze independently persisted timeframe series; never resample candles."""
    normalized_symbol = symbol.strip().upper()
    requested = list(dict.fromkeys(item.strip() for item in timeframes.split(",") if item.strip()))
    allowed = {"minute", "1minute", "3minute", "5minute", "10minute",
               "15minute", "30minute", "60minute", "day"}
    if not normalized_symbol or len(normalized_symbol) > 40:
        raise HTTPException(status_code=400, detail="Invalid symbol.")
    if not requested or len(requested) > 6 or any(item not in allowed for item in requested):
        raise HTTPException(status_code=400, detail="Use 1 to 6 supported, comma-separated timeframes.")
    if limit < 60 or limit > 2000:
        raise HTTPException(status_code=400, detail="limit must be between 60 and 2000.")
    if not 1 <= max_age_hours <= 24 * 365:
        raise HTTPException(status_code=400, detail="max_age_hours must be between 1 and 8760.")

    now = int(datetime.now(timezone.utc).timestamp())
    timeframe_results = []
    with get_connection() as con:
        for timeframe in requested:
            resolved_symbol = _resolve_stored_symbol(con, normalized_symbol, timeframe)
            rows = con.execute(
                "SELECT time, open, high, low, close, volume FROM candles "
                "WHERE symbol=? AND timeframe=? ORDER BY time DESC LIMIT ?",
                (resolved_symbol, timeframe, limit),
            ).fetchall()
            candles = [dict(row) for row in reversed(rows)]
            if len(candles) < 60:
                timeframe_results.append({
                    "timeframe": timeframe, "status": "insufficient_history",
                    "available_candles": len(candles), "minimum_required": 60,
                    "analysis": None,
                })
                continue
            latest = int(candles[-1]["time"])
            age_hours = max(0.0, (now - latest) / 3600.0)
            stale = age_hours > max_age_hours
            try:
                analysis = evaluate_strategies(pd.DataFrame(candles), timeframe)
            except ValueError as exc:
                timeframe_results.append({
                    "timeframe": timeframe, "status": "invalid_data",
                    "available_candles": len(candles), "error": str(exc),
                    "analysis": None,
                })
                continue
            timeframe_results.append({
                "timeframe": timeframe,
                "status": "stale" if stale else "available",
                "available_candles": len(candles),
                "latest_candle_time": latest,
                "age_hours": round(age_hours, 2),
                "analysis": analysis,
            })

    alignment = summarize_timeframe_alignment(timeframe_results)
    return {
        "symbol": normalized_symbol,
        "data_source": "independently_persisted_local_candles",
        "timeframes": timeframe_results,
        "alignment": alignment,
        "freshness_policy": {"max_age_hours": max_age_hours},
        "paper_trading": True,
        "live_execution_enabled": False,
    }


class RegisteredBacktestRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=40)
    timeframe: str = Field(min_length=1, max_length=20)
    candles: list[dict[str, Any]] = Field(min_length=100)
    fee_bps: float = Field(default=10.0, ge=0, le=500)
    slippage_bps: float = Field(default=5.0, ge=0, le=500)
    experiment_id: str | None = Field(default=None, min_length=1, max_length=100)
    experiment_name: str = Field(default="Automated quantitative backtest research", min_length=1, max_length=160)
    objective: str = Field(default="Register every close-to-close backtest attempt for auditable research.", max_length=1000)
    code_revision: str = Field(default="unavailable", max_length=100)


@router.post("/registered-backtest")
def registered_backtest(request: RegisteredBacktestRequest):
    """Run a close-to-close backtest and automatically record its trial and run lifecycle.

    The caller may reuse an experiment_id to compare parameter variants. Each
    invocation gets a distinct immutable run record, including failed attempts.
    """
    normalized_symbol = request.symbol.strip().upper()
    candle_payload = json.dumps(
        request.candles, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    data_digest = hashlib.sha256(candle_payload.encode("utf-8")).hexdigest()
    experiment = (
        experiment_registry.get_experiment(request.experiment_id)
        if request.experiment_id
        else experiment_registry.create_experiment(
            request.experiment_name,
            request.objective,
            metadata={"workflow": "quantitative.registered_backtest", "paper_only": True},
        )
    )
    experiment_id = experiment["experiment_id"]
    trial = experiment_registry.register_trial(
        experiment_id=experiment_id,
        strategy_key="quantitative.close_to_close",
        strategy_version="1.0.0",
        parameters={"fee_bps": request.fee_bps, "slippage_bps": request.slippage_bps},
        universe={"symbol": normalized_symbol, "timeframe": request.timeframe},
        data_provenance={
            "source": "caller_supplied_ohlcv",
            "candle_count": len(request.candles),
            "first_candle_time": request.candles[0].get("time"),
            "last_candle_time": request.candles[-1].get("time"),
            "payload_sha256": data_digest,
        },
        code_revision=request.code_revision,
    )
    run = start_trial_run(
        experiment_id, trial["trial_id"],
        metadata={"endpoint": "/api/quantitative/registered-backtest", "data_source": "caller_supplied_ohlcv"},
    )
    try:
        frame = pd.DataFrame(request.candles)
        frame.attrs["timeframe"] = request.timeframe
        result = backtest_close_to_close(
            frame, fee_bps=request.fee_bps, slippage_bps=request.slippage_bps
        )
        result["symbol"] = normalized_symbol
        result["timeframe"] = request.timeframe
        digest = result_digest(result)
    except Exception as exc:
        finish_trial_run(run["run_id"], "failed", note=str(exc)[:500],
                         metadata={"error_type": type(exc).__name__})
        if isinstance(exc, (TypeError, ValueError)):
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        raise

    current_trial = experiment_registry.get_trial(trial["trial_id"])
    if current_trial["status"] == "registered":
        experiment_registry.append_trial_event(
            trial["trial_id"], "running", note="registered backtest execution started",
            metadata={"run_id": run["run_id"]},
        )
        experiment_registry.append_trial_event(
            trial["trial_id"], "completed", note="registered backtest completed",
            metadata={"run_id": run["run_id"]},
        )
    elif current_trial["status"] == "running":
        experiment_registry.append_trial_event(
            trial["trial_id"], "completed", note="registered backtest completed",
            metadata={"run_id": run["run_id"]},
        )
    completed_run = finish_trial_run(
        run["run_id"], "completed", note="backtest completed",
        metadata={"result_sha256": digest, "result_keys": sorted(result.keys())},
    )
    return {
        "experiment_id": experiment_id,
        "trial_id": trial["trial_id"],
        "trial_fingerprint_sha256": trial["fingerprint_sha256"],
        "run": completed_run,
        "result": result,
        "paper_trading": True,
        "live_execution_enabled": False,
        "provenance_note": "The payload digest identifies the submitted candle payload; it does not authenticate its upstream source.",
    }


@router.get("/research-runs/{run_id}")
def get_registered_research_run(run_id: str):
    """Retrieve an immutable execution-attempt lifecycle and metadata."""
    try:
        return get_trial_run(run_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc



class MultiStrategyResearchRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=40)
    timeframe: str = Field(min_length=1, max_length=20)
    candles: list[dict[str, Any]] = Field(min_length=100)
    variants: list[dict[str, Any]] = Field(min_length=1, max_length=30)
    experiment_id: str | None = Field(default=None, min_length=1, max_length=100)
    experiment_name: str = Field(default="Unified multi-strategy research", min_length=1, max_length=160)
    objective: str = Field(default="Compare synchronized strategy variants using next-bar close-to-close returns.", max_length=1000)
    code_revision: str = Field(default="unavailable", max_length=100)


@router.post("/research-run")
def run_multi_strategy(request: MultiStrategyResearchRequest):
    """Execute registered strategy variants on one common candle and return grid."""
    try:
        return run_multi_strategy_research(
            candles=request.candles,
            symbol=request.symbol,
            timeframe=request.timeframe,
            variants=request.variants,
            experiment_id=request.experiment_id,
            experiment_name=request.experiment_name,
            objective=request.objective,
            code_revision=request.code_revision,
        )
    except (TypeError, ValueError, KeyError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc



class AutomatedResearchLifecycleRequest(MultiStrategyResearchRequest):
    holdout_fraction: float = Field(default=0.20, ge=0.10, le=0.40)
    fold_count: int = Field(default=4, ge=2, le=8)
    periods_per_year: int = Field(default=252, ge=1, le=10000)
    benchmark_returns: list[dict[str, Any]] | None = None
    block_length: int = Field(default=5, ge=1, le=100)
    bootstrap_samples: int = Field(default=1000, ge=500, le=20000)
    bootstrap_seed: int = Field(default=7, ge=0, le=4294967295)


@router.post("/research-lifecycle")
def run_automated_research_lifecycle(request: AutomatedResearchLifecycleRequest):
    """Run variants and persist chronological OOS/holdout robustness diagnostics."""
    try:
        runner_result = run_multi_strategy_research(
            candles=request.candles,
            symbol=request.symbol,
            timeframe=request.timeframe,
            variants=request.variants,
            experiment_id=request.experiment_id,
            experiment_name=request.experiment_name,
            objective=request.objective,
            code_revision=request.code_revision,
        )
        lifecycle = run_research_lifecycle(
            runner_result,
            holdout_fraction=request.holdout_fraction,
            fold_count=request.fold_count,
            periods_per_year=request.periods_per_year,
            benchmark_returns=request.benchmark_returns,
            block_length=request.block_length,
            bootstrap_samples=request.bootstrap_samples,
            bootstrap_seed=request.bootstrap_seed,
        )
        return {"runner": runner_result, "lifecycle": lifecycle}
    except (TypeError, ValueError, KeyError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc



class ResearchPortfolioRequest(BaseModel):
    candidates: list[dict[str, Any]] = Field(min_length=1, max_length=100)
    capital: float = Field(gt=0)
    max_gross_exposure_pct: float = Field(default=80.0, ge=0, le=100)
    max_net_exposure_pct: float = Field(default=80.0, ge=0, le=100)
    max_position_pct: float = Field(default=10.0, ge=0, le=100)
    max_sector_exposure_pct: float = Field(default=25.0, ge=0, le=100)
    max_correlation: float = Field(default=0.85, ge=0, le=1)
    correlations: dict[str, dict[str, float]] | None = None


@router.post("/portfolio/construct")
def construct_portfolio(request: ResearchPortfolioRequest):
    """Create constrained research target weights; never emits execution instructions."""
    try:
        return construct_research_portfolio(
            request.candidates,
            capital=request.capital,
            max_gross_exposure_pct=request.max_gross_exposure_pct,
            max_net_exposure_pct=request.max_net_exposure_pct,
            max_position_pct=request.max_position_pct,
            max_sector_exposure_pct=request.max_sector_exposure_pct,
            max_correlation=request.max_correlation,
            correlations=request.correlations,
        )
    except (TypeError, ValueError, KeyError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc



class StoredPortfolioValidationRequest(BaseModel):
    allocations: list[dict[str, Any]] = Field(min_length=1, max_length=100)
    capital: float = Field(gt=0)
    limit: int = Field(default=252, ge=21, le=2000)
    max_age_hours: float = Field(default=72.0, gt=0, le=8760)
    max_annual_volatility_pct: float = Field(default=25.0, ge=0)
    max_drawdown_pct: float = Field(default=10.0, ge=0, le=100)
    max_stress_loss_pct: float = Field(default=5.0, ge=0, le=100)
    max_liquidation_days: float = Field(default=3.0, gt=0)
    max_margin_utilization_pct: float = Field(default=70.0, ge=0, le=100)
    max_participation_rate: float = Field(default=0.05, gt=0, le=0.25)


@router.post("/portfolio/validate-stored")
def validate_stored_portfolio(request: StoredPortfolioValidationRequest):
    """Assess equity allocations against exact-aligned locally stored daily candles."""
    symbols = []
    normalized_allocations = []
    for item in request.allocations:
        if not isinstance(item, dict):
            raise HTTPException(status_code=422, detail="each allocation must be an object")
        symbol = str(item.get("symbol", "")).strip().upper()
        if not symbol or len(symbol) > 40:
            raise HTTPException(status_code=422, detail="allocation symbols must be non-empty and at most 40 characters")
        if ":" in symbol and not symbol.startswith("NSE:"):
            raise HTTPException(status_code=422, detail="stored portfolio validation currently accepts NSE equity symbols only")
        qualified_symbol = symbol if symbol.startswith("NSE:") else f"NSE:{symbol}"
        symbols.append(qualified_symbol)
        normalized_allocations.append({**item, "symbol": qualified_symbol})
    if len(set(symbols)) != len(symbols):
        raise HTTPException(status_code=422, detail="allocation symbols must be unique")

    candles_by_symbol = {}
    with get_connection() as con:
        for symbol in symbols:
            resolved = symbol
            rows = con.execute(
                "SELECT time, open, high, low, close, volume FROM candles "
                "WHERE symbol=? AND timeframe='day' ORDER BY time DESC LIMIT ?",
                (resolved, request.limit),
            ).fetchall()
            candles = [dict(row) for row in reversed(rows)]
            if len(candles) < 21:
                raise HTTPException(
                    status_code=422,
                    detail=f"{symbol}: only {len(candles)} stored daily candles available; at least 21 are required.",
                )
            age_hours = max(0.0, (datetime.now(timezone.utc).timestamp() - int(candles[-1]["time"])) / 3600.0)
            if age_hours > request.max_age_hours:
                raise HTTPException(
                    status_code=422,
                    detail=f"{symbol}: latest stored daily candle is stale ({age_hours:.1f} hours old; limit {request.max_age_hours}).",
                )
            candles_by_symbol[symbol] = candles

    try:
        result = assess_stored_equity_portfolio(
            normalized_allocations,
            candles_by_symbol,
            capital=request.capital,
            max_annual_volatility_pct=request.max_annual_volatility_pct,
            max_drawdown_pct=request.max_drawdown_pct,
            max_stress_loss_pct=request.max_stress_loss_pct,
            max_liquidation_days=request.max_liquidation_days,
            max_margin_utilization_pct=request.max_margin_utilization_pct,
            max_participation_rate=request.max_participation_rate,
        )
    except (TypeError, ValueError, KeyError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    result["freshness_policy"] = {"max_age_hours": request.max_age_hours}
    return result


class StoredMultiSymbolResearchRequest(BaseModel):
    symbols: list[str] = Field(min_length=2, max_length=5)
    variants: list[dict[str, Any]] = Field(min_length=1, max_length=4)
    limit: int = Field(default=250, ge=100, le=300)
    max_age_hours: float = Field(default=72.0, gt=0, le=8760)
    experiment_id: str | None = Field(default=None, min_length=1, max_length=100)
    experiment_name: str = Field(default="Stored NSE multi-symbol research", min_length=1, max_length=160)
    objective: str = Field(default="Compare registered strategy variants across exact-aligned stored NSE symbols.", max_length=1000)
    code_revision: str = Field(default="unavailable", max_length=100)


@router.post("/stored/multi-symbol-research")
def run_stored_multi_symbol(request: StoredMultiSymbolResearchRequest):
    """Run registered strategy variants across exact-aligned stored NSE daily candles."""
    symbols = []
    for raw in request.symbols:
        symbol = str(raw).strip().upper()
        if not symbol or len(symbol) > 40:
            raise HTTPException(status_code=422, detail="symbols must be non-empty and at most 40 characters")
        if ":" in symbol and not symbol.startswith("NSE:"):
            raise HTTPException(status_code=422, detail="stored multi-symbol research accepts NSE equity symbols only")
        qualified = symbol if symbol.startswith("NSE:") else f"NSE:{symbol}"
        symbols.append(qualified)
    if len(set(symbols)) != len(symbols):
        raise HTTPException(status_code=422, detail="symbols must be unique")

    candles_by_symbol = {}
    with get_connection() as con:
        for symbol in symbols:
            rows = con.execute(
                "SELECT time, open, high, low, close, volume FROM candles "
                "WHERE symbol=? AND timeframe='day' ORDER BY time DESC LIMIT ?",
                (symbol, request.limit),
            ).fetchall()
            candles = [dict(row) for row in reversed(rows)]
            if len(candles) < 100:
                raise HTTPException(
                    status_code=422,
                    detail=f"{symbol}: only {len(candles)} stored daily candles available; at least 100 are required.",
                )
            age_hours = max(0.0, (datetime.now(timezone.utc).timestamp() - int(candles[-1]["time"])) / 3600.0)
            if age_hours > request.max_age_hours:
                raise HTTPException(
                    status_code=422,
                    detail=f"{symbol}: latest stored daily candle is stale ({age_hours:.1f} hours old; limit {request.max_age_hours}).",
                )
            candles_by_symbol[symbol] = candles

    try:
        result = run_stored_multi_symbol_research(
            candles_by_symbol,
            timeframe="day",
            variants=request.variants,
            experiment_id=request.experiment_id,
            experiment_name=request.experiment_name,
            objective=request.objective,
            code_revision=request.code_revision,
        )
    except (TypeError, ValueError, KeyError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    result["data_provenance"] = {
        "source": "local_candles_database",
        "timeframe": "day",
        "requested_limit": request.limit,
        "max_age_hours": request.max_age_hours,
        "storage_keys": sorted(candles_by_symbol),
        "no_resampling_or_forward_fill": True,
    }
    return result

class StoredMultiSymbolLifecycleRequest(BaseModel):
    symbols: list[str] = Field(min_length=2, max_length=5)
    variants: list[dict[str, Any]] = Field(min_length=1, max_length=4)
    limit: int = Field(default=250, ge=100, le=300)
    max_age_hours: float = Field(default=72.0, gt=0, le=8760)
    experiment_id: str | None = Field(default=None, min_length=1, max_length=100)
    experiment_name: str = Field(default="Stored NSE multi-symbol research lifecycle", min_length=1, max_length=160)
    objective: str = Field(default="Evaluate synchronized strategy trials across stored NSE symbols using chronological walk-forward and an isolated holdout.", max_length=1000)
    code_revision: str = Field(default="unavailable", max_length=100)
    holdout_fraction: float = Field(default=0.20, ge=0.10, le=0.40)
    fold_count: int = Field(default=4, ge=2, le=8)
    periods_per_year: int = Field(default=252, ge=1, le=10000)
    benchmark_returns: list[dict[str, Any]] | None = None
    block_length: int = Field(default=5, ge=1, le=100)
    bootstrap_samples: int = Field(default=1000, ge=500, le=20000)
    bootstrap_seed: int = Field(default=7, ge=0, le=4294967295)


@router.post("/stored/multi-symbol-research-lifecycle")
def run_stored_multi_symbol_lifecycle(request: StoredMultiSymbolLifecycleRequest):
    """Run stored NSE multi-symbol research and chronological OOS lifecycle diagnostics."""
    symbols = []
    for raw in request.symbols:
        symbol = str(raw).strip().upper()
        if not symbol or len(symbol) > 40:
            raise HTTPException(status_code=422, detail="symbols must be non-empty and at most 40 characters")
        if ":" in symbol and not symbol.startswith("NSE:"):
            raise HTTPException(status_code=422, detail="stored multi-symbol research accepts NSE equity symbols only")
        qualified = symbol if symbol.startswith("NSE:") else f"NSE:{symbol}"
        symbols.append(qualified)
    if len(set(symbols)) != len(symbols):
        raise HTTPException(status_code=422, detail="symbols must be unique")

    candles_by_symbol = {}
    now = datetime.now(timezone.utc).timestamp()
    with get_connection() as con:
        for symbol in symbols:
            rows = con.execute(
                "SELECT time, open, high, low, close, volume FROM candles "
                "WHERE symbol=? AND timeframe='day' ORDER BY time DESC LIMIT ?",
                (symbol, request.limit),
            ).fetchall()
            candles = [dict(row) for row in reversed(rows)]
            if len(candles) < 100:
                raise HTTPException(
                    status_code=422,
                    detail=f"{symbol}: only {len(candles)} stored daily candles available; at least 100 are required.",
                )
            age_hours = max(0.0, (now - int(candles[-1]["time"])) / 3600.0)
            if age_hours > request.max_age_hours:
                raise HTTPException(
                    status_code=422,
                    detail=f"{symbol}: latest stored daily candle is stale ({age_hours:.1f} hours old; limit {request.max_age_hours}).",
                )
            candles_by_symbol[symbol] = candles

    try:
        result = run_stored_multi_symbol_research_lifecycle(
            candles_by_symbol,
            timeframe="day",
            variants=request.variants,
            experiment_id=request.experiment_id,
            experiment_name=request.experiment_name,
            objective=request.objective,
            code_revision=request.code_revision,
            holdout_fraction=request.holdout_fraction,
            fold_count=request.fold_count,
            periods_per_year=request.periods_per_year,
            benchmark_returns=request.benchmark_returns,
            block_length=request.block_length,
            bootstrap_samples=request.bootstrap_samples,
            bootstrap_seed=request.bootstrap_seed,
        )
    except (TypeError, ValueError, KeyError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    result["data_provenance"] = {
        "source": "local_candles_database",
        "timeframe": "day",
        "requested_limit": request.limit,
        "max_age_hours": request.max_age_hours,
        "storage_keys": sorted(candles_by_symbol),
        "no_resampling_or_forward_fill": True,
    }
    return result



class StoredPortfolioResearchPipelineRequest(BaseModel):
    candidates: list[dict[str, Any]] = Field(min_length=1, max_length=50)
    capital: float = Field(gt=0)
    limit: int = Field(default=252, ge=21, le=2000)
    max_age_hours: float = Field(default=72.0, gt=0, le=8760)
    max_gross_exposure_pct: float = Field(default=80.0, ge=0, le=100)
    max_net_exposure_pct: float = Field(default=80.0, ge=0, le=100)
    max_position_pct: float = Field(default=10.0, ge=0, le=100)
    max_sector_exposure_pct: float = Field(default=25.0, ge=0, le=100)
    max_correlation: float = Field(default=0.85, ge=0, le=1)
    max_annual_volatility_pct: float = Field(default=25.0, ge=0)
    max_drawdown_pct: float = Field(default=10.0, ge=0, le=100)
    max_stress_loss_pct: float = Field(default=5.0, ge=0, le=100)
    max_liquidation_days: float = Field(default=3.0, gt=0)
    max_margin_utilization_pct: float = Field(default=70.0, ge=0, le=100)
    max_participation_rate: float = Field(default=0.05, gt=0, le=0.25)


@router.post("/portfolio/research-stored")
def research_stored_portfolio(request: StoredPortfolioResearchPipelineRequest):
    """Construct constrained NSE equity allocations and assess stored-history risk."""
    symbols: list[str] = []
    normalized_candidates: list[dict[str, Any]] = []
    for item in request.candidates:
        if not isinstance(item, dict):
            raise HTTPException(status_code=422, detail="each candidate must be an object")
        symbol = str(item.get("symbol", "")).strip().upper()
        if not symbol or len(symbol) > 40:
            raise HTTPException(status_code=422, detail="candidate symbols must be non-empty and at most 40 characters")
        if ":" in symbol and not symbol.startswith("NSE:"):
            raise HTTPException(status_code=422, detail="stored portfolio research accepts NSE equity symbols only")
        qualified = symbol if symbol.startswith("NSE:") else f"NSE:{symbol}"
        symbols.append(qualified)
        normalized_candidates.append({**item, "symbol": qualified})
    if len(set(symbols)) != len(symbols):
        raise HTTPException(status_code=422, detail="candidate symbols must be unique")

    candles_by_symbol: dict[str, list[dict[str, Any]]] = {}
    now = datetime.now(timezone.utc).timestamp()
    with get_connection() as con:
        for symbol in symbols:
            rows = con.execute(
                "SELECT time, open, high, low, close, volume FROM candles "
                "WHERE symbol=? AND timeframe='day' ORDER BY time DESC LIMIT ?",
                (symbol, request.limit),
            ).fetchall()
            candles = [dict(row) for row in reversed(rows)]
            if len(candles) < 21:
                raise HTTPException(
                    status_code=422,
                    detail=f"{symbol}: only {len(candles)} stored daily candles available; at least 21 are required.",
                )
            age_hours = max(0.0, (now - int(candles[-1]["time"])) / 3600.0)
            if age_hours > request.max_age_hours:
                raise HTTPException(
                    status_code=422,
                    detail=f"{symbol}: latest stored daily candle is stale ({age_hours:.1f} hours old; limit {request.max_age_hours}).",
                )
            candles_by_symbol[symbol] = candles

    try:
        result = construct_and_assess_stored_equity_portfolio(
            normalized_candidates,
            candles_by_symbol,
            capital=request.capital,
            max_gross_exposure_pct=request.max_gross_exposure_pct,
            max_net_exposure_pct=request.max_net_exposure_pct,
            max_position_pct=request.max_position_pct,
            max_sector_exposure_pct=request.max_sector_exposure_pct,
            max_correlation=request.max_correlation,
            max_annual_volatility_pct=request.max_annual_volatility_pct,
            max_drawdown_pct=request.max_drawdown_pct,
            max_stress_loss_pct=request.max_stress_loss_pct,
            max_liquidation_days=request.max_liquidation_days,
            max_margin_utilization_pct=request.max_margin_utilization_pct,
            max_participation_rate=request.max_participation_rate,
        )
    except (TypeError, ValueError, KeyError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    result["data_provenance"] = {
        "source": "local_candles_database",
        "timeframe": "day",
        "requested_limit": request.limit,
        "max_age_hours": request.max_age_hours,
        "candidate_storage_keys": sorted(candles_by_symbol),
        "no_resampling_or_forward_fill": True,
    }
    result["freshness_policy"] = {"max_age_hours": request.max_age_hours}
    return result



class StoredMultiSymbolPortfolioLifecycleRequest(StoredMultiSymbolLifecycleRequest):
    min_train_observations: int = Field(default=20, ge=20, le=250)
    max_gross_exposure_pct: float = Field(default=80.0, gt=0, le=100)
    max_position_pct: float = Field(default=20.0, gt=0, le=100)
    max_positions: int = Field(default=5, ge=1, le=100)
    max_abs_correlation: float = Field(default=0.85, ge=0, le=1)
    max_underlying_symbol_exposure_pct: float = Field(default=40.0, gt=0, le=100)
    rebalance_cost_bps: float = Field(default=10.0, ge=0, le=500)


@router.post("/stored/multi-symbol-portfolio-lifecycle")
def run_stored_multi_symbol_portfolio(request: StoredMultiSymbolPortfolioLifecycleRequest):
    """Run stored NSE strategy lifecycle plus leakage-safe OOS portfolio diagnostics."""
    symbols = []
    for raw in request.symbols:
        symbol = str(raw).strip().upper()
        if not symbol or len(symbol) > 40:
            raise HTTPException(status_code=422, detail="symbols must be non-empty and at most 40 characters")
        if ":" in symbol and not symbol.startswith("NSE:"):
            raise HTTPException(status_code=422, detail="stored multi-symbol portfolio research accepts NSE equity symbols only")
        qualified = symbol if symbol.startswith("NSE:") else f"NSE:{symbol}"
        symbols.append(qualified)
    if len(set(symbols)) != len(symbols):
        raise HTTPException(status_code=422, detail="symbols must be unique")

    candles_by_symbol = {}
    now = datetime.now(timezone.utc).timestamp()
    with get_connection() as con:
        for symbol in symbols:
            rows = con.execute(
                "SELECT time, open, high, low, close, volume FROM candles "
                "WHERE symbol=? AND timeframe='day' ORDER BY time DESC LIMIT ?",
                (symbol, request.limit),
            ).fetchall()
            candles = [dict(row) for row in reversed(rows)]
            if len(candles) < 100:
                raise HTTPException(
                    status_code=422,
                    detail=f"{symbol}: only {len(candles)} stored daily candles available; at least 100 are required.",
                )
            age_hours = max(0.0, (now - int(candles[-1]["time"])) / 3600.0)
            if age_hours > request.max_age_hours:
                raise HTTPException(
                    status_code=422,
                    detail=f"{symbol}: latest stored daily candle is stale ({age_hours:.1f} hours old; limit {request.max_age_hours}).",
                )
            candles_by_symbol[symbol] = candles

    try:
        result = run_stored_multi_symbol_portfolio_lifecycle(
            candles_by_symbol,
            timeframe="day",
            variants=request.variants,
            experiment_id=request.experiment_id,
            experiment_name=request.experiment_name,
            objective=request.objective,
            code_revision=request.code_revision,
            holdout_fraction=request.holdout_fraction,
            fold_count=request.fold_count,
            periods_per_year=request.periods_per_year,
            benchmark_returns=request.benchmark_returns,
            block_length=request.block_length,
            bootstrap_samples=request.bootstrap_samples,
            bootstrap_seed=request.bootstrap_seed,
            min_train_observations=request.min_train_observations,
            max_gross_exposure_pct=request.max_gross_exposure_pct,
            max_position_pct=request.max_position_pct,
            max_positions=request.max_positions,
            max_abs_correlation=request.max_abs_correlation,
            max_underlying_symbol_exposure_pct=request.max_underlying_symbol_exposure_pct,
            rebalance_cost_bps=request.rebalance_cost_bps,
        )
    except (TypeError, ValueError, KeyError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    result["data_provenance"] = {
        "source": "local_candles_database",
        "timeframe": "day",
        "requested_limit": request.limit,
        "max_age_hours": request.max_age_hours,
        "storage_keys": sorted(candles_by_symbol),
        "no_resampling_or_forward_fill": True,
    }
    return result
