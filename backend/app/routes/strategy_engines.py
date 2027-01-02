"""Read-only API for the four independent strategy engines."""
from __future__ import annotations

from typing import Any
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..strategy_engines.features import build_feature_snapshot
from ..strategy_engines.evaluation import performance_metrics
from ..strategy_engines.validation import (
    IndianMarketCostSchedule, chronological_walk_forward_splits,
    estimate_round_trip_cost,
)
from ..strategy_engines.market_costs import get_nse_cost_schedule
from ..strategy_engines.execution_simulation import simulate_next_bar_fills
from ..strategy_engines.research_evaluation import (
    evaluate_out_of_sample_folds, portfolio_risk_metrics,
)
from ..strategy_engines.ml_research import (
    evaluate_probability_calibration, evaluate_attribution_stability,
)
from ..strategy_engines.regime_research import evaluate_regime_classification
from ..strategy_engines.regime_performance import evaluate_regime_conditioned_performance
from ..strategy_engines.benchmark_research import evaluate_benchmark_relative_performance
from ..strategy_engines.oos_bootstrap import evaluate_active_return_bootstrap
from ..strategy_engines.backtest_overfitting import evaluate_probability_of_backtest_overfitting
from ..strategy_engines.deflated_sharpe import evaluate_deflated_sharpe_ratio
from ..strategy_engines import experiment_registry
from ..strategy_engines.equity_microstructure import analyze_equity_microstructure
from ..strategy_engines.unified_equity import analyze_unified_equity
from ..strategy_engines.unified_equity_data import assemble_stored_unified_equity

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


class EquityMicrostructureRequest(BaseModel):
    candles: list[dict[str, Any]] = Field(min_length=1)
    timeframe_minutes: int = Field(ge=1, le=60)
    opening_range_minutes: int = Field(default=15, ge=1, le=120)
    session_open: str = "09:15"
    session_close: str = "15:30"
    previous_session_candles: list[dict[str, Any]] | None = None
    previous_session_complete: bool = False
    volume_profile_bins: int = Field(default=24, ge=5, le=100)
    value_area_fraction: float = Field(default=0.70, ge=0.5, le=0.9)
    breakout_lookback: int = Field(default=20, ge=5, le=100)
    orb_confirmation_bars: int = Field(default=2, ge=1, le=5)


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


