"""Deflated Sharpe Ratio diagnostics with an explicit trial-universe audit.

Consumes one selected strategy's chronological out-of-sample period returns and
a caller-supplied registry of all strategy trials. It does not fit, select,
optimize, fetch market data, or persist/mutate research observations.
"""
from __future__ import annotations

from datetime import datetime
from math import exp, isfinite, sqrt
from statistics import NormalDist, mean, stdev
from typing import Any


_EULER_MASCHERONI = 0.5772156649015329
_NORMAL = NormalDist()


def _timestamp(value: Any) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("timestamps must be non-empty ISO-8601 strings")
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("timestamps must be valid ISO-8601 values") from exc
    if stamp.tzinfo is None:
        raise ValueError("timestamps must include a timezone")
    return stamp


def _finite(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a finite number")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a finite number") from exc
    if not isfinite(result):
        raise ValueError(f"{field} must be a finite number")
    return result


def evaluate_deflated_sharpe_ratio(
    observations: list[dict[str, Any]],
    trial_registry: list[dict[str, Any]],
    *,
    effective_trial_count: int | None = None,
    risk_free_rate_pct: float = 0.0,
) -> dict[str, Any]:
    """Estimate DSR for selected returns, conditional on the supplied trial set.

    Returns and risk-free rate are expressed in percentage points per observation
    (not decimals). The registry must include the selected trial and every
    discarded/rejected candidate that informed selection.
    """
    if not isinstance(observations, list) or len(observations) < 3:
        raise ValueError("at least three chronological return observations are required")
    if len(observations) > 1_000_000:
        raise ValueError("observation count exceeds the 1000000 limit")
    if not isinstance(trial_registry, list) or not 2 <= len(trial_registry) <= 10000:
        raise ValueError("trial_registry must contain between 2 and 10000 trials")
    risk_free = _finite(risk_free_rate_pct, "risk_free_rate_pct")
    if risk_free <= -100:
        raise ValueError("risk_free_rate_pct must be greater than -100 percent")

    trial_ids: set[str] = set()
    selected_count = 0
    statuses: dict[str, int] = {"selected": 0, "discarded": 0, "rejected": 0}
    for item in trial_registry:
        if not isinstance(item, dict):
            raise ValueError("each trial_registry entry must be an object")
        trial_id = item.get("trial_id")
        status = item.get("status")
        if not isinstance(trial_id, str) or not trial_id.strip():
            raise ValueError("each trial requires a non-empty trial_id")
        if trial_id.strip() in trial_ids:
            raise ValueError("trial_id values must be unique")
        trial_ids.add(trial_id.strip())
        if status not in statuses:
            raise ValueError("trial status must be selected, discarded, or rejected")
        statuses[status] += 1
        if status == "selected":
            selected_count += 1
    if selected_count != 1:
        raise ValueError("trial_registry must contain exactly one selected trial")
    if statuses["discarded"] + statuses["rejected"] < 1:
        raise ValueError("trial_registry must include discarded or rejected trials")

    effective = len(trial_registry) if effective_trial_count is None else effective_trial_count
    if isinstance(effective, bool) or not isinstance(effective, int) or not 2 <= effective <= len(trial_registry):
        raise ValueError("effective_trial_count must be an integer between 2 and the trial registry size")

    timestamps: list[datetime] = []
    returns: list[float] = []
    for row in observations:
        if not isinstance(row, dict):
            raise ValueError("each observation must be an object")
        timestamps.append(_timestamp(row.get("timestamp")))
        value = _finite(row.get("return_pct"), "return_pct")
        if value <= -100:
            raise ValueError("return_pct must be greater than -100 percent")
        returns.append(value - risk_free)
    if any(timestamps[i] <= timestamps[i - 1] for i in range(1, len(timestamps))):
        raise ValueError("timestamps must be strictly chronological (strictly increasing and unique)")

    count = len(returns)
    average = mean(returns)
    deviation = stdev(returns)
    if deviation <= 0 or not isfinite(deviation):
        raise ValueError("selected strategy excess returns must have non-zero sample volatility")
    sharpe = average / deviation

    central = [value - average for value in returns]
    m2 = sum(value * value for value in central) / count
    if m2 <= 0:
        raise ValueError("selected strategy excess returns must have non-zero variance")
    skewness = (sum(value ** 3 for value in central) / count) / (m2 ** 1.5)
    pearson_kurtosis = (sum(value ** 4 for value in central) / count) / (m2 ** 2)

    variance_numerator = (
        1.0 - skewness * sharpe
        + ((pearson_kurtosis - 1.0) / 4.0) * sharpe * sharpe
    )
    sharpe_variance = variance_numerator / (count - 1)
    if not isfinite(sharpe_variance) or sharpe_variance <= 0:
        raise ValueError("Sharpe standard-error estimate is not positive; inspect sample distribution")
    sharpe_se = sqrt(sharpe_variance)

    # Expected maximum of N independent standard-normal trials, scaled by the
    # estimated standard error of the observed Sharpe. The effective count is
    # caller-supplied because trial dependence cannot be inferred from one series.
    z1 = _NORMAL.inv_cdf(1.0 - 1.0 / effective)
    z2 = _NORMAL.inv_cdf(1.0 - 1.0 / (effective * exp(1.0)))
    expected_max = sharpe_se * (
        (1.0 - _EULER_MASCHERONI) * z1 + _EULER_MASCHERONI * z2
    )
    dsr_z = (sharpe - expected_max) / sharpe_se
    dsr = _NORMAL.cdf(dsr_z)

    return {
        "method": "deflated_sharpe_ratio",
        "selected_trial_id": next(item["trial_id"].strip() for item in trial_registry if item["status"] == "selected"),
        "observation_count": count,
        "return_convention": "percentage_points_per_observation",
        "risk_free_rate_pct_per_observation": round(risk_free, 10),
        "sharpe": {
            "observed_unannualized": round(sharpe, 10),
            "standard_error": round(sharpe_se, 10),
            "skewness": round(skewness, 10),
            "pearson_kurtosis": round(pearson_kurtosis, 10),
        },
        "selection_bias": {
            "trial_count": len(trial_registry),
            "effective_independent_trial_count": effective,
            "trial_status_counts": statuses,
            "expected_max_sharpe_under_null": round(expected_max, 10),
            "effective_trial_assumption": (
                "The effective independent trial count is caller-supplied; "
                "the diagnostic does not estimate dependence between trials."
            ),
        },
        "deflated_sharpe": {
            "z_score": round(dsr_z, 10),
            "probability_true_sharpe_exceeds_selection_benchmark": round(dsr, 10),
            "interpretation": (
                "Normal-approximation probability that the selected strategy's "
                "true Sharpe exceeds the expected-maximum null benchmark, "
                "conditional on the supplied sample and effective trial count."
            ),
        },
        "integrity": {
            "timestamps_timezone_aware_and_strictly_chronological": True,
            "trial_registry_contains_selected_and_nonselected_trials": True,
            "source_observations_modified": False,
            "model_fitting_or_parameter_selection_performed": False,
            "market_data_fetched": False,
        },
        "limitations": [
            "The result is conditional on the supplied trial registry; omitted parameterizations, variants or discarded experiments understate selection pressure.",
            "The effective independent trial count is not inferable from one selected return series. It must be justified from the dependence among all trials; using the raw trial count assumes independence and can be conservative when trials are highly correlated.",
            "The normal approximation and expected-maximum formula are diagnostics, not an exact finite-sample distribution for dependent or non-stationary strategy trials.",
            "Returns must be synchronized period returns for the selected strategy, net of intended fees, taxes, slippage, sizing and fill assumptions. The risk-free rate must use the same period convention.",
            "Sharpe is unannualized; observations should represent equally spaced periods. No compounding or annualization is applied.",
            "This statistic does not replace chronological walk-forward testing, a genuinely untouched holdout, PBO/CSCV, or fold-aware uncertainty analysis.",
            "The reported value is not a probability of future profit, a p-value, proof of skill, or a trading recommendation.",
        ],
    }
