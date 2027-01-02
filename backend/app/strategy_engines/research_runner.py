"""Synchronized, registry-backed multi-strategy research runner.

The runner evaluates completed-bar signals on the next close-to-close return,
records every variant as a durable trial/run, and returns a common timestamp
grid suitable for downstream robustness diagnostics. It is research-only.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

import numpy as np
import pandas as pd

from .quantitative import evaluate_strategies
from . import experiment_registry
from .research_runs import start_trial_run, finish_trial_run, result_digest

SUPPORTED_STRATEGIES = {
    "ensemble",
    "trend_momentum",
    "mean_reversion",
    "breakout_structure",
    "volatility_expansion",
    "volume_flow",
}


def _canonical_digest(value: Any) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _metrics(net: np.ndarray, positions: np.ndarray) -> dict[str, Any]:
    equity = np.cumprod(1.0 + net) if len(net) else np.array([])
    peaks = np.maximum.accumulate(np.r_[1.0, equity])[1:] if len(net) else np.array([])
    drawdown = (peaks - equity) / peaks if len(net) else np.array([])
    wins, losses = net[net > 0], net[net < 0]
    std = float(np.std(net, ddof=1)) if len(net) > 1 else 0.0
    downside = net[net < 0]
    downside_std = float(np.std(downside, ddof=1)) if len(downside) > 1 else 0.0
    gross_profit = float(wins.sum())
    gross_loss = float(abs(losses.sum()))
    return {
        "bar_count": int(len(net)),
        "total_return_pct": round(float((equity[-1] - 1) * 100), 5) if len(net) else 0.0,
        "expectancy_per_bar_pct": round(float(np.mean(net) * 100), 6) if len(net) else 0.0,
        "sharpe_unannualized": round(float(np.mean(net) / std), 5) if std else None,
        "sortino_unannualized": round(float(np.mean(net) / downside_std), 5) if downside_std else None,
        "profit_factor": round(gross_profit / gross_loss, 5) if gross_loss else None,
        "max_drawdown_pct": round(float(np.max(drawdown) * 100), 5) if len(drawdown) else 0.0,
        "exposure_pct": round(float(np.mean(positions != 0) * 100), 4) if len(positions) else 0.0,
        "turnover_events": int(np.sum(np.abs(np.diff(np.r_[0.0, positions])) > 0)),
        "win_rate_pct": round(float(np.mean(net > 0) * 100), 4) if len(net) else None,
    }


def run_multi_strategy_research(
    candles: list[dict[str, Any]],
    symbol: str,
    timeframe: str,
    variants: list[dict[str, Any]],
    experiment_id: str | None = None,
    experiment_name: str = "Unified multi-strategy research",
    objective: str = "Compare synchronized strategy variants using next-bar close-to-close returns.",
    code_revision: str = "unavailable",
) -> dict[str, Any]:
    """Execute variants against one immutable candle payload and common OOS grid."""
    if len(candles) < 100:
        raise ValueError("At least 100 candles are required for the research runner")
    if not 1 <= len(variants) <= 30:
        raise ValueError("variants must contain between 1 and 30 strategy variants")
    signatures = set()
    for candidate in variants:
        if not isinstance(candidate, dict):
            raise ValueError("each variant must be a JSON object")
        key = str(candidate.get("strategy", "ensemble")).strip()
        if key not in SUPPORTED_STRATEGIES:
            raise ValueError(f"unsupported strategy '{key}'; choose from {', '.join(sorted(SUPPORTED_STRATEGIES))}")
        fee = float(candidate.get("fee_bps", 10.0))
        slip = float(candidate.get("slippage_bps", 5.0))
        if not np.isfinite(fee) or not np.isfinite(slip) or not 0 <= fee <= 500 or not 0 <= slip <= 500:
            raise ValueError("fee_bps and slippage_bps must be finite values between 0 and 500")
        signature = json.dumps({"strategy": key, "fee_bps": fee, "slippage_bps": slip}, sort_keys=True)
        if signature in signatures:
            raise ValueError("duplicate strategy variants are not allowed")
        signatures.add(signature)
    frame = pd.DataFrame(candles)
    required = {"time", "open", "high", "low", "close", "volume"}
    if not required.issubset(frame.columns):
        raise ValueError("candles must contain time and OHLCV fields")
    frame["time"] = pd.to_numeric(frame["time"], errors="coerce")
    if frame["time"].isna().any() or not np.isfinite(frame["time"].to_numpy(dtype=float)).all():
        raise ValueError("candle timestamps must be finite Unix timestamps")
    frame = frame.sort_values("time").reset_index(drop=True)
    if frame["time"].duplicated().any():
        raise ValueError("candle timestamps must be unique")
    frame.attrs["timeframe"] = timeframe
    data_digest = _canonical_digest(candles)
    experiment = (
        experiment_registry.get_experiment(experiment_id)
        if experiment_id
        else experiment_registry.create_experiment(
            experiment_name, objective,
            metadata={"workflow": "unified_multi_strategy_runner", "paper_only": True},
        )
    )
    experiment_id = experiment["experiment_id"]
    # One signal timestamp maps to the immediately following close return.
    timestamps = [datetime.fromtimestamp(int(x), tz=timezone.utc).isoformat() for x in frame["time"].iloc[60:].tolist()]
    close = pd.to_numeric(frame["close"], errors="coerce").to_numpy(dtype=float)
    period_returns = np.diff(close[59:]) / close[59:-1]
    results: list[dict[str, Any]] = []
    matrix: dict[str, list[dict[str, Any]]] = {}

    for variant in variants:
        strategy = str(variant.get("strategy", "ensemble")).strip()
        if strategy not in SUPPORTED_STRATEGIES:
            raise ValueError(f"unsupported strategy '{strategy}'; choose from {', '.join(sorted(SUPPORTED_STRATEGIES))}")
        fee_bps = float(variant.get("fee_bps", 10.0))
        slippage_bps = float(variant.get("slippage_bps", 5.0))
        if not np.isfinite(fee_bps) or not np.isfinite(slippage_bps) or not 0 <= fee_bps <= 500 or not 0 <= slippage_bps <= 500:
            raise ValueError("fee_bps and slippage_bps must be finite values between 0 and 500")
        parameters = {"strategy": strategy, "fee_bps": fee_bps, "slippage_bps": slippage_bps}
        trial = experiment_registry.register_trial(
            experiment_id=experiment_id,
            strategy_key=f"quantitative.{strategy}",
            strategy_version="1.0.0",
            parameters=parameters,
            universe={"symbol": symbol.strip().upper(), "timeframe": timeframe},
            data_provenance={
                "source": "caller_supplied_ohlcv",
                "candle_count": len(candles),
                "first_candle_time": int(frame["time"].iloc[0]),
                "last_candle_time": int(frame["time"].iloc[-1]),
                "payload_sha256": data_digest,
            },
            code_revision=code_revision,
        )
        run = start_trial_run(
            experiment_id, trial["trial_id"],
            metadata={"runner": "unified_multi_strategy", "strategy": strategy},
        )
        try:
            positions = []
            for end in range(60, len(frame)):
                analysis = evaluate_strategies(frame.iloc[:end], timeframe)
                if strategy == "ensemble":
                    action = analysis["ensemble"]["action"]
                else:
                    matches = [item for item in analysis["strategies"] if item["name"] == strategy]
                    if not matches:
                        raise ValueError(f"strategy output '{strategy}' was not produced")
                    action = matches[0]["action"]
                positions.append(1.0 if action == "BUY" else -1.0 if action == "SELL" else 0.0)
            position_array = np.asarray(positions, dtype=float)
            gross = position_array * period_returns[:len(position_array)]
            turnover = np.abs(position_array - np.r_[0.0, position_array[:-1]])
            cost = turnover * ((fee_bps + slippage_bps) / 10000.0)
            net = gross - cost
            if len(net) != len(timestamps):
                raise ValueError("internal synchronized return-grid length mismatch")
            series = [
                {"timestamp": timestamps[i], "return_pct": round(float(net[i] * 100), 8)}
                for i in range(len(net))
            ]
            metrics = _metrics(net, position_array)
            result = {
                "strategy": strategy,
                "parameters": parameters,
                "metrics": metrics,
                "period_returns": series,
                "method": "completed_bar_signal_applied_to_next_close_to_close_return",
                "limitations": [
                    "Caller-supplied candle provenance is identified by digest but not authenticated.",
                    "Fees and slippage are simplified basis-point assumptions; statutory taxes and market impact are not included.",
                    "No intrabar fills, partial fills, portfolio constraints, or funding model.",
                    "Sharpe and Sortino are unannualized; periods must be equally spaced for annualization.",
                ],
            }
            current = experiment_registry.get_trial(trial["trial_id"])
            if current["status"] == "registered":
                experiment_registry.append_trial_event(trial["trial_id"], "running", metadata={"run_id": run["run_id"]})
                experiment_registry.append_trial_event(trial["trial_id"], "completed", metadata={"run_id": run["run_id"]})
            finish_trial_run(
                run["run_id"], "completed", note="strategy variant completed",
                metadata={"result_sha256": result_digest(result), "bar_count": len(net)},
            )
            results.append({
                "trial_id": trial["trial_id"],
                "trial_fingerprint_sha256": trial["fingerprint_sha256"],
                "run_id": run["run_id"],
                **result,
            })
            matrix[trial["trial_id"]] = series
        except Exception as exc:
            finish_trial_run(
                run["run_id"], "failed", note=str(exc)[:500],
                metadata={"error_type": type(exc).__name__},
            )
            raise

    # Deterministic ordering and explicit timestamp equality make downstream
    # PBO/CSCV input assembly safe from silent misalignment.
    return {
        "experiment_id": experiment_id,
        "symbol": symbol.strip().upper(),
        "timeframe": timeframe,
        "variant_count": len(results),
        "common_return_observations": len(timestamps),
        "synchronized_return_matrix": {
            "timestamps": timestamps,
            "trial_returns_pct": matrix,
            "complete": all([len(values) == len(timestamps) for values in matrix.values()]),
        },
        "variants": results,
        "paper_trading": True,
        "live_execution_enabled": False,
        "selection_policy": "No winner is selected automatically; all variants remain research candidates.",
    }
