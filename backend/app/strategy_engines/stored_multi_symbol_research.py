"""Run registry-backed strategy variants across exact-aligned stored NSE symbols.

This orchestration preserves each symbol/variant as an independently registered
trial and combines their returns only when every symbol shares the same grid.
It does not rank symbols, construct allocations, or select a winning strategy.
"""
from __future__ import annotations

from math import isfinite
from typing import Any

from .research_runner import run_multi_strategy_research


def run_stored_multi_symbol_research(
    candles_by_symbol: dict[str, list[dict[str, Any]]],
    *,
    timeframe: str,
    variants: list[dict[str, Any]],
    experiment_id: str | None = None,
    experiment_name: str = "Stored NSE multi-symbol research",
    objective: str = "Compare registered strategy variants across exact-aligned stored NSE symbols.",
    code_revision: str = "unavailable",
) -> dict[str, Any]:
    """Run identical variants for 2–10 symbols on one exact timestamp grid."""
    if not isinstance(candles_by_symbol, dict) or not 2 <= len(candles_by_symbol) <= 5:
        raise ValueError("candles_by_symbol must contain between 2 and 5 symbols")
    if timeframe != "day":
        raise ValueError("stored multi-symbol research currently supports daily candles only")
    if not isinstance(variants, list) or not 1 <= len(variants) <= 4:
        raise ValueError("variants must contain between 1 and 4 strategy variants")

    normalized: dict[str, list[dict[str, Any]]] = {}
    reference_grid: list[int] | None = None
    for raw_symbol in sorted(candles_by_symbol):
        symbol = str(raw_symbol).strip().upper()
        if not symbol.startswith("NSE:") or len(symbol) > 45:
            raise ValueError("all symbols must be exchange-qualified NSE equity symbols")
        if symbol in normalized:
            raise ValueError("symbols must be unique after normalization")
        candles = candles_by_symbol[raw_symbol]
        if not isinstance(candles, list) or len(candles) < 100 or len(candles) > 300:
            raise ValueError(f"{symbol} must contain between 100 and 300 stored daily candles")
        grid: list[int] = []
        previous = None
        checked: list[dict[str, Any]] = []
        for index, candle in enumerate(candles):
            if not isinstance(candle, dict):
                raise ValueError(f"{symbol} candle {index} must be an object")
            try:
                if isinstance(candle["time"], bool):
                    raise ValueError("boolean timestamp")
                if any(isinstance(candle[key], bool) for key in ("open", "high", "low", "close", "volume")):
                    raise ValueError("boolean OHLCV value")
                raw_timestamp = float(candle["time"])
                if not isfinite(raw_timestamp) or not raw_timestamp.is_integer():
                    raise ValueError(f"{symbol} candle {index} timestamp must be a finite integer")
                timestamp = int(raw_timestamp)
                values = {key: float(candle[key]) for key in ("open", "high", "low", "close", "volume")}
            except (KeyError, TypeError, ValueError, OverflowError) as exc:
                raise ValueError(f"{symbol} candle {index} has invalid OHLCV data") from exc
            if any(not isfinite(value) for value in values.values()):
                raise ValueError(f"{symbol} candle {index} has non-finite OHLCV data")
            if timestamp <= 0 or (previous is not None and timestamp <= previous):
                raise ValueError(f"{symbol} timestamps must be positive, unique and chronological")
            if min(values["open"], values["high"], values["low"], values["close"]) <= 0 or values["volume"] < 0:
                raise ValueError(f"{symbol} candle {index} has invalid prices or volume")
            if values["high"] < max(values["open"], values["low"], values["close"]) or values["low"] > min(values["open"], values["high"], values["close"]):
                raise ValueError(f"{symbol} candle {index} has inconsistent OHLC values")
            previous = timestamp
            grid.append(timestamp)
            checked.append({"time": timestamp, **values})
        if reference_grid is None:
            reference_grid = grid
        elif grid != reference_grid:
            raise ValueError("stored daily candle timestamps must exactly match across all symbols; missing sessions are not filled")
        normalized[symbol] = checked

    results_by_symbol: dict[str, dict[str, Any]] = {}
    combined_returns: dict[str, list[dict[str, Any]]] = {}
    common_timestamps: list[str] | None = None
    active_experiment_id = experiment_id

    for symbol, candles in normalized.items():
        result = run_multi_strategy_research(
            candles=candles,
            symbol=symbol,
            timeframe=timeframe,
            variants=variants,
            experiment_id=active_experiment_id,
            experiment_name=experiment_name,
            objective=objective,
            code_revision=code_revision,
        )
        active_experiment_id = result["experiment_id"]
        matrix = result["synchronized_return_matrix"]
        timestamps = matrix["timestamps"]
        if common_timestamps is None:
            common_timestamps = timestamps
        elif timestamps != common_timestamps:
            raise ValueError("strategy return grids must exactly match across all symbols")
        for trial_id, series in matrix["trial_returns_pct"].items():
            if trial_id in combined_returns:
                raise ValueError("duplicate trial ID returned across symbols")
            combined_returns[trial_id] = series
        results_by_symbol[symbol] = {
            "variant_count": result["variant_count"],
            "common_return_observations": result["common_return_observations"],
            "variants": result["variants"],
        }

    return {
        "experiment_id": active_experiment_id,
        "timeframe": timeframe,
        "symbols": sorted(normalized),
        "symbol_count": len(normalized),
        "variants_per_symbol": len(variants),
        "registered_trial_count": len(combined_returns),
        "per_symbol": results_by_symbol,
        "synchronized_return_matrix": {
            "timestamps": common_timestamps or [],
            "trial_returns_pct": combined_returns,
            "complete": bool(common_timestamps) and all(
                len(series) == len(common_timestamps) for series in combined_returns.values()
            ),
            "alignment_policy": "exact_timestamp_grid_across_all_symbols",
        },
        "research_boundaries": [
            "Each symbol/strategy pair remains a separate registered trial; returns are not silently averaged across symbols.",
            "The output is a synchronized research matrix, not a portfolio backtest or allocation recommendation.",
            "No strategy or symbol is selected automatically.",
            "Stored NSE symbol keys identify the database namespace but do not independently authenticate candle provenance.",
            "The underlying runner applies completed-bar signals to the next close-to-close return and uses simplified fee/slippage basis-point assumptions.",
        ],
        "paper_trading": True,
        "live_execution_enabled": False,
        "execution_allowed": False,
    }

