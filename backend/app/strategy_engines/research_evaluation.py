"""Leakage-aware out-of-sample fold reporting and portfolio risk diagnostics.

Consumes caller-supplied realized research observations. It never fits models,
selects parameters, fetches market data, or changes source rows.
"""
from __future__ import annotations

from datetime import datetime
from math import isfinite, sqrt
from statistics import mean
from typing import Any, Iterable

from .evaluation import performance_metrics


def _aware(value: Any) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("timestamps must be non-empty ISO-8601 strings")
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("timestamps must be valid ISO-8601 values") from exc
    if stamp.tzinfo is None:
        raise ValueError("timestamps must include a timezone")
    return stamp


def _number(value: Any, name: str, *, minimum: float | None = None) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a finite number")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a finite number") from exc
    if not isfinite(result) or (minimum is not None and result < minimum):
        raise ValueError(f"{name} must be finite" + (f" and >= {minimum}" if minimum is not None else ""))
    return result


def _period_metrics(returns: list[float], periods_per_year: int) -> dict[str, Any]:
    if not returns:
        return {
            "period_count": 0, "cumulative_return_pct": None,
            "annualized_return_pct": None, "annualized_volatility_pct": None,
            "annualized_sharpe": None, "annualized_sortino": None,
            "max_drawdown_pct": 0.0,
        }
    equity = 1.0
    peak = 1.0
    max_dd = 0.0
    for ret in returns:
        if ret <= -100:
            raise ValueError("period returns must be greater than -100 percent")
        equity *= 1 + ret / 100
        peak = max(peak, equity)
        max_dd = max(max_dd, (peak - equity) / peak if peak else 0.0)
    avg = mean(returns)
    variance = sum((x - avg) ** 2 for x in returns) / (len(returns) - 1) if len(returns) > 1 else 0.0
    downside = [min(0.0, x) for x in returns]
    downside_deviation = sqrt(sum(x * x for x in downside) / len(downside)) if downside else 0.0
    vol = sqrt(variance)
    annual_return = ((equity ** (periods_per_year / len(returns))) - 1) * 100 if equity > 0 else -100.0
    return {
        "period_count": len(returns),
        "cumulative_return_pct": round((equity - 1) * 100, 4),
        "annualized_return_pct": round(annual_return, 4),
        "annualized_volatility_pct": round(vol * sqrt(periods_per_year), 4),
        "annualized_sharpe": round((avg / vol) * sqrt(periods_per_year), 4) if vol > 0 else None,
        "annualized_sortino": round((avg / downside_deviation) * sqrt(periods_per_year), 4) if downside_deviation > 0 else None,
        "max_drawdown_pct": round(max_dd * 100, 4),
    }


