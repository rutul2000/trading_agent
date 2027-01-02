"""Compose stored multi-symbol lifecycle diagnostics with OOS portfolio research."""
from __future__ import annotations

from typing import Any

from .stored_multi_symbol_research import run_stored_multi_symbol_research
from .research_lifecycle import run_research_lifecycle
from .walk_forward_strategy_portfolio import evaluate_walk_forward_strategy_portfolio


def run_stored_multi_symbol_portfolio_lifecycle(
    candles_by_symbol: dict[str, list[dict[str, Any]]],
    *,
    timeframe: str,
    variants: list[dict[str, Any]],
    experiment_id: str | None = None,
    experiment_name: str = "Stored NSE walk-forward strategy portfolio",
    objective: str = "Evaluate symbol/strategy return sleeves with chronological lifecycle and train-only portfolio weighting.",
    code_revision: str = "unavailable",
    holdout_fraction: float = 0.20,
    fold_count: int = 4,
    periods_per_year: int = 252,
    benchmark_returns: list[dict[str, Any]] | None = None,
    block_length: int = 5,
    bootstrap_samples: int = 1000,
    bootstrap_seed: int = 7,
    min_train_observations: int = 20,
    max_gross_exposure_pct: float = 80.0,
    max_position_pct: float = 20.0,
    max_positions: int = 5,
    max_abs_correlation: float = 0.85,
    max_underlying_symbol_exposure_pct: float = 40.0,
    rebalance_cost_bps: float = 10.0,
) -> dict[str, Any]:
    """Run one stored trial matrix through both independent-trial and portfolio OOS diagnostics."""
    runner = run_stored_multi_symbol_research(
        candles_by_symbol,
        timeframe=timeframe,
        variants=variants,
        experiment_id=experiment_id,
        experiment_name=experiment_name,
        objective=objective,
        code_revision=code_revision,
    )
    lifecycle = run_research_lifecycle(
        runner,
        holdout_fraction=holdout_fraction,
        fold_count=fold_count,
        periods_per_year=periods_per_year,
        benchmark_returns=benchmark_returns,
        block_length=block_length,
        bootstrap_samples=bootstrap_samples,
        bootstrap_seed=bootstrap_seed,
    )
    portfolio = evaluate_walk_forward_strategy_portfolio(
        runner,
        holdout_fraction=holdout_fraction,
        fold_count=fold_count,
        periods_per_year=periods_per_year,
        min_train_observations=min_train_observations,
        max_gross_exposure_pct=max_gross_exposure_pct,
        max_position_pct=max_position_pct,
        max_positions=max_positions,
        max_abs_correlation=max_abs_correlation,
        max_underlying_symbol_exposure_pct=max_underlying_symbol_exposure_pct,
        rebalance_cost_bps=rebalance_cost_bps,
    )
    return {
        "runner": runner,
        "lifecycle": lifecycle,
        "portfolio": portfolio,
        "research_scope": "cross_sectional_symbol_strategy_return_sleeves",
        "automatic_strategy_selection": False,
        "paper_trading": True,
        "live_execution_enabled": False,
        "execution_allowed": False,
    }
