"""Market engine: index trend, breadth, sector leadership and volatility regime."""
from __future__ import annotations

from typing import Any, Mapping
from .core import BaseEngine, EngineSignal, EngineType, finite_number


class MarketEngine(BaseEngine):
    engine_type = EngineType.MARKET

    def analyze(self, data: Mapping[str, Any]) -> EngineSignal:
        checks: list[tuple[str, float, float]] = []
        index_trend = finite_number(data.get("index_trend_score"))
        if index_trend is not None:
            checks.append(("Index trend", max(-20, min(20, index_trend * 0.2)), 20))
        ad_ratio = finite_number(data.get("advance_decline_ratio"))
        if ad_ratio is not None and ad_ratio >= 0:
            checks.append(("Advance/decline breadth", 18 if ad_ratio >= 1.5 else 8 if ad_ratio > 1.05 else -18 if ad_ratio < 0.7 else -8 if ad_ratio < 0.95 else 0, 18))
        above_20dma = finite_number(data.get("pct_above_20dma"))
        if above_20dma is not None:
            checks.append(("Stocks above 20-DMA", max(-15, min(15, (above_20dma - 50) * 0.5)), 15))
        sector_strength = finite_number(data.get("sector_relative_strength"))
        if sector_strength is not None:
            checks.append(("Sector relative strength", max(-12, min(12, sector_strength)), 12))
        vix = finite_number(data.get("india_vix"))
        if vix is not None:
            checks.append(("India VIX regime", -15 if vix >= 25 else -7 if vix >= 20 else 5 if vix < 12 else 0, 15))
        fii = finite_number(data.get("fii_net_flow"))
        dii = finite_number(data.get("dii_net_flow"))
        if fii is not None or dii is not None:
            net = (fii or 0) + (dii or 0)
            checks.append(("Institutional flow", 10 if net > 0 else -10 if net < 0 else 0, 10))
        used = sum(w for _, _, w in checks)
        score = sum(v * w / 100 for _, v, w in checks) * (100 / used) if used else 0
        risks = []
        if len(checks) < 3:
            risks.append("Market breadth coverage is incomplete; avoid using this as a broad-market filter.")
        if vix is None:
            risks.append("India VIX unavailable; volatility regime is unknown.")
        elif vix >= 25:
            risks.append(f"India VIX is elevated at {vix:.1f}; volatility and gap risk are high.")
        elif vix >= 20:
            risks.append(f"India VIX is elevated at {vix:.1f}; use conservative risk limits.")
        return self._signal(self.engine_type, score, [f"{n}: {v:+.0f}" for n, v, _ in checks],
                            risks, used, 90, {"india_vix": vix, "features_available": len(checks)})
