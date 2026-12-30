"""Futures engine: basis, price/OI buildup, liquidity and expiry/rollover."""
from __future__ import annotations

from typing import Any, Mapping
from .core import BaseEngine, EngineSignal, EngineType, finite_number


class FuturesEngine(BaseEngine):
    engine_type = EngineType.FUTURES

    def analyze(self, data: Mapping[str, Any]) -> EngineSignal:
        checks: list[tuple[str, float, float]] = []
        price_change = finite_number(data.get("price_change_pct"))
        oi_change = finite_number(data.get("oi_change_pct"))
        if price_change is not None and oi_change is not None:
            if price_change > 0 and oi_change > 0:
                value, label = 28, "Long buildup"
            elif price_change < 0 and oi_change > 0:
                value, label = -28, "Short buildup"
            elif price_change > 0 and oi_change < 0:
                value, label = 14, "Short covering"
            elif price_change < 0 and oi_change < 0:
                value, label = -14, "Long unwinding"
            else:
                value, label = 0, "No clear price/OI buildup"
            checks.append((label, value, 28))
        basis = finite_number(data.get("basis_pct"))
        if basis is not None:
            checks.append(("Futures basis", 12 if 0 < basis <= 1.5 else -8 if basis > 3 else -8 if basis < -1 else 0, 12))
        volume_ratio = finite_number(data.get("relative_volume"))
        if volume_ratio is not None:
            checks.append(("Futures relative volume", 12 if volume_ratio >= 1.5 else -8 if volume_ratio < 0.7 else 0, 12))
        days_to_expiry = finite_number(data.get("days_to_expiry"))
        if days_to_expiry is not None:
            checks.append(("Expiry proximity", -15 if days_to_expiry <= 2 else -8 if days_to_expiry <= 5 else 0, 15))
        rollover = finite_number(data.get("rollover_pct"))
        if rollover is not None:
            checks.append(("Rollover participation", 10 if rollover >= 60 else -8 if rollover < 25 else 0, 10))
        used = sum(w for _, _, w in checks)
        score = sum(v * w / 100 for _, v, w in checks) * (100 / used) if used else 0
        risks = []
        if days_to_expiry is not None and days_to_expiry <= 5:
            risks.append("Contract is close to expiry; rollover and liquidity risk are elevated.")
        if basis is None:
            risks.append("Spot/futures basis unavailable.")
        if not data.get("instrument_verified", False):
            risks.append("Contract identity/expiry is not verified; do not construct a tradable recommendation.")
        return self._signal(self.engine_type, score, [f"{n}: {v:+.0f}" for n, v, _ in checks],
                            risks, used, 77, {"basis_pct": basis, "days_to_expiry": days_to_expiry})