def evaluate_out_of_sample_folds(
    folds: Iterable[dict[str, Any]],
    *,
    holdout: dict[str, Any] | None = None,
    periods_per_year: int = 252,
) -> dict[str, Any]:
    """Summarize non-overlapping chronological test folds and a separate holdout.

    Each fold has a unique integer fold, periods with timestamp and net return_pct,
    and optional realized trade_returns_pct. The holdout uses the same shape but
    is reported separately and is never pooled into the fold aggregate.
    """
    if isinstance(periods_per_year, bool) or not isinstance(periods_per_year, int) or periods_per_year < 1:
        raise ValueError("periods_per_year must be a positive integer")
    raw_folds = list(folds)
    if not raw_folds:
        raise ValueError("at least one out-of-sample fold is required")

    seen_fold_ids: set[int] = set()
    previous_end: datetime | None = None
    pooled_period_returns: list[float] = []
    pooled_trade_returns: list[float] = []
    fold_reports = []

    def parse_periods(container: dict[str, Any], label: str) -> tuple[list[datetime], list[float]]:
        raw_periods = container.get("periods")
        if not isinstance(raw_periods, list) or not raw_periods:
            raise ValueError(f"{label} requires non-empty periods")
        stamps, returns = [], []
        for row in raw_periods:
            if not isinstance(row, dict):
                raise ValueError(f"{label} periods must be objects")
            stamps.append(_aware(row.get("timestamp")))
            returns.append(_number(row.get("return_pct"), f"{label} return_pct"))
        if any(stamps[i] <= stamps[i - 1] for i in range(1, len(stamps))):
            raise ValueError(f"{label} timestamps must be strictly increasing and unique")
        if any(value <= -100 for value in returns):
            raise ValueError(f"{label} returns must be greater than -100 percent")
        return stamps, returns

    for index, fold in enumerate(raw_folds, start=1):
        if not isinstance(fold, dict):
            raise ValueError("each fold must be an object")
        fold_id = fold.get("fold", index)
        if isinstance(fold_id, bool) or not isinstance(fold_id, int) or fold_id < 1 or fold_id in seen_fold_ids:
            raise ValueError("fold identifiers must be unique positive integers")
        seen_fold_ids.add(fold_id)
        stamps, returns = parse_periods(fold, f"fold {fold_id}")
        if previous_end is not None and stamps[0] <= previous_end:
            raise ValueError("test folds must be chronological and non-overlapping")
        previous_end = stamps[-1]
        trades = [_number(v, "trade return_pct") for v in fold.get("trade_returns_pct", [])]
        if any(v <= -100 for v in trades):
            raise ValueError("trade returns must be greater than -100 percent")
        pooled_period_returns.extend(returns)
        pooled_trade_returns.extend(trades)
        fold_reports.append({
            "fold": fold_id,
            "start": stamps[0].isoformat(),
            "end": stamps[-1].isoformat(),
            "metrics": {
                **_period_metrics(returns, periods_per_year),
                **performance_metrics(trades, returns),
            },
        })

    holdout_report = None
    if holdout is not None:
        if not isinstance(holdout, dict):
            raise ValueError("holdout must be an object")
        stamps, returns = parse_periods(holdout, "holdout")
        if previous_end is not None and stamps[0] <= previous_end:
            raise ValueError("holdout must begin strictly after the final test fold")
        trades = [_number(v, "holdout trade return_pct") for v in holdout.get("trade_returns_pct", [])]
        if any(v <= -100 for v in trades):
            raise ValueError("holdout trade returns must be greater than -100 percent")
        holdout_report = {
            "start": stamps[0].isoformat(),
            "end": stamps[-1].isoformat(),
            "metrics": {
                **_period_metrics(returns, periods_per_year),
                **performance_metrics(trades, returns),
            },
            "selection_policy": "reported separately; do not use to tune or select parameters",
        }

    return {
        "fold_count": len(fold_reports),
        "folds": fold_reports,
        "pooled_out_of_sample": {
            "metrics": {
                **_period_metrics(pooled_period_returns, periods_per_year),
                **performance_metrics(pooled_trade_returns, pooled_period_returns),
            },
            "pooling": "concatenated non-overlapping test periods in timestamp order",
        },
        "untouched_holdout": holdout_report,
        "integrity": {
            "fold_test_periods_non_overlapping": True,
            "folds_chronological": True,
            "holdout_excluded_from_fold_aggregate": True,
            "model_fitting_or_parameter_selection_performed": False,
            "input_observations_modified": False,
        },
        "limitations": [
            "Caller must ensure each fold's features, labels, fitting and parameter selection used training data only.",
            "This reporter cannot prove that a supplied holdout was never inspected or used for selection.",
            "Returns must already be net of the intended fees, taxes, slippage and fill assumptions.",
            "Annualization assumes equally spaced periods and the caller-supplied periods_per_year.",
        ],
    }


