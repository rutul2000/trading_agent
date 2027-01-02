"""Leakage-safe walk-forward portfolio diagnostics over strategy return sleeves.

Each symbol/strategy trial is a research sleeve. Weights are estimated only
from observations strictly preceding each test fold, then frozen through that
fold. The final holdout is weighted once using development observations only.
"""
from __future__ import annotations

from math import isfinite, sqrt
from statistics import mean, stdev
from typing import Any


def _finite(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be finite numeric data")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be finite numeric data") from exc
    if not isfinite(number) or number <= -100:
        raise ValueError(f"{field} must be finite and greater than -100 percent")
    return number


def _metrics(returns_pct: list[float], periods_per_year: int) -> dict[str, Any]:
    if not returns_pct:
        return {
            "observation_count": 0, "total_return_pct": 0.0,
            "annualized_volatility_pct": 0.0, "annualized_sharpe": None,
            "max_drawdown_pct": 0.0, "win_rate_pct": 0.0,
        }
    equity = 1.0
    peak = 1.0
    max_drawdown = 0.0
    for value in returns_pct:
        equity *= 1.0 + value / 100.0
        peak = max(peak, equity)
        if peak > 0:
            max_drawdown = max(max_drawdown, (peak - equity) / peak * 100.0)
    volatility = stdev(returns_pct) if len(returns_pct) > 1 else 0.0
    average = mean(returns_pct)
    annualized_vol = volatility * sqrt(periods_per_year)
    sharpe = (average / volatility * sqrt(periods_per_year)) if volatility > 1e-12 else None
    return {
        "observation_count": len(returns_pct),
        "total_return_pct": round((equity - 1.0) * 100.0, 6),
        "annualized_volatility_pct": round(annualized_vol, 6),
        "annualized_sharpe": round(sharpe, 6) if sharpe is not None else None,
        "max_drawdown_pct": round(max_drawdown, 6),
        "win_rate_pct": round(sum(value > 0 for value in returns_pct) / len(returns_pct) * 100.0, 6),
    }


def _correlation(left: list[float], right: list[float]) -> float:
    left_mean = mean(left)
    right_mean = mean(right)
    left_centered = [value - left_mean for value in left]
    right_centered = [value - right_mean for value in right]
    left_ss = sum(value * value for value in left_centered)
    right_ss = sum(value * value for value in right_centered)
    if left_ss <= 1e-20 or right_ss <= 1e-20:
        raise ValueError("cannot estimate correlation for a zero-variance sleeve")
    rho = sum(a * b for a, b in zip(left_centered, right_centered)) / sqrt(left_ss * right_ss)
    return max(-1.0, min(1.0, rho))


def _fit_weights(
    trial_returns: dict[str, list[float]],
    *,
    max_gross_exposure_pct: float,
    max_position_pct: float,
    max_positions: int,
    max_abs_correlation: float,
    min_train_observations: int,
    trial_to_symbol: dict[str, str],
    max_underlying_symbol_exposure_pct: float,
) -> dict[str, Any]:
    candidates = []
    for trial_id, values in sorted(trial_returns.items()):
        if len(values) < min_train_observations:
            raise ValueError("each training sleeve must meet min_train_observations")
        average = mean(values)
        volatility = stdev(values)
        if average <= 0 or volatility <= 1e-12:
            continue
        candidates.append({
            "trial_id": trial_id,
            "mean_return_pct": average,
            "volatility_pct": volatility,
            "risk_adjusted_score": average / volatility,
        })
    candidates.sort(key=lambda item: (-item["risk_adjusted_score"], item["trial_id"]))

    selected: list[dict[str, Any]] = []
    rejected: list[dict[str, str]] = []
    gross = 0.0
    symbol_exposure: dict[str, float] = {}
    for candidate in candidates:
        if len(selected) >= max_positions or gross >= max_gross_exposure_pct:
            rejected.append({"trial_id": candidate["trial_id"], "reason": "portfolio_limit_reached"})
            continue
        correlated = None
        for accepted in selected:
            rho = _correlation(
                trial_returns[candidate["trial_id"]],
                trial_returns[accepted["trial_id"]],
            )
            if abs(rho) >= max_abs_correlation:
                correlated = accepted["trial_id"]
                break
        if correlated is not None:
            rejected.append({
                "trial_id": candidate["trial_id"],
                "reason": f"correlation_limit_with_{correlated}",
            })
            continue
        symbol = trial_to_symbol[candidate["trial_id"]]
        remaining_symbol_capacity = max_underlying_symbol_exposure_pct - symbol_exposure.get(symbol, 0.0)
        if remaining_symbol_capacity <= 1e-12:
            rejected.append({"trial_id": candidate["trial_id"], "reason": "underlying_symbol_exposure_limit"})
            continue
        weight = min(max_position_pct, max_gross_exposure_pct - gross, remaining_symbol_capacity)
        if weight <= 1e-12:
            rejected.append({"trial_id": candidate["trial_id"], "reason": "exposure_limit_reached"})
            continue
        selected.append({
            "trial_id": candidate["trial_id"],
            "underlying_symbol": symbol,
            "weight_pct": round(weight, 6),
            "training_mean_return_pct": round(candidate["mean_return_pct"], 8),
            "training_volatility_pct": round(candidate["volatility_pct"], 8),
            "training_risk_adjusted_score": round(candidate["risk_adjusted_score"], 8),
        })
        gross += weight
        symbol_exposure[symbol] = symbol_exposure.get(symbol, 0.0) + weight
    return {
        "allocations": selected,
        "rejected": rejected,
        "gross_exposure_pct": round(gross, 6),
        "underlying_symbol_exposure_pct": {key: round(value, 6) for key, value in sorted(symbol_exposure.items())},
        "fit_observation_count": len(next(iter(trial_returns.values()))) if trial_returns else 0,
    }


