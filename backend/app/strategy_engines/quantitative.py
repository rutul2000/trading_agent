"""Deterministic quantitative strategy research models.

Signals are generated from completed OHLCV bars only. The module is deliberately
provider-agnostic and does not execute orders or fetch market data.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class StrategyResult:
    name: str
    action: str
    score: float
    evidence: tuple[str, ...]
    risks: tuple[str, ...]


def _finite(value: Any) -> float | None:
    try:
        x = float(value)
        return x if np.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def _rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    loss = -delta.clip(upper=0).ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    rs = gain / loss.replace(0, np.nan)
    out = 100 - 100 / (1 + rs)
    out = out.mask((loss == 0) & (gain > 0), 100)
    return out.mask((gain == 0) & (loss > 0), 0)


def _relative_volume_diagnostic(frame: pd.DataFrame, rolling: pd.Series) -> dict[str, Any]:
    """Compare a bar with prior NSE sessions at the same local time, without lookahead.

    At least five prior-session observations are required. Otherwise the latest
    rolling 20-bar ratio is returned as an explicitly labelled fallback.
    """
    fallback = _finite(rolling.iloc[-1]) if len(rolling) else None
    result = {
        "value": fallback,
        "method": "rolling_20_bar_fallback",
        "session_aware": False,
        "session_sample_count": 0,
    }
    if "time" not in frame.columns:
        return result
    try:
        timestamps = pd.to_datetime(frame["time"], errors="coerce", utc=True, unit="s")
        invalid = timestamps.isna()
        if invalid.any():
            timestamps.loc[invalid] = pd.to_datetime(
                frame.loc[invalid, "time"], errors="coerce", utc=True
            )
        local = timestamps.dt.tz_convert("Asia/Kolkata")
        latest = local.iloc[-1]
        if pd.isna(latest):
            return result
        same_slot = (
            (local.dt.hour == latest.hour)
            & (local.dt.minute == latest.minute)
            & (local.dt.date < latest.date())
        )
        historical = pd.to_numeric(frame.loc[same_slot, "volume"], errors="coerce").dropna()
        historical = historical[historical >= 0]
        sample_count = int(len(historical))
        result["session_sample_count"] = sample_count
        if sample_count >= 5:
            baseline = float(historical.median())
            current = _finite(frame["volume"].iloc[-1])
            if baseline > 0 and current is not None:
                result.update({
                    "value": current / baseline,
                    "method": "prior_sessions_same_time_median",
                    "session_aware": True,
                })
        return result
    except (TypeError, ValueError, AttributeError):
        return result


def _indicators(frame: pd.DataFrame) -> dict[str, Any]:
    c, h, l, v = frame.close, frame.high, frame.low, frame.volume
    ema = {p: c.ewm(span=p, adjust=False, min_periods=p).mean() for p in (20, 50, 100, 200)}
    delta = c.diff()
    macd = c.ewm(span=12, adjust=False, min_periods=12).mean() - c.ewm(span=26, adjust=False, min_periods=26).mean()
    macd_signal = macd.ewm(span=9, adjust=False, min_periods=9).mean()
    tr = pd.concat([h-l, (h-c.shift()).abs(), (l-c.shift()).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    up, down = h.diff(), -l.diff()
    plus_dm = up.where((up > down) & (up > 0), 0.0)
    minus_dm = down.where((down > up) & (down > 0), 0.0)
    atr_safe = atr.replace(0, np.nan)
    plus_di = 100 * plus_dm.ewm(alpha=1/14, adjust=False, min_periods=14).mean() / atr_safe
    minus_di = 100 * minus_dm.ewm(alpha=1/14, adjust=False, min_periods=14).mean() / atr_safe
    dx = 100 * (plus_di-minus_di).abs() / (plus_di+minus_di).replace(0, np.nan)
    adx = dx.ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    mid = c.rolling(20, min_periods=20).mean()
    std = c.rolling(20, min_periods=20).std(ddof=0)
    upper, lower = mid + 2*std, mid - 2*std
    avg_vol = v.rolling(20, min_periods=10).mean()
    typical = (h+l+c)/3
    vwap = (typical*v).cumsum()/v.cumsum().replace(0, np.nan)
    return {
        "ema": ema, "rsi": _rsi(c), "macd_hist": macd-macd_signal,
        "atr": atr, "plus_di": plus_di, "minus_di": minus_di, "adx": adx,
        "bb_mid": mid, "bb_upper": upper, "bb_lower": lower,
        "bb_width": (upper-lower)/mid.replace(0, np.nan),
        "bb_pct_b": (c-lower)/(upper-lower).replace(0, np.nan),
        "relative_volume": v/avg_vol.replace(0, np.nan),
        "vwap": vwap, "donchian_high": h.shift(1).rolling(20, min_periods=20).max(),
        "donchian_low": l.shift(1).rolling(20, min_periods=20).min(),
        "roc": c.pct_change(10)*100, "zscore": (c-mid)/std.replace(0, np.nan),
        "realized_vol": c.pct_change().rolling(20, min_periods=10).std(),
        "obv": (np.sign(c.diff()).fillna(0)*v).cumsum(),
        "mfi_proxy": typical*v,
        "cmf_flow": (((c-l)-(h-c))/(h-l).replace(0, np.nan))*v,
        "cci": ((typical-typical.rolling(20, min_periods=20).mean()) / (0.015*(typical-typical.rolling(20, min_periods=20).mean()).abs().rolling(20, min_periods=20).mean())),
        "stoch_rsi": ((_rsi(c)-_rsi(c).rolling(14, min_periods=14).min()) / (_rsi(c).rolling(14, min_periods=14).max()-_rsi(c).rolling(14, min_periods=14).min()).replace(0, np.nan)),
        "autocorrelation_1": c.pct_change().rolling(60, min_periods=30).corr(c.pct_change().shift(1)),
        "volatility_clustering": c.pct_change().abs().rolling(60, min_periods=30).corr(c.pct_change().abs().shift(1)),
        "change_point_z": ((c.rolling(20, min_periods=20).mean()-c.shift(20).rolling(60, min_periods=40).mean()) / c.pct_change().rolling(60, min_periods=40).std().replace(0, np.nan)),
    }


def classify_regime(frame: pd.DataFrame, ind: Mapping[str, Any]) -> dict[str, Any]:
    """Transparent rule-based regime baseline; HMM is intentionally not implied."""
    c = float(frame.close.iloc[-1])
    atr = _finite(ind["atr"].iloc[-1])
    adx = _finite(ind["adx"].iloc[-1])
    e20, e50 = _finite(ind["ema"][20].iloc[-1]), _finite(ind["ema"][50].iloc[-1])
    width = _finite(ind["bb_width"].iloc[-1])
    if None in (atr, adx, e20, e50, width):
        regime = "unknown"
    elif atr/c >= 0.035 or (width is not None and width >= 0.12):
        regime = "high_volatility"
    elif adx >= 22 and e20 > e50:
        regime = "bull_trend"
    elif adx >= 22 and e20 < e50:
        regime = "bear_trend"
    else:
        regime = "range"
    return {"regime": regime, "adx": adx, "atr_pct": (atr/c*100 if atr is not None and c else None),
            "bollinger_width": width, "method": "transparent_rules_v1"}


def _result(name: str, score: float, evidence: list[str], risks: list[str] | None = None) -> StrategyResult:
    score = float(np.clip(score, -100, 100))
    action = "BUY" if score >= 25 else "SELL" if score <= -25 else "HOLD"
    return StrategyResult(name, action, round(score, 2), tuple(evidence), tuple(risks or []))


def evaluate_strategies(frame: pd.DataFrame, timeframe: str = "5minute") -> dict[str, Any]:
    required = ["open", "high", "low", "close", "volume"]
    missing = [x for x in required if x not in frame]
    if missing:
        raise ValueError("Missing OHLCV columns: " + ", ".join(missing))
    data = frame.copy()
    for col in required:
        data[col] = pd.to_numeric(data[col], errors="coerce")
    data = data.replace([np.inf, -np.inf], np.nan).dropna(subset=required)
    data = data[(data.close > 0) & (data.low > 0) & (data.high >= data.low) &
                (data.high >= data[["open", "close"]].max(axis=1)) &
                (data.low <= data[["open", "close"]].min(axis=1))]
    if len(data) < 60:
        raise ValueError(f"At least 60 valid candles are required; received {len(data)}")
    data = data.sort_values("time") if "time" in data else data
    ind = _indicators(data)
    last = len(data)-1
    get = lambda key: _finite(ind[key].iloc[last])
    price = float(data.close.iloc[-1])
    ema = {p: _finite(ind["ema"][p].iloc[-1]) for p in (20,50,100,200)}
    adx, pdi, mdi, rsi = get("adx"), get("plus_di"), get("minus_di"), get("rsi")
    macd, roc, atr = get("macd_hist"), get("roc"), get("atr")
    rv_info = _relative_volume_diagnostic(data, ind["relative_volume"])
    rv, vwap = rv_info["value"], get("vwap")
    results: list[StrategyResult] = []

    # Trend/momentum model: EMA stack, DMI/ADX, MACD and ROC.
    trend = 0.0
    valid = 0
    for fast, slow, weight in ((20,50,25),(50,100,20),(100,200,15)):
        if ema[fast] is not None and ema[slow] is not None:
            trend += weight if ema[fast] > ema[slow] else -weight
            valid += weight
    if adx is not None and pdi is not None and mdi is not None:
        trend += (20 if pdi > mdi else -20) * min(adx/30,1)
        valid += 20
    if macd is not None:
        trend += 10 if macd > 0 else -10
        valid += 10
    if roc is not None:
        trend += float(np.clip(roc*2,-10,10))
        valid += 10
    results.append(_result("trend_momentum", trend*100/max(valid,1),
        [f"EMA20/50/100/200={ema}", f"ADX={adx}, +DI={pdi}, -DI={mdi}", f"MACD histogram={macd}, ROC10={roc}"],
        [] if valid >= 60 else ["Trend feature coverage is incomplete."]))

    # Mean reversion model: only given range/low-trend regime, never blindly fade trends.
    pct_b, z, rsi = get("bb_pct_b"), get("zscore"), get("rsi")
    regime = classify_regime(data, ind)
    mr = 0.0
    if regime["regime"] == "range":
        if z is not None: mr += float(np.clip(-z*22,-45,45))
        if pct_b is not None: mr += float(np.clip((0.5-pct_b)*70,-35,35))
        if rsi is not None: mr += 20 if rsi < 30 else -20 if rsi > 70 else 0
    else:
        mr = 0.0
    results.append(_result("mean_reversion", mr,
        [f"Regime gate={regime['regime']}", f"Bollinger %B={pct_b}, z-score={z}, RSI={rsi}"],
        [] if regime["regime"] == "range" else ["Mean-reversion entries suppressed outside range regime."]))

    # Breakout model: previous 20-bar Donchian boundary and volume expansion.
    dh, dl = get("donchian_high"), get("donchian_low")
    breakout = 0.0
    if dh is not None and price > dh: breakout = 65 if rv is not None and rv >= 1.5 else 35
    elif dl is not None and price < dl: breakout = -65 if rv is not None and rv >= 1.5 else -35
    results.append(_result("breakout_structure", breakout,
        [f"Donchian20 prior high={dh}, low={dl}",
         f"Relative volume={rv} (method={rv_info['method']}, prior-session samples={rv_info['session_sample_count']})"],
        ["Opening-range, volume-profile and failed-breakout confirmation require session/profile inputs."]))

    # Volatility model: expansion/compression context, directional only on boundary break.
    width_series = ind["bb_width"].dropna()
    width_pct = float((width_series <= width_series.iloc[-1]).mean()*100) if len(width_series) else None
    volatility = 0.0
    if atr is not None and dh is not None and dl is not None:
        if price > dh and width_pct is not None and width_pct <= 30: volatility = 35
        elif price < dl and width_pct is not None and width_pct <= 30: volatility = -35
    results.append(_result("volatility_expansion", volatility,
        [f"ATR={atr}, Bollinger width percentile={width_pct}"],
        ["India VIX is not supplied by OHLCV; external verified VIX feed required."]))

    # Volume flow context (OBV slope and Chaikin money-flow proxy).
    obv = ind["obv"].tail(10)
    cmf_den = data.volume.tail(20).sum()
    cmf = float(ind["cmf_flow"].tail(20).sum()/cmf_den) if cmf_den else None
    obv_direction = "up" if len(obv) > 1 and obv.iloc[-1] > obv.iloc[0] else "down"
    obv_score = (50.0 if obv_direction == "up" else -50.0) if len(obv) >= 2 else 0.0
    cmf_score = float(np.clip(cmf * 100, -50, 50)) if cmf is not None else 0.0
    flow = obv_score + cmf_score
    flow_risks = []
    if cmf is not None and obv_score != 0 and cmf_score != 0 and np.sign(obv_score) != np.sign(cmf_score):
        flow_risks.append("OBV direction and CMF disagree; volume-flow score is a net of conflicting signals.")
    results.append(_result("volume_flow", flow,
        [f"OBV 10-bar direction={obv_direction}, contribution={obv_score}",
         f"CMF={cmf}, contribution={round(cmf_score, 4)}",
         f"Combined volume-flow score={round(flow, 4)}"], flow_risks))

    # Multi-timeframe confirmations are only added when actual independent series are supplied.
    scores = [r.score for r in results]
    active = [r for r in results if r.score != 0]
    # Regime-aware weights: trend/breakout in trends; mean reversion in range.
    weights = {"trend_momentum": 0.30, "mean_reversion": 0.10, "breakout_structure": 0.25,
               "volatility_expansion": 0.15, "volume_flow": 0.20}
    if regime["regime"] in ("bull_trend","bear_trend"):
        weights = {"trend_momentum":0.40,"mean_reversion":0.0,"breakout_structure":0.25,
                   "volatility_expansion":0.15,"volume_flow":0.20}
    elif regime["regime"] == "range":
        weights = {"trend_momentum":0.15,"mean_reversion":0.35,"breakout_structure":0.15,
                   "volatility_expansion":0.10,"volume_flow":0.25}
    ensemble = sum(r.score*weights[r.name] for r in results)
    buy_count = sum(r.action == "BUY" for r in results)
    sell_count = sum(r.action == "SELL" for r in results)
    hold_count = sum(r.action == "HOLD" for r in results)
    directional_count = buy_count + sell_count
    # Net directional consensus across all engines: opposing BUY/SELL signals cancel.
    agreement = abs(buy_count - sell_count) / max(directional_count, 1)
    # Measure indicator availability rather than whether evidence strings exist.
    feature_values = {
        "ema20": ema[20], "ema50": ema[50], "ema100": ema[100], "ema200": ema[200],
        "rsi14": get("rsi"), "macd_histogram": macd, "atr14": atr,
        "adx14": adx, "plus_di": pdi, "minus_di": mdi,
        "bollinger_width": get("bb_width"), "bollinger_pct_b": pct_b,
        "relative_volume": rv,
        "relative_volume_method": rv_info["method"],
        "relative_volume_session_aware": rv_info["session_aware"],
        "relative_volume_session_sample_count": rv_info["session_sample_count"],
        "vwap": vwap, "donchian_high": dh,
        "donchian_low": dl, "roc10": roc, "zscore20": z,
        "realized_volatility": get("realized_vol"),
    }
    available_features = sum(value is not None for value in feature_values.values())
    missing_features = [name for name, value in feature_values.items() if value is None]
    coverage = available_features / len(feature_values)
    action = "BUY" if ensemble >= 25 else "SELL" if ensemble <= -25 else "HOLD"
    returns_for_hurst = data.close.pct_change().dropna().tail(120).to_numpy(dtype=float)
    hurst = None
    if len(returns_for_hurst) >= 60:
        centered = returns_for_hurst - np.mean(returns_for_hurst)
        cumulative = np.cumsum(centered)
        scale = float(np.std(returns_for_hurst))
        rs = (float(np.max(cumulative)-np.min(cumulative))/scale) if scale > 0 else 0
        hurst = float(np.log(rs)/np.log(len(returns_for_hurst))) if rs > 0 else None
    return {
        "timeframe": timeframe, "price": price,
        "strategies": [{"name":r.name,"action":r.action,"score":r.score,
                        "evidence":list(r.evidence),"risks":list(r.risks)} for r in results],
        "regime": regime, "ensemble": {"action":action,"score":round(ensemble,2),
          "agreement":round(agreement,3),"feature_coverage":round(coverage,3),
          "buy_strategy_count":buy_count,"sell_strategy_count":sell_count,
          "hold_strategy_count":hold_count,"directional_strategy_count":directional_count,
          "weights":weights,
          "confidence_note":"Directional agreement and indicator availability are diagnostics, not probability."},
        "features": feature_values,
        "data_quality": {"valid_candles":len(data),"minimum_required":60,
                         "full_ema200_history_required":200,
                         "full_ema200_history_available":len(data) >= 200,
                         "available_feature_count":available_features,
                         "total_feature_count":len(feature_values),
                         "missing_features":missing_features,
                         "timeframe_specific_rules":True},
        "paper_trading":True,"live_execution_enabled":False,
    }


def backtest_close_to_close(frame: pd.DataFrame, fee_bps: float = 10.0,
                            slippage_bps: float = 5.0) -> dict[str, Any]:
    """Chronological close-to-close baseline with separate bar and trade metrics.

    A signal formed at close t is applied to the next close-to-close return.
    Position-change costs are charged on the bar where the new position applies.
    This is not an intrabar or broker-fill simulator.
    """
    if not np.isfinite(fee_bps) or not np.isfinite(slippage_bps) or fee_bps < 0 or slippage_bps < 0:
        raise ValueError("Costs cannot be negative and must be finite")
    required = ["open", "high", "low", "close", "volume"]
    if any(c not in frame for c in required):
        raise ValueError("OHLCV columns are required")
    data = frame.copy()
    for col in required:
        data[col] = pd.to_numeric(data[col], errors="coerce")
    data = data.replace([np.inf, -np.inf], np.nan).dropna(subset=required)
    data = data[(data.close > 0) & (data.low > 0) & (data.high >= data.low) &
                (data.high >= data[["open", "close"]].max(axis=1)) &
                (data.low <= data[["open", "close"]].min(axis=1))]
    if "time" in data:
        data = data.sort_values("time")
    warmup = 60
    if len(data) <= warmup + 1:
        return {
            "bar_count": 0, "trade_count": 0,
            "reason": "Insufficient history after the 60-bar warm-up.",
            "paper_trading": True, "live_execution_enabled": False,
        }

    positions = []
    for i in range(warmup, len(data) - 1):
        result = evaluate_strategies(
            data.iloc[:i + 1], str(data.attrs.get("timeframe", "unknown"))
        )
        action = result["ensemble"]["action"]
        positions.append(1.0 if action == "BUY" else -1.0 if action == "SELL" else 0.0)

    close_returns = data.close.pct_change().iloc[warmup + 1:].to_numpy(dtype=float)
    positions = np.asarray(positions, dtype=float)
    n = min(len(close_returns), len(positions))
    returns, positions = close_returns[:n], positions[:n]
    prior = np.r_[0.0, positions[:-1]]
    turnover = np.abs(positions - prior)
    cost_rate = (fee_bps + slippage_bps) / 10000.0
    costs = turnover * cost_rate
    gross = positions * returns
    net = gross - costs
    equity = np.cumprod(1.0 + net)
    peaks = np.maximum.accumulate(np.r_[1.0, equity])[1:] if n else np.array([])
    drawdown = (peaks - equity) / peaks if n else np.array([])
    wins, losses = net[net > 0], net[net < 0]
    mean = float(np.mean(net)) if n else 0.0
    std = float(np.std(net, ddof=1)) if n > 1 else 0.0
    downside = net[net < 0]
    downside_std = float(np.std(downside, ddof=1)) if len(downside) > 1 else 0.0

    # Aggregate consecutive non-flat exposures into completed directional trades.
    trade_returns: list[float] = []
    current_direction = 0.0
    current_equity = 1.0
    for direction, bar_return in zip(positions, returns):
        if direction != current_direction:
            if current_direction != 0.0:
                # Charge the closing side of a transition to the trade being closed.
                current_equity *= max(0.0, 1.0 - cost_rate * abs(current_direction))
                trade_returns.append((current_equity - 1.0) * 100.0)
            current_direction = direction
            current_equity = 1.0
            if direction != 0.0:
                # At a reversal, turnover is two: one close and one new entry.
                current_equity *= max(0.0, 1.0 - cost_rate * abs(direction))
        if direction != 0.0:
            current_equity *= max(0.0, 1.0 + float(direction * bar_return))
    if current_direction != 0.0:
        current_equity *= max(0.0, 1.0 - cost_rate * abs(current_direction))
        trade_returns.append((current_equity - 1.0) * 100.0)

    trade_wins = [x for x in trade_returns if x > 0]
    trade_losses = [x for x in trade_returns if x < 0]
    gross_trade_profit = sum(trade_wins)
    gross_trade_loss = abs(sum(trade_losses))
    total_return = float((equity[-1] - 1.0) * 100.0) if n else 0.0
    max_dd = float(np.max(drawdown) * 100.0) if n else 0.0
    exposure = float(np.mean(positions != 0.0) * 100.0) if n else 0.0
    turnover_per_bar = float(np.sum(turnover) / n) if n else 0.0
    warnings = []
    if n < 250:
        warnings.append("Fewer than 250 evaluated bars: treat results as a small sample.")
    if len(trade_returns) < 30:
        warnings.append("Fewer than 30 completed directional trades: trade statistics are unstable.")
    if not np.any(positions != 0):
        warnings.append("No directional exposure was taken in the evaluated period.")

    return {
        "bar_count": int(n),
        "trade_count": len(trade_returns),
        "total_return_pct": round(total_return, 3),
        # Compatibility aliases; detailed definitions live in the nested metric groups.
        "win_rate_pct": round(len(trade_wins) / len(trade_returns) * 100, 2)
            if trade_returns else None,
        "profit_factor": round(gross_trade_profit / gross_trade_loss, 3)
            if gross_trade_loss else None,
        "expectancy_per_bar_pct": round(mean * 100, 5),
        "max_drawdown_pct": round(max_dd, 3),
        "sharpe_unannualized": round(mean / std, 3) if std else None,
        "sortino_unannualized": round(mean / downside_std, 3) if downside_std else None,
        "bar_metrics": {
            "active_bar_win_rate_pct": round(float(np.mean(net[positions != 0] > 0) * 100), 2)
                if np.any(positions != 0) else None,
            "profit_factor": round(float(wins.sum() / abs(losses.sum())), 3)
                if len(losses) and len(wins) else None,
            "expectancy_per_bar_pct": round(mean * 100, 5),
            "sharpe_unannualized": round(mean / std, 3) if std else None,
            "sortino_unannualized": round(mean / downside_std, 3) if downside_std else None,
        },
        "trade_metrics": {
            "win_rate_pct": round(len(trade_wins) / len(trade_returns) * 100, 2)
                if trade_returns else None,
            "profit_factor": round(gross_trade_profit / gross_trade_loss, 3)
                if gross_trade_loss else None,
            "expectancy_pct": round(float(np.mean(trade_returns)), 5)
                if trade_returns else None,
            "average_winning_trade_pct": round(float(np.mean(trade_wins)), 5)
                if trade_wins else None,
            "average_losing_trade_pct": round(float(np.mean(trade_losses)), 5)
                if trade_losses else None,
            "completed_trade_returns_pct": [round(x, 5) for x in trade_returns],
        },
        "risk_and_activity": {
            "max_drawdown_pct": round(max_dd, 3),
            "return_to_max_drawdown": round(total_return / max_dd, 3) if max_dd > 0 else None,
            "exposure_pct": round(exposure, 2),
            "turnover_per_bar": round(turnover_per_bar, 4),
            "position_change_events": int(np.sum(turnover > 0)),
        },
        "fees_bps": float(fee_bps),
        "slippage_bps": float(slippage_bps),
        "method": "walk_forward_close_to_close_prior_bar_signal",
        "sample_warnings": warnings,
        "limitations": [
            "No intrabar stop/target simulation",
            "No market impact, partial fills, taxes or funding",
            "No portfolio capital, exposure or instrument lot-size constraints",
            "No session-aware annualization; Sharpe and Sortino are unannualized",
            "Use chronological validation and a final untouched holdout",
        ],
        "paper_trading": True,
        "live_execution_enabled": False,
    }
