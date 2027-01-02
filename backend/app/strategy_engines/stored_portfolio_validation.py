"""Build a fail-closed portfolio risk assessment from stored daily NSE equity candles.

Only independently persisted daily candles are accepted. The adapter never
resamples, forward-fills, intersects away missing dates, or fetches broker data.
"""
from __future__ import annotations

from math import isfinite
from typing import Any

from .portfolio_risk import assess_portfolio_risk


def assess_stored_equity_portfolio(
    allocations: list[dict[str, Any]],
    candles_by_symbol: dict[str, list[dict[str, Any]]],
    *,
    capital: float,
    max_annual_volatility_pct: float = 25.0,
    max_drawdown_pct: float = 10.0,
    max_stress_loss_pct: float = 5.0,
    max_liquidation_days: float = 3.0,
    max_margin_utilization_pct: float = 70.0,
    max_participation_rate: float = 0.05,
) -> dict[str, Any]:
    """Assess long/short equity allocations using exact-grid stored daily OHLCV."""
    if not isinstance(allocations, list) or not allocations or len(allocations) > 100:
        raise ValueError("allocations must contain between 1 and 100 positions")
    if not isinstance(candles_by_symbol, dict):
        raise ValueError("candles_by_symbol must be a symbol-to-candles object")
    declared_symbols = []
    for item in allocations:
        if not isinstance(item, dict):
            raise ValueError("each allocation must be an object")
        declared = str(item.get("symbol", "")).strip().upper()
        if not declared:
            raise ValueError("allocation symbols must be unique and non-empty")
        declared_symbols.append(declared)
    if len(set(declared_symbols)) != len(declared_symbols):
        raise ValueError("allocation symbols must be unique and non-empty")
    if set(candles_by_symbol) != set(declared_symbols):
        raise ValueError("candles_by_symbol must exactly match allocation symbols")
    if isinstance(capital, bool):
        raise ValueError("capital must be positive and finite")
    try:
        capital_value = float(capital)
    except (TypeError, ValueError) as exc:
        raise ValueError("capital must be positive and finite") from exc
    if not isfinite(capital_value) or capital_value <= 0:
        raise ValueError("capital must be positive and finite")

    holdings: list[dict[str, Any]] = []
    normalized: dict[str, list[dict[str, float]]] = {}
    seen: set[str] = set()
    for item in allocations:
        if not isinstance(item, dict):
            raise ValueError("each allocation must be an object")
        symbol = str(item.get("symbol", "")).strip().upper()
        side = str(item.get("side", "")).strip().upper()
        if not symbol or symbol in seen:
            raise ValueError("allocation symbols must be unique and non-empty")
        if side not in {"LONG", "SHORT"}:
            raise ValueError(f"{symbol}.side must be LONG or SHORT")
        notional = item.get("target_notional")
        if isinstance(notional, bool):
            raise ValueError(f"{symbol}.target_notional must be positive and finite")
        try:
            notional = float(notional)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{symbol}.target_notional must be positive and finite") from exc
        if not isfinite(notional) or notional <= 0:
            raise ValueError(f"{symbol}.target_notional must be positive and finite")
        if item.get("instrument_type", "EQUITY") != "EQUITY":
            raise ValueError("stored daily validation currently supports EQUITY allocations only")
        seen.add(symbol)
        raw = candles_by_symbol.get(symbol)
        if not isinstance(raw, list) or len(raw) < 21:
            raise ValueError(f"{symbol} requires at least 21 stored daily candles")
        rows: list[dict[str, float]] = []
        timestamps: set[int] = set()
        for index, candle in enumerate(raw):
            if not isinstance(candle, dict):
                raise ValueError(f"{symbol} candle {index} must be an object")
            try:
                timestamp = int(candle["time"])
                close = float(candle["close"])
                volume = float(candle["volume"])
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"{symbol} candle {index} has invalid time, close or volume") from exc
            if timestamp in timestamps:
                raise ValueError(f"{symbol} contains duplicate daily candle timestamps")
            if not isfinite(close) or close <= 0 or not isfinite(volume) or volume < 0:
                raise ValueError(f"{symbol} candle {index} has invalid close or volume")
            timestamps.add(timestamp)
            rows.append({"time": timestamp, "close": close, "volume": volume})
        if rows != sorted(rows, key=lambda row: row["time"]):
            raise ValueError(f"{symbol} daily candles must be in chronological order")
        normalized[symbol] = rows
        adv = sum(row["close"] * row["volume"] for row in rows) / len(rows)
        if not isfinite(adv) or adv <= 0:
            raise ValueError(f"{symbol} has no positive average daily traded value")
        holdings.append({
            "symbol": symbol, "side": side, "instrument_type": "EQUITY",
            "notional": notional, "average_daily_turnover": adv,
        })

    if set(candles_by_symbol) != seen:
        raise ValueError("candles_by_symbol must exactly match allocation symbols")
    grids = {symbol: [int(row["time"]) for row in rows] for symbol, rows in normalized.items()}
    reference = grids[sorted(grids)[0]]
    if any(grid != reference for grid in grids.values()):
        raise ValueError("stored daily candle timestamps must exactly match across all holdings; missing sessions are not filled")

    returns_by_symbol: dict[str, list[float]] = {}
    returns_by_timestamp: list[dict[str, float]] = []
    for symbol, rows in normalized.items():
        values = [
            (rows[index]["close"] / rows[index - 1]["close"]) - 1.0
            for index in range(1, len(rows))
        ]
        if any(not isfinite(value) or value <= -1 for value in values):
            raise ValueError(f"{symbol} contains invalid daily returns")
        returns_by_symbol[symbol] = values

    weights = {
        item["symbol"]: (1.0 if item["side"] == "LONG" else -1.0)
        * item["notional"] / capital_value
        for item in holdings
    }
    for index in range(len(reference) - 1):
        portfolio_return = sum(
            weights[symbol] * returns_by_symbol[symbol][index]
            for symbol in sorted(seen)
        )
        returns_by_timestamp.append({"time": reference[index + 1], "return": portfolio_return})

    equity_curve = [float(capital)]
    for row in returns_by_timestamp:
        equity_curve.append(equity_curve[-1] * (1.0 + row["return"]))

    synchronized_worst = min(returns_by_timestamp, key=lambda row: row["return"])
    synchronized_shocks = {
        symbol: returns_by_symbol[symbol][reference.index(synchronized_worst["time"]) - 1] * 100.0
        for symbol in sorted(seen)
    }
    adverse_extremes = {
        item["symbol"]: (
            min(0.0, min(returns_by_symbol[item["symbol"]])) if item["side"] == "LONG"
            else max(0.0, max(returns_by_symbol[item["symbol"]]))
        ) * 100.0
        for item in holdings
    }
    scenarios = {
        "synchronized_worst_observed_portfolio_day": synchronized_shocks,
        "per_instrument_adverse_historical_extremes": adverse_extremes,
    }
    risk = assess_portfolio_risk(
        holdings,
        capital=capital_value,
        returns_by_symbol=returns_by_symbol,
        equity_curve=equity_curve,
        stress_scenarios=scenarios,
        max_annual_volatility_pct=max_annual_volatility_pct,
        max_drawdown_pct=max_drawdown_pct,
        max_stress_loss_pct=max_stress_loss_pct,
        max_liquidation_days=max_liquidation_days,
        max_margin_utilization_pct=max_margin_utilization_pct,
        max_participation_rate=max_participation_rate,
        periods_per_year=252,
    )
    risk["data_provenance"] = {
        "source": "local_candles_database",
        "timeframe": "day",
        "symbols": sorted(seen),
        "common_daily_observations": len(reference),
        "return_observations": len(reference) - 1,
        "first_timestamp": reference[0],
        "last_timestamp": reference[-1],
        "timestamp_alignment": "exact_match_required",
        "average_daily_turnover_method": "mean_daily_close_times_volume",
        "stress_method": "historical_synchronized_worst_day_and_per_instrument_adverse_extremes",
        "no_resampling_or_forward_fill": True,
        "stress_scenario_shocks_pct": scenarios,
    }
    risk["limitations"].extend([
        "Only stored daily equity candles are supported; derivatives and intraday portfolios are excluded.",
        "Average daily traded value is a turnover proxy, not order-book depth or market impact.",
        "Historical adverse extremes are deterministic scenarios, not forecasts or guaranteed worst cases.",
        "Stored candle provenance is not independently authenticated by this adapter.",
    ])
    return risk