def portfolio_risk_metrics(
    observations: Iterable[dict[str, Any]],
    *,
    periods_per_year: int = 252,
) -> dict[str, Any]:
    """Calculate exposure, concentration, turnover and risk from portfolio snapshots.

    Each snapshot contains timestamp, positive equity, gross_exposure, net_exposure,
    turnover and positions with symbol and market_value.
    """
    if isinstance(periods_per_year, bool) or not isinstance(periods_per_year, int) or periods_per_year < 1:
        raise ValueError("periods_per_year must be a positive integer")
    rows = list(observations)
    if len(rows) < 2:
        raise ValueError("at least two chronological portfolio snapshots are required")
    stamps: list[datetime] = []
    equity_values: list[float] = []
    gross_ratios, net_ratios, turnovers = [], [], []
    max_weights, hhis, effective_counts = [], [], []

    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("each portfolio snapshot must be an object")
        stamps.append(_aware(row.get("timestamp")))
        equity = _number(row.get("equity"), "equity", minimum=0.0000001)
        gross = _number(row.get("gross_exposure"), "gross_exposure", minimum=0)
        net = _number(row.get("net_exposure"), "net_exposure")
        turnover = _number(row.get("turnover"), "turnover", minimum=0)
        positions = row.get("positions", [])
        if not isinstance(positions, list):
            raise ValueError("positions must be a list")
        abs_values = []
        symbol_values: dict[str, float] = {}
        for position in positions:
            if not isinstance(position, dict):
                raise ValueError("each position must be an object")
            symbol = position.get("symbol")
            if not isinstance(symbol, str) or not symbol.strip():
                raise ValueError("each position requires a non-empty symbol")
            value = _number(position.get("market_value"), "position market_value")
            absolute_value = abs(value)
            abs_values.append(absolute_value)
            symbol_values[symbol.strip().upper()] = symbol_values.get(symbol.strip().upper(), 0.0) + absolute_value
        if gross + 1e-9 < sum(abs_values):
            raise ValueError("gross_exposure cannot be below the sum of absolute position market values")
        if abs(net) > gross + 1e-9:
            raise ValueError("absolute net_exposure cannot exceed gross_exposure")
        weights = [value / equity for value in symbol_values.values()]
        hhi = sum(weight * weight for weight in weights)
        max_weights.append(max(weights, default=0.0))
        hhis.append(hhi)
        effective_counts.append(1 / hhi if hhi > 0 else 0.0)
        gross_ratios.append(gross / equity)
        net_ratios.append(net / equity)
        turnovers.append(turnover)
        equity_values.append(equity)

    if any(stamps[i] <= stamps[i - 1] for i in range(1, len(stamps))):
        raise ValueError("portfolio timestamps must be strictly increasing and unique")
    returns = [(equity_values[i] / equity_values[i - 1] - 1) * 100 for i in range(1, len(equity_values))]
    risk = _period_metrics(returns, periods_per_year)
    avg_equity = mean(equity_values)
    total_turnover = sum(turnovers)
    return {
        "snapshot_count": len(rows),
        "period_returns_pct": [round(value, 6) for value in returns],
        "performance": risk,
        "exposure": {
            "average_gross_exposure_pct_equity": round(mean(gross_ratios) * 100, 4),
            "maximum_gross_exposure_pct_equity": round(max(gross_ratios) * 100, 4),
            "average_net_exposure_pct_equity": round(mean(net_ratios) * 100, 4),
            "maximum_absolute_net_exposure_pct_equity": round(max(abs(x) for x in net_ratios) * 100, 4),
        },
        "concentration": {
            "maximum_single_position_pct_equity": round(max(max_weights) * 100, 4),
            "average_position_hhi": round(mean(hhis), 6),
            "average_effective_position_count": round(mean(effective_counts), 4),
        },
        "turnover": {
            "total_turnover": round(total_turnover, 4),
            "turnover_to_average_equity": round(total_turnover / avg_equity, 6),
        },
        "integrity": {
            "timestamps_chronological": True,
            "equity_curve_used_for_returns": True,
            "source_snapshots_modified": False,
        },
        "limitations": [
            "Snapshot exposures and position market values are caller-supplied; holdings and cash are not reconciled.",
            "External cash flows between snapshots distort equity-curve returns unless upstream equity is flow-adjusted.",
            "Concentration uses absolute position market value divided by portfolio equity; weights may exceed 100% under leverage.",
            "Turnover-to-equity is cumulative supplied turnover divided by average snapshot equity.",
            "Annualization assumes equally spaced snapshots and the caller-supplied periods_per_year.",
            "No VaR, expected shortfall, covariance estimation, margin, liquidity or stress scenarios are inferred.",
        ],
    }
