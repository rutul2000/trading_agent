"""Equity engine: multi-timeframe trend, momentum, volume and volatility."""
from __future__ import annotations

from typing import Any, Mapping
from .core import BaseEngine, EngineSignal, EngineType, finite_number


class EquityEngine(BaseEngine):
    engine_type = EngineType.EQUITY

    def analyze(self, data: Mapping[str, Any]) -> EngineSignal:
        price = finite_number(data.get("price"))
        atr = finite_number(data.get("atr"))
        if price is None or price <= 0 or atr is None or atr <= 0:
            return self._signal(self.engine_type, 0, [],
                                ["Fresh price and positive ATR are required."], 0, 1)

        # Feature weights are normalized over present inputs, so missing optional
        # feeds reduce data quality rather than being silently treated as neutral.
        checks: list[tuple[str, float, float]] = []
        ema_fast, ema_slow = finite_number(data.get("ema_fast")), finite_number(data.get("ema_slow"))
        if ema_fast is not None and ema_slow is not None:
            checks.append(("EMA trend", 22 if ema_fast > ema_slow else -22 if ema_fast < ema_slow else 0, 22))
        rsi = finite_number(data.get("rsi"))
        if rsi is not None:
            value = 18 if 52 <= rsi <= 68 else -18 if 32 <= rsi <= 48 else -8 if rsi > 75 else 8 if rsi < 25 else 0
            checks.append(("RSI momentum", value, 18))
        macd_hist = finite_number(data.get("macd_histogram"))
        if macd_hist is not None:
            checks.append(("MACD momentum", 16 if macd_hist > 0 else -16 if macd_hist < 0 else 0, 16))
        relative_volume = finite_number(data.get("relative_volume"))
        if relative_volume is not None:
            direction = 1 if price >= (finite_number(data.get("previous_close")) or price) else -1
            value = 14 * direction if relative_volume >= 1.5 else 7 * direction if relative_volume >= 1.15 else 0
            checks.append(("Relative volume", value, 14))
        vwap = finite_number(data.get("vwap"))
        if vwap is not None:
            checks.append(("VWAP position", 12 if price > vwap else -12 if price < vwap else 0, 12))
        adx = finite_number(data.get("adx"))
        if adx is not None:
            if adx < 15:
                checks.append(("Trend strength", 0, 8))
            else:
                checks.append(("Trend strength", 8 if ema_fast is not None and ema_slow is not None and ema_fast > ema_slow
                               else -8 if ema_fast is not None and ema_slow is not None and ema_fast < ema_slow else 0, 8))
        timeframe_scores = data.get("timeframe_scores")
        if isinstance(timeframe_scores, Mapping):
            valid = [finite_number(v) for v in timeframe_scores.values()]
            valid = [v for v in valid if v is not None]
            if valid:
                avg = sum(max(-100, min(100, v)) for v in valid) / len(valid)
                checks.append(("Multi-timeframe alignment", avg * 0.10, 10))

        used = sum(weight for _, _, weight in checks)
        total = 100.0
        score = sum(value * weight / 100 for _, value, weight in checks) * (100 / used) if used else 0
        evidence = [f"{name}: {value:+.0f}" for name, value, _ in checks]
        risks = []
        if atr / price > 0.05:
            risks.append("ATR exceeds 5% of price; volatility is elevated.")
        if len(checks) < 4:
            risks.append("Limited feature coverage; treat the signal as provisional.")
        return self._signal(self.engine_type, score, evidence, risks, used, total,
                            {"price": price, "atr": atr, "feature_count": len(checks)})
