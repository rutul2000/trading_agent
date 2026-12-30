"""Options engine: OI/PCR/IV context; never invents an option contract."""
from __future__ import annotations

from typing import Any, Mapping
from .core import BaseEngine, EngineSignal, EngineType, finite_number


class OptionsEngine(BaseEngine):
    engine_type = EngineType.OPTIONS

    def analyze(self, data: Mapping[str, Any]) -> EngineSignal:
        checks: list[tuple[str, float, float]] = []
        pcr = finite_number(data.get("pcr_oi"))
        if pcr is not None and pcr > 0:
            value = 18 if 1.05 <= pcr <= 1.5 else -18 if pcr < 0.75 else 8 if pcr > 1.5 else -8 if pcr < 0.9 else 0
            checks.append(("Put-call OI ratio", value, 20))
        pcr_volume = finite_number(data.get("pcr_volume"))
        if pcr_volume is not None and pcr_volume > 0:
            value = 12 if pcr_volume > 1.1 else -12 if pcr_volume < 0.9 else 0
            checks.append(("Put-call volume ratio", value, 12))
        call_oi = finite_number(data.get("call_oi_change_pct"))
        put_oi = finite_number(data.get("put_oi_change_pct"))
        if call_oi is not None and put_oi is not None:
            checks.append(("Relative OI build-up", max(-18, min(18, (put_oi - call_oi) * 0.6)), 18))
        iv_rank = finite_number(data.get("iv_rank"))
        if iv_rank is not None:
            # IV rank is a volatility/strategy suitability input, not a directional signal.
            penalty = -12 if iv_rank >= 85 else -6 if iv_rank >= 70 else 4 if iv_rank <= 25 else 0
            checks.append(("IV regime", penalty, 12))
        spot = finite_number(data.get("spot"))
        max_pain = finite_number(data.get("max_pain"))
        if spot is not None and max_pain is not None and spot > 0:
            distance = (spot - max_pain) / spot * 100
            checks.append(("Spot vs max pain (weak context)", -8 if distance > 1 else 8 if distance < -1 else 0, 8))
        spread_pct = finite_number(data.get("median_spread_pct"))
        if spread_pct is not None:
            if spread_pct > 2:
                checks.append(("Option liquidity", -10, 10))
            else:
                checks.append(("Option liquidity", 5, 10))
        used = sum(w for _, _, w in checks)
        score = sum(v * w / 100 for _, v, w in checks) * (100 / used) if used else 0
        risks = []
        if iv_rank is None:
            risks.append("IV rank unavailable; volatility pricing cannot be assessed.")
        if not data.get("chain_fresh", False):
            risks.append("Option-chain freshness is unverified; no contract-level recommendation is permitted.")
        if not data.get("contract_candidates"):
            risks.append("No verified expiry/strike/CE-PE candidates supplied; directional context only.")
        evidence = [f"{name}: {value:+.0f}" for name, value, _ in checks]
        return self._signal(self.engine_type, score, evidence, risks, used, 80,
                            {"pcr_oi": pcr, "iv_rank": iv_rank, "contract_candidates": data.get("contract_candidates", [])})