def run_stored_multi_symbol_research_lifecycle(
    candles_by_symbol: dict[str, list[dict[str, Any]]],
    *,
    timeframe: str,
    variants: list[dict[str, Any]],
    experiment_id: str | None = None,
    experiment_name: str = "Stored NSE multi-symbol research lifecycle",
    objective: str = "Evaluate synchronized strategy trials across stored NSE symbols using chronological walk-forward and an isolated holdout.",
    code_revision: str = "unavailable",
    holdout_fraction: float = 0.20,
    fold_count: int = 4,
    periods_per_year: int = 252,
    benchmark_returns: list[dict[str, Any]] | None = None,
    block_length: int = 5,
    bootstrap_samples: int = 1000,
    bootstrap_seed: int = 7,
) -> dict[str, Any]:
    """Run synchronized stored-symbol research and immediately evaluate its complete trial matrix.

    Every symbol/variant remains an independent registered trial. The lifecycle
    evaluator receives the full matrix once, so its complete-universe checks
    can gate PBO and its chronological holdout remains isolated.
    """
    from .research_lifecycle import run_research_lifecycle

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
    return {
        "runner": runner,
        "lifecycle": lifecycle,
        "research_scope": "cross-sectional_symbol_strategy_trials",
        "automatic_strategy_selection": False,
        "paper_trading": True,
        "live_execution_enabled": False,
        "execution_allowed": False,
    }