@router.post("/equity/microstructure")
def equity_microstructure(request: EquityMicrostructureRequest):
    """Run session-aware ORB/VWAP/levels/profile diagnostics on supplied candles."""
    try:
        return analyze_equity_microstructure(
            request.candles,
            timeframe_minutes=request.timeframe_minutes,
            opening_range_minutes=request.opening_range_minutes,
            session_open=request.session_open,
            session_close=request.session_close,
            previous_session_candles=request.previous_session_candles,
            previous_session_complete=request.previous_session_complete,
            volume_profile_bins=request.volume_profile_bins,
            value_area_fraction=request.value_area_fraction,
            breakout_lookback=request.breakout_lookback,
            orb_confirmation_bars=request.orb_confirmation_bars,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/performance-metrics")
def calculate_performance(request: PerformanceMetricsRequest):
    """Calculate descriptive backtest metrics from supplied chronological returns."""
    return performance_metrics(
        request.trade_returns_pct, request.period_returns_pct
    )



class UnifiedEquityRequest(BaseModel):
    features: dict[str, Any]
    microstructure: dict[str, Any] | None = None
    timeframe_alignment: dict[str, Any] | None = None
    market_context: dict[str, Any] | None = None


@router.post("/equity/unified")
def unified_equity(request: UnifiedEquityRequest):
    """Combine independently computed equity, MTF, microstructure and market evidence."""
    try:
        return analyze_unified_equity(
            features=request.features,
            microstructure=request.microstructure,
            timeframe_alignment=request.timeframe_alignment,
            market_context=request.market_context,
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc



@router.get("/equity/unified/stored")
def unified_equity_from_stored_data(
    symbol: str,
    timeframe: str = "5minute",
    limit: int = 1000,
    max_age_seconds: int = 900,
):
    """Assemble unified equity research from closed, independently stored candles."""
    try:
        return assemble_stored_unified_equity(
            symbol=symbol,
            timeframe=timeframe,
            limit=limit,
            max_age_seconds=max_age_seconds,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc



class WalkForwardRequest(BaseModel):
    observations: list[dict[str, Any]] = Field(min_length=3)
    train_size: int = Field(ge=2)
    test_size: int = Field(ge=1)
    step_size: int | None = Field(default=None, ge=1)
    gap: int = Field(default=0, ge=0)
    expanding: bool = True


class ValidationCostScheduleRequest(BaseModel):
    brokerage_per_order: float = Field(ge=0)
    brokerage_cap_per_order: float = Field(gt=0)
    stt_sell_rate: float = Field(ge=0, le=1)
    stt_buy_rate: float = Field(default=0, ge=0, le=1)
    exchange_transaction_rate: float = Field(ge=0, le=1)
    sebi_turnover_rate: float = Field(ge=0, le=1)
    gst_rate: float = Field(ge=0, le=1)
    stamp_buy_rate: float = Field(ge=0, le=1)
    slippage_rate_per_side: float = Field(default=0, ge=0, le=1)
    dp_charge_per_sell_order: float = Field(default=0, ge=0)
    schedule_name: str = ""
    effective_from: str = ""
    source_reference: str = ""


class ValidationRoundTripCostRequest(BaseModel):
    side: str
    quantity: int = Field(gt=0)
    entry_price: float = Field(gt=0)
    exit_price: float = Field(gt=0)
    schedule: ValidationCostScheduleRequest


@router.post("/validation/walk-forward-splits")
def validation_walk_forward_splits(request: WalkForwardRequest):
    """Create leakage-aware chronological train/gap/test windows."""
    try:
        return chronological_walk_forward_splits(
            request.observations,
            train_size=request.train_size,
            test_size=request.test_size,
            step_size=request.step_size,
            gap=request.gap,
            expanding=request.expanding,
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/validation/round-trip-cost")
def validation_round_trip_cost(request: ValidationRoundTripCostRequest):
    """Estimate round-trip charges using a caller-supplied, date-effective schedule."""
    try:
        schedule = IndianMarketCostSchedule(**request.schedule.model_dump())
        return estimate_round_trip_cost(
            side=request.side,
            quantity=request.quantity,
            entry_price=request.entry_price,
            exit_price=request.exit_price,
            schedule=schedule,
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class NSECostRegistryRequest(BaseModel):
    product: str
    as_of: str
    brokerage_per_order: float = Field(default=0, ge=0)
    brokerage_cap_per_order: float = Field(default=1, gt=0)
    dp_charge_per_sell_order: float = Field(default=0, ge=0)
    slippage_rate_per_side: float = Field(default=0, ge=0, le=1)


class EventDrivenFillRequest(BaseModel):
    bars: list[dict[str, Any]] = Field(min_length=1)
    orders: list[dict[str, Any]] = Field(min_length=1)
    max_participation_rate: float = Field(default=0.05, gt=0, le=0.25)
    adverse_slippage_bps: float = Field(default=5, ge=0, le=500)
    allow_partial_fills: bool = True


@router.post("/validation/nse-cost-schedule")
def validation_nse_cost_schedule(request: NSECostRegistryRequest):
    """Resolve a date-effective, source-backed NSE statutory cost schedule."""
    try:
        return get_nse_cost_schedule(
            request.product,
            as_of=request.as_of,
            brokerage_per_order=request.brokerage_per_order,
            brokerage_cap_per_order=request.brokerage_cap_per_order,
            dp_charge_per_sell_order=request.dp_charge_per_sell_order,
            slippage_rate_per_side=request.slippage_rate_per_side,
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/validation/event-driven-fills")
def validation_event_driven_fills(request: EventDrivenFillRequest):
    """Simulate conservative next-bar paper fills from supplied OHLCV observations."""
    try:
        return simulate_next_bar_fills(
            request.bars,
            request.orders,
            max_participation_rate=request.max_participation_rate,
            adverse_slippage_bps=request.adverse_slippage_bps,
            allow_partial_fills=request.allow_partial_fills,
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class OutOfSampleFoldRequest(BaseModel):
    folds: list[dict[str, Any]] = Field(min_length=1)
    holdout: dict[str, Any] | None = None
    periods_per_year: int = Field(default=252, ge=1, le=10000)


class PortfolioRiskRequest(BaseModel):
    observations: list[dict[str, Any]] = Field(min_length=2)
    periods_per_year: int = Field(default=252, ge=1, le=10000)


@router.post("/validation/out-of-sample")
def validation_out_of_sample(request: OutOfSampleFoldRequest):
    """Report chronological test-fold metrics and a separate untouched holdout."""
    try:
        return evaluate_out_of_sample_folds(
            request.folds,
            holdout=request.holdout,
            periods_per_year=request.periods_per_year,
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/validation/portfolio-risk")
def validation_portfolio_risk(request: PortfolioRiskRequest):
    """Calculate portfolio performance, exposure, concentration and turnover."""
    try:
        return portfolio_risk_metrics(
            request.observations,
            periods_per_year=request.periods_per_year,
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class ProbabilityCalibrationRequest(BaseModel):
    folds: list[dict[str, Any]] = Field(min_length=1)
    bins: int = Field(default=10, ge=2, le=50)
    threshold: float = Field(default=0.5, gt=0, lt=1)


class AttributionStabilityRequest(BaseModel):
    folds: list[dict[str, Any]] = Field(min_length=2)
    top_k: int = Field(default=10, ge=1, le=500)


@router.post("/research/probability-calibration")
def research_probability_calibration(request: ProbabilityCalibrationRequest):
    """Evaluate calibration from chronological, caller-supplied out-of-fold predictions."""
    try:
        return evaluate_probability_calibration(
            request.folds, bins=request.bins, threshold=request.threshold
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/research/attribution-stability")
def research_attribution_stability(request: AttributionStabilityRequest):
    """Compare caller-supplied feature attributions across independent folds."""
    try:
        return evaluate_attribution_stability(request.folds, top_k=request.top_k)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc



class RegimeClassificationRequest(BaseModel):
    folds: list[dict[str, Any]] = Field(min_length=1)
    regimes: list[str] = Field(min_length=2, max_length=20)


@router.post("/research/regime-classification")
def research_regime_classification(request: RegimeClassificationRequest):
    """Evaluate caller-supplied regime predictions across chronological OOF folds."""
    try:
        return evaluate_regime_classification(
            request.folds, regimes=request.regimes
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc



class RegimeConditionedPerformanceRequest(BaseModel):
    folds: list[dict[str, Any]] = Field(min_length=1)
    regimes: list[str] = Field(min_length=2, max_length=20)


@router.post("/research/regime-conditioned-performance")
def research_regime_conditioned_performance(request: RegimeConditionedPerformanceRequest):
    """Evaluate supplied strategy returns by regime across chronological OOS folds."""
    try:
        return evaluate_regime_conditioned_performance(
            request.folds, regimes=request.regimes
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class BenchmarkRelativePerformanceRequest(BaseModel):
    folds: list[dict[str, Any]] = Field(min_length=1)
    periods_per_year: int = Field(default=252, ge=1, le=10000)


@router.post("/research/benchmark-relative-performance")
def research_benchmark_relative_performance(request: BenchmarkRelativePerformanceRequest):
    """Compare paired strategy and benchmark returns across chronological OOS folds."""
    try:
        return evaluate_benchmark_relative_performance(
            request.folds, periods_per_year=request.periods_per_year
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class ActiveReturnBootstrapRequest(BaseModel):
    folds: list[dict[str, Any]] = Field(min_length=1)
    block_length: int = Field(default=5, ge=1, le=10000)
    bootstrap_samples: int = Field(default=2000, ge=500, le=20000)
    confidence_level: float = Field(default=0.95, ge=0.80, le=0.99)
    seed: int = Field(default=7, ge=0, le=4294967295)


@router.post("/research/active-return-bootstrap")
def research_active_return_bootstrap(request: ActiveReturnBootstrapRequest):
    """Estimate block-bootstrap uncertainty for paired OOS mean active returns."""
    try:
        return evaluate_active_return_bootstrap(
            request.folds,
            block_length=request.block_length,
            bootstrap_samples=request.bootstrap_samples,
            confidence_level=request.confidence_level,
            seed=request.seed,
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class BacktestOverfittingRequest(BaseModel):
    observations: list[dict[str, Any]] = Field(min_length=8)
    slices: int = Field(default=8, ge=4, le=16)
    selection_metric: str = "sharpe"
    max_partitions: int = Field(default=10000, ge=1, le=10000)


@router.post("/research/backtest-overfitting")
def research_backtest_overfitting(request: BacktestOverfittingRequest):
    """Estimate CSCV probability of backtest overfitting from supplied trials."""
    try:
        return evaluate_probability_of_backtest_overfitting(
            request.observations,
            slices=request.slices,
            selection_metric=request.selection_metric,
            max_partitions=request.max_partitions,
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class DeflatedSharpeRequest(BaseModel):
    observations: list[dict[str, Any]] = Field(min_length=3, max_length=1000000)
    trial_registry: list[dict[str, Any]] = Field(min_length=2, max_length=10000)
    effective_trial_count: int | None = Field(default=None, ge=2, le=10000)
    risk_free_rate_pct: float = Field(default=0.0, gt=-100.0)


@router.post("/research/deflated-sharpe")
def research_deflated_sharpe(request: DeflatedSharpeRequest):
    """Estimate DSR using selected returns and an auditable trial registry."""
    try:
        return evaluate_deflated_sharpe_ratio(
            request.observations,
            request.trial_registry,
            effective_trial_count=request.effective_trial_count,
            risk_free_rate_pct=request.risk_free_rate_pct,
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc



class ResearchExperimentCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    objective: str = Field(default="", max_length=2000)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ResearchTrialCreateRequest(BaseModel):
    strategy_key: str = Field(min_length=1, max_length=200)
    strategy_version: str = Field(min_length=1, max_length=100)
    parameters: dict[str, Any]
    universe: dict[str, Any]
    data_provenance: dict[str, Any]
    code_revision: str = Field(default="", max_length=200)


class ResearchTrialEventRequest(BaseModel):
    status: str
    note: str = Field(default="", max_length=2000)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ResearchEvaluationRecordRequest(BaseModel):
    diagnostic: str
    trial_ids: list[str] = Field(min_length=1, max_length=10000)
    report: dict[str, Any]


@router.post("/research/experiments")
def create_research_experiment(request: ResearchExperimentCreateRequest):
    """Create an immutable experiment container for strategy research trials."""
    try:
        return experiment_registry.create_experiment(
            request.name, request.objective, request.metadata
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/research/experiments")
def list_research_experiments(limit: int = 50):
    """List recent research experiments and their registered trial counts."""
    if limit < 1 or limit > 200:
        raise HTTPException(status_code=422, detail="limit must be between 1 and 200")
    return {"experiments": experiment_registry.list_experiments(limit=limit)}


@router.get("/research/experiments/{experiment_id}")
def get_research_experiment(experiment_id: str):
    """Return experiment metadata and its immutable trial identities."""
    try:
        return experiment_registry.get_experiment(experiment_id)
    except ValueError as exc:
        raise HTTPException(status_code=404 if "does not exist" in str(exc) else 422, detail=str(exc)) from exc


@router.post("/research/experiments/{experiment_id}/trials")
def register_research_trial(experiment_id: str, request: ResearchTrialCreateRequest):
    """Register a strategy configuration with a canonical SHA-256 fingerprint."""
    try:
        return experiment_registry.register_trial(
            experiment_id=experiment_id,
            strategy_key=request.strategy_key,
            strategy_version=request.strategy_version,
            parameters=request.parameters,
            universe=request.universe,
            data_provenance=request.data_provenance,
            code_revision=request.code_revision,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404 if "does not exist" in str(exc) else 422, detail=str(exc)) from exc


@router.get("/research/trials/{trial_id}")
def get_research_trial(trial_id: str):
    """Return an immutable trial definition and its append-only status history."""
    try:
        return experiment_registry.get_trial(trial_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/research/trials/{trial_id}/events")
def append_research_trial_event(trial_id: str, request: ResearchTrialEventRequest):
    """Append a validated trial lifecycle event; prior events are never overwritten."""
    try:
        return experiment_registry.append_trial_event(
            trial_id, request.status, request.note, request.metadata
        )
    except ValueError as exc:
        raise HTTPException(status_code=404 if "does not exist" in str(exc) else 422, detail=str(exc)) from exc


@router.post("/research/experiments/{experiment_id}/evaluations")
def record_research_evaluation(
    experiment_id: str, request: ResearchEvaluationRecordRequest
):
    """Persist an immutable snapshot of a caller-computed research diagnostic."""
    try:
        return experiment_registry.record_evaluation(
            experiment_id, request.diagnostic, request.trial_ids, request.report
        )
    except ValueError as exc:
        raise HTTPException(status_code=404 if "does not exist" in str(exc) else 422, detail=str(exc)) from exc


@router.get("/research/experiments/{experiment_id}/governance")
def research_experiment_governance(experiment_id: str):
    """Summarize trial lifecycle and diagnostic coverage without auto-selecting a strategy."""
    try:
        return experiment_registry.get_governance_report(experiment_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


class ResearchWalkForwardEvaluationRequest(BaseModel):
    trial_id: str = Field(min_length=1, max_length=100)
    folds: list[dict[str, Any]] = Field(min_length=1)
    holdout: dict[str, Any] | None = None
    periods_per_year: int = Field(default=252, ge=1, le=10000)


@router.post("/research/experiments/{experiment_id}/evaluate/walk-forward")
def evaluate_research_walk_forward(
    experiment_id: str, request: ResearchWalkForwardEvaluationRequest
):
    """Compute walk-forward OOS metrics and append them to the experiment registry."""
    try:
        return experiment_registry.evaluate_and_record_walk_forward(
            experiment_id,
            request.trial_id,
            request.folds,
            holdout=request.holdout,
            periods_per_year=request.periods_per_year,
        )
    except ValueError as exc:
        message = str(exc)
        status_code = 404 if "does not exist" in message else 422
        raise HTTPException(status_code=status_code, detail=message) from exc


class ResearchBenchmarkRelativeEvaluationRequest(BaseModel):
    trial_id: str = Field(min_length=1, max_length=100)
    folds: list[dict[str, Any]] = Field(min_length=1)
    periods_per_year: int = Field(default=252, ge=1, le=10000)


@router.post("/research/experiments/{experiment_id}/evaluate/benchmark-relative")
def evaluate_research_benchmark_relative(
    experiment_id: str, request: ResearchBenchmarkRelativeEvaluationRequest
):
    """Compute paired benchmark-relative OOS metrics and append them to the registry."""
    try:
        return experiment_registry.evaluate_and_record_benchmark_relative(
            experiment_id,
            request.trial_id,
            request.folds,
            periods_per_year=request.periods_per_year,
        )
    except ValueError as exc:
        message = str(exc)
        status_code = 404 if "does not exist" in message else 422
        raise HTTPException(status_code=status_code, detail=message) from exc



class ResearchActiveReturnBootstrapEvaluationRequest(BaseModel):
    trial_id: str = Field(min_length=1, max_length=100)
    folds: list[dict[str, Any]] = Field(min_length=1)
    block_length: int = Field(default=5, ge=1, le=10000)
    bootstrap_samples: int = Field(default=2000, ge=500, le=20000)
    confidence_level: float = Field(default=0.95, ge=0.80, le=0.99)
    seed: int = Field(default=7, ge=0, le=4294967295)


@router.post("/research/experiments/{experiment_id}/evaluate/active-return-bootstrap")
def evaluate_research_active_return_bootstrap(
    experiment_id: str, request: ResearchActiveReturnBootstrapEvaluationRequest
):
    """Compute paired active-return bootstrap uncertainty and persist the snapshot."""
    try:
        return experiment_registry.evaluate_and_record_active_return_bootstrap(
            experiment_id, request.trial_id, request.folds,
            block_length=request.block_length,
            bootstrap_samples=request.bootstrap_samples,
            confidence_level=request.confidence_level, seed=request.seed,
        )
    except ValueError as exc:
        message = str(exc)
        status_code = 404 if "does not exist" in message else 422
        raise HTTPException(status_code=status_code, detail=message) from exc


class ResearchBacktestOverfittingEvaluationRequest(BaseModel):
    observations: list[dict[str, Any]] = Field(min_length=8)
    slices: int = Field(default=8, ge=4, le=16)
    selection_metric: str = "sharpe"
    max_partitions: int = Field(default=10000, ge=1, le=10000)


@router.post("/research/experiments/{experiment_id}/evaluate/backtest-overfitting")
def evaluate_research_backtest_overfitting(
    experiment_id: str, request: ResearchBacktestOverfittingEvaluationRequest
):
    """Compute CSCV/PBO over all registered trials and persist the snapshot."""
    try:
        return experiment_registry.evaluate_and_record_backtest_overfitting(
            experiment_id, request.observations, slices=request.slices,
            selection_metric=request.selection_metric,
            max_partitions=request.max_partitions,
        )
    except ValueError as exc:
        message = str(exc)
        status_code = 404 if "does not exist" in message else 422
        raise HTTPException(status_code=status_code, detail=message) from exc


class ResearchDeflatedSharpeEvaluationRequest(BaseModel):
    observations: list[dict[str, Any]] = Field(min_length=3, max_length=1000000)
    effective_trial_count: int | None = Field(default=None, ge=2, le=10000)
    risk_free_rate_pct: float = Field(default=0.0, gt=-100.0)


@router.post("/research/experiments/{experiment_id}/evaluate/deflated-sharpe")
def evaluate_research_deflated_sharpe(
    experiment_id: str, request: ResearchDeflatedSharpeEvaluationRequest
):
    """Compute DSR from selected-trial returns and the complete registry."""
    try:
        return experiment_registry.evaluate_and_record_deflated_sharpe(
            experiment_id, request.observations,
            effective_trial_count=request.effective_trial_count,
            risk_free_rate_pct=request.risk_free_rate_pct,
        )
    except ValueError as exc:
        message = str(exc)
        status_code = 404 if "does not exist" in message else 422
        raise HTTPException(status_code=status_code, detail=message) from exc