def evaluate_walk_forward_strategy_portfolio(
    runner_result: dict[str, Any],
    *,
    holdout_fraction: float = 0.20,
    fold_count: int = 4,
    periods_per_year: int = 252,
    min_train_observations: int = 20,
    max_gross_exposure_pct: float = 80.0,
    max_position_pct: float = 20.0,
    max_positions: int = 5,
    max_abs_correlation: float = 0.85,
    max_underlying_symbol_exposure_pct: float = 40.0,
    rebalance_cost_bps: float = 10.0,
) -> dict[str, Any]:
    """Fit sleeve weights on prior data only and report sequential OOS folds/holdout."""
    if isinstance(holdout_fraction, bool) or not isinstance(holdout_fraction, (int, float)) or not 0.10 <= float(holdout_fraction) <= 0.40:
        raise ValueError("holdout_fraction must be between 0.10 and 0.40")
    if isinstance(fold_count, bool) or not isinstance(fold_count, int) or not 2 <= fold_count <= 8:
        raise ValueError("fold_count must be between 2 and 8")
    if isinstance(periods_per_year, bool) or not isinstance(periods_per_year, int) or periods_per_year < 1:
        raise ValueError("periods_per_year must be a positive integer")
    if isinstance(min_train_observations, bool) or not isinstance(min_train_observations, int) or min_train_observations < 20:
        raise ValueError("min_train_observations must be an integer of at least 20")
    for value, name, upper in (
        (max_gross_exposure_pct, "max_gross_exposure_pct", 100.0),
        (max_position_pct, "max_position_pct", 100.0),
        (max_abs_correlation, "max_abs_correlation", 1.0),
        (max_underlying_symbol_exposure_pct, "max_underlying_symbol_exposure_pct", 100.0),
        (rebalance_cost_bps, "rebalance_cost_bps", 500.0),
    ):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(float(value)) or not 0 <= float(value) <= upper:
            raise ValueError(f"{name} must be between 0 and {upper}")
    if isinstance(max_positions, bool) or not isinstance(max_positions, int) or not 1 <= max_positions <= 100:
        raise ValueError("max_positions must be between 1 and 100")
    if max_position_pct <= 0 or max_gross_exposure_pct <= 0:
        raise ValueError("exposure limits must be greater than zero")

    matrix = runner_result.get("synchronized_return_matrix")
    if not isinstance(matrix, dict) or matrix.get("complete") is not True:
        raise ValueError("runner result must contain a complete synchronized return matrix")
    timestamps = matrix.get("timestamps")
    source = matrix.get("trial_returns_pct")
    if not isinstance(timestamps, list) or len(timestamps) < 30 or len(set(timestamps)) != len(timestamps):
        raise ValueError("at least 30 unique synchronized timestamps are required")
    if not isinstance(source, dict) or not source or len(source) > 100:
        raise ValueError("trial_returns_pct must contain between 1 and 100 sleeves")
    normalized: dict[str, list[float]] = {}
    for trial_id, rows in sorted(source.items()):
        if not isinstance(trial_id, str) or not trial_id.strip() or not isinstance(rows, list) or len(rows) != len(timestamps):
            raise ValueError("every named trial sleeve must match the common timestamp grid")
        values = []
        for index, row in enumerate(rows):
            if not isinstance(row, dict) or row.get("timestamp") != timestamps[index]:
                raise ValueError("every sleeve must exactly match the common timestamp grid")
            values.append(_finite(row.get("return_pct"), f"{trial_id}.return_pct"))
        normalized[trial_id] = values

    per_symbol = runner_result.get("per_symbol")
    if not isinstance(per_symbol, dict) or not per_symbol:
        raise ValueError("runner result must include per_symbol trial provenance for concentration controls")
    trial_to_symbol: dict[str, str] = {}
    for raw_symbol, details in per_symbol.items():
        symbol = str(raw_symbol).strip().upper()
        variants = details.get("variants") if isinstance(details, dict) else None
        if not symbol.startswith("NSE:") or not isinstance(variants, list):
            raise ValueError("per_symbol trial provenance is invalid")
        for variant in variants:
            trial_id = variant.get("trial_id") if isinstance(variant, dict) else None
            if not isinstance(trial_id, str) or trial_id in trial_to_symbol:
                raise ValueError("per_symbol trial provenance must contain unique trial IDs")
            trial_to_symbol[trial_id] = symbol
    if set(trial_to_symbol) != set(normalized):
        raise ValueError("per_symbol trial provenance must exactly cover the synchronized return matrix")

    def _weight_map(fit: dict[str, Any]) -> dict[str, float]:
        return {item["trial_id"]: float(item["weight_pct"]) for item in fit["allocations"]}

    def _rebalance_turnover_pct(previous: dict[str, float], current: dict[str, float]) -> float:
        keys = set(previous) | set(current)
        return sum(abs(current.get(key, 0.0) - previous.get(key, 0.0)) for key in keys)

    def _apply_rebalance_cost(values: list[float], turnover_pct: float) -> tuple[list[float], float]:
        cost_pct = turnover_pct * float(rebalance_cost_bps) / 10000.0
        net_values = list(values)
        if net_values:
            net_values[0] -= cost_pct
        if any(value <= -100.0 for value in net_values):
            raise ValueError("portfolio rebalance costs produce a return at or below -100 percent")
        return net_values, cost_pct

    holdout_count = max(2, int(round(len(timestamps) * float(holdout_fraction))))
    development_count = len(timestamps) - holdout_count
    remaining = development_count - min_train_observations
    if remaining < fold_count:
        raise ValueError("development data must leave at least one OOS observation per fold after the initial training window")
    base, extra = divmod(remaining, fold_count)
    fold_sizes = [base + (1 if index < extra else 0) for index in range(fold_count)]
    cursor = min_train_observations
    fold_outputs = []
    all_oos_returns: list[float] = []
    previous_weights: dict[str, float] = {}
    for fold_index, test_size in enumerate(fold_sizes, start=1):
        training = {key: values[:cursor] for key, values in normalized.items()}
        fit = _fit_weights(
            training,
            max_gross_exposure_pct=float(max_gross_exposure_pct),
            max_position_pct=float(max_position_pct),
            max_positions=max_positions,
            max_abs_correlation=float(max_abs_correlation),
            min_train_observations=min_train_observations,
            trial_to_symbol=trial_to_symbol,
            max_underlying_symbol_exposure_pct=float(max_underlying_symbol_exposure_pct),
        )
        test_indices = range(cursor, cursor + test_size)
        gross_test_returns = []
        for index in test_indices:
            portfolio_return = sum(
                allocation["weight_pct"] / 100.0 * normalized[allocation["trial_id"]][index]
                for allocation in fit["allocations"]
            )
            gross_test_returns.append(portfolio_return)
        turnover_pct = _rebalance_turnover_pct(previous_weights, _weight_map(fit))
        test_returns, rebalance_cost_pct = _apply_rebalance_cost(gross_test_returns, turnover_pct)
        all_oos_returns.extend(test_returns)
        fold_outputs.append({
            "fold": fold_index,
            "training_observations": cursor,
            "test_timestamps": timestamps[cursor:cursor + test_size],
            "weights_fitted_before_test": True,
            "fit": fit,
            "rebalance": {
                "turnover_pct": round(turnover_pct, 6),
                "cost_bps": float(rebalance_cost_bps),
                "cost_pct_of_portfolio": round(rebalance_cost_pct, 8),
                "charged_on_first_test_observation": bool(test_returns),
            },
            "metrics": _metrics(test_returns, periods_per_year),
            "gross_portfolio_returns_pct": [round(value, 8) for value in gross_test_returns],
            "portfolio_returns_pct": [round(value, 8) for value in test_returns],
        })
        previous_weights = _weight_map(fit)
        cursor += test_size

    development = {key: values[:development_count] for key, values in normalized.items()}
    holdout_fit = _fit_weights(
        development,
        max_gross_exposure_pct=float(max_gross_exposure_pct),
        max_position_pct=float(max_position_pct),
        max_positions=max_positions,
        max_abs_correlation=float(max_abs_correlation),
        min_train_observations=min_train_observations,
        trial_to_symbol=trial_to_symbol,
        max_underlying_symbol_exposure_pct=float(max_underlying_symbol_exposure_pct),
    )
    gross_holdout_returns = [
        sum(
            allocation["weight_pct"] / 100.0 * normalized[allocation["trial_id"]][index]
            for allocation in holdout_fit["allocations"]
        )
        for index in range(development_count, len(timestamps))
    ]
    holdout_turnover_pct = _rebalance_turnover_pct(previous_weights, _weight_map(holdout_fit))
    holdout_returns, holdout_rebalance_cost_pct = _apply_rebalance_cost(gross_holdout_returns, holdout_turnover_pct)
    return {
        "method": "expanding_window_train_only_risk_adjusted_sleeve_selection_equal_capped_weights",
        "experiment_id": runner_result.get("experiment_id"),
        "trial_count": len(normalized),
        "development_observations": development_count,
        "initial_training_observations": min_train_observations,
        "fold_count": fold_count,
        "walk_forward_folds": fold_outputs,
        "combined_walk_forward_oos_metrics": _metrics(all_oos_returns, periods_per_year),
        "final_holdout": {
            "training_observations": development_count,
            "test_timestamps": timestamps[development_count:],
            "weights_fitted_only_on_development": True,
            "fit": holdout_fit,
            "rebalance": {
                "turnover_pct": round(holdout_turnover_pct, 6),
                "cost_bps": float(rebalance_cost_bps),
                "cost_pct_of_portfolio": round(holdout_rebalance_cost_pct, 8),
                "charged_on_first_test_observation": bool(holdout_returns),
            },
            "metrics": _metrics(holdout_returns, periods_per_year),
            "gross_portfolio_returns_pct": [round(value, 8) for value in gross_holdout_returns],
            "portfolio_returns_pct": [round(value, 8) for value in holdout_returns],
        },
        "portfolio_cost_model": {
            "rebalance_cost_bps_per_100pct_turnover": float(rebalance_cost_bps),
            "turnover_definition": "sum_absolute_change_in_sleeve_weight_percentages",
            "cost_timing": "deducted_from_first_return_of_each_oos_fold_and_final_holdout",
            "excludes_upstream_strategy_trade_costs": True,
            "not_a_statutory_nse_cost_schedule": True,
        },
        "integrity": {
            "strictly_expanding_training_window": True,
            "test_folds_non_overlapping": True,
            "holdout_excluded_from_all_weight_fitting": True,
            "holdout_excluded_from_walk_forward_fitting": True,
            "no_future_returns_used_for_weights": True,
            "source_trial_returns_modified": False,
            "automatic_live_strategy_selection": False,
        },
        "limitations": [
            "Each registered symbol/strategy trial is treated as a separate research return sleeve, not as an underlying stock holding.",
            "Weights are equal-capped among sleeves selected by training-window mean return divided by volatility; this is a transparent heuristic, not an optimizer.",
            "The walk-forward folds are research diagnostics and do not represent a live rebalance schedule.",
            "Portfolio rebalance friction is a caller-configured basis-point proxy, not a date-effective statutory NSE cost calculation; upstream strategy returns separately use simplified fee and slippage assumptions.",
            "Each underlying NSE symbol is capped across its strategy sleeves, but this is not a direct holdings, sector, liquidity, or market-impact model.",
            "Results are conditional on the complete supplied trial universe and do not establish profitability or deployment readiness.",
        ],
        "paper_trading": True,
        "live_execution_enabled": False,
        "execution_allowed": False,
    }
