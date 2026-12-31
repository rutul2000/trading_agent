"""Market regime, breadth, volatility and sector-rotation diagnostics.

All calculations are deterministic research diagnostics over normalized input.
This module does not fetch market data and does not generate trade orders.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .contracts import BreadthObservation, DataProvenance


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class IndexSnapshot(StrictInput):
    symbol: str = Field(min_length=1, max_length=40)
    last_value: float = Field(gt=0)
    return_1d_pct: float | None = Field(default=None, ge=-100, le=100)
    return_5d_pct: float | None = Field(default=None, ge=-100, le=500)
    return_20d_pct: float | None = Field(default=None, ge=-100, le=1000)
    provenance: DataProvenance


class SectorSnapshot(StrictInput):
    symbol: str = Field(min_length=1, max_length=60)
    return_1d_pct: float | None = Field(default=None, ge=-100, le=100)
    return_5d_pct: float | None = Field(default=None, ge=-100, le=500)
    provenance: DataProvenance


class IndiaVixSnapshot(StrictInput):
    value: float = Field(gt=0, le=200)
    change_pct: float | None = Field(default=None, ge=-100, le=1000)
    provenance: DataProvenance


def _usable(provenance: DataProvenance, *, now: datetime, max_age_seconds: float) -> bool:
    return (
        provenance.verified
        and provenance.data_status in {"live", "delayed"}
        and provenance.is_fresh(max_age_seconds, now)
    )


def _direction(value: float | None) -> int:
    if value is None:
        return 0
    return 1 if value > 0 else -1 if value < 0 else 0


def analyze_market_regime(
    indices: list[IndexSnapshot],
    breadth: list[BreadthObservation],
    india_vix: IndiaVixSnapshot,
    sectors: list[SectorSnapshot] | None = None,
    *,
    max_age_seconds: float = 300.0,
    max_timestamp_skew_seconds: float = 300.0,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Return a heuristic regime score and sector rotation diagnostics."""
    if max_age_seconds <= 0 or max_timestamp_skew_seconds < 0:
        raise ValueError("invalid freshness or timestamp-skew threshold")
    if not indices or not breadth:
        raise ValueError("at least one index and one breadth observation are required")
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None or reference.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    symbols = [item.symbol.upper() for item in indices]
    if len(symbols) != len(set(symbols)):
        raise ValueError("duplicate index symbols supplied")
    if "NIFTY" not in symbols:
        raise ValueError("NIFTY index observation is required")
    if len({item.universe.upper() for item in breadth}) != len(breadth):
        raise ValueError("duplicate breadth universes supplied")
    sector_rows = sectors or []
    if len({item.symbol.upper() for item in sector_rows}) != len(sector_rows):
        raise ValueError("duplicate sector symbols supplied")

    nifty = next(item for item in indices if item.symbol.upper() == "NIFTY")
    nifty_ok = _usable(nifty.provenance, now=reference, max_age_seconds=max_age_seconds)
    vix_ok = _usable(india_vix.provenance, now=reference, max_age_seconds=max_age_seconds)
    base_time = nifty.provenance.observed_at
    skew = lambda p: abs((p.observed_at - base_time).total_seconds())
    components: dict[str, float | None] = {}
    weighted_score = 0.0
    available_weight = 0.0

    def add_component(name: str, value: float | None, weight: float) -> None:
        nonlocal weighted_score, available_weight
        components[name] = value
        if value is not None:
            weighted_score += value * weight
            available_weight += weight

    # Momentum horizons are kept separate so missing horizons do not become zero returns.
    add_component("nifty_1d_momentum", max(-1.0, min(1.0, (nifty.return_1d_pct or 0) / 1.0)) if nifty_ok and nifty.return_1d_pct is not None else None, 0.15)
    add_component("nifty_5d_momentum", max(-1.0, min(1.0, (nifty.return_5d_pct or 0) / 2.5)) if nifty_ok and nifty.return_5d_pct is not None else None, 0.20)
    add_component("nifty_20d_momentum", max(-1.0, min(1.0, (nifty.return_20d_pct or 0) / 5.0)) if nifty_ok and nifty.return_20d_pct is not None else None, 0.20)

    bank = next((item for item in indices if item.symbol.upper() == "BANKNIFTY"), None)
    bank_ok = bool(bank and _usable(bank.provenance, now=reference, max_age_seconds=max_age_seconds) and skew(bank.provenance) <= max_timestamp_skew_seconds)
    add_component("banknifty_5d_momentum", max(-1.0, min(1.0, (bank.return_5d_pct or 0) / 2.5)) if bank_ok and bank and bank.return_5d_pct is not None else None, 0.10)

    usable_breadth = [
        item for item in breadth
        if _usable(item.provenance, now=reference, max_age_seconds=max_age_seconds)
        and skew(item.provenance) <= max_timestamp_skew_seconds
        and item.total > 0
    ]
    adv_pct_values = [(item.advances / item.total) * 100 for item in usable_breadth]
    breadth_pct = sum(adv_pct_values) / len(adv_pct_values) if adv_pct_values else None
    breadth_score = max(-1.0, min(1.0, (breadth_pct - 50.0) / 25.0)) if breadth_pct is not None else None
    add_component("market_breadth", breadth_score, 0.25)

    vix_score = None
    vix_zone = "unavailable"
    if vix_ok and skew(india_vix.provenance) <= max_timestamp_skew_seconds:
        # Transparent heuristic bands, not a forecast or exchange-defined classification.
        vix_zone = "lower" if india_vix.value < 13 else "moderate" if india_vix.value < 18 else "elevated" if india_vix.value < 25 else "high"
        vix_score = 0.25 if india_vix.value < 13 else 0.10 if india_vix.value < 18 else -0.15 if india_vix.value < 25 else -0.30
        if india_vix.change_pct is not None:
            vix_score -= max(-0.10, min(0.10, india_vix.change_pct / 100.0))
        vix_score = max(-1.0, min(1.0, vix_score))
    add_component("india_vix_risk", vix_score, 0.10)

    coverage = available_weight
    normalized_score = (weighted_score / coverage * 100.0) if coverage and nifty_ok else None
    regime = "unavailable" if normalized_score is None else "bullish" if normalized_score >= 25 else "bearish" if normalized_score <= -25 else "neutral"
    breadth_rows = []
    for item in breadth:
        ok = item in usable_breadth
        breadth_rows.append({
            "universe": item.universe, "advances": item.advances, "declines": item.declines,
            "unchanged": item.unchanged, "total": item.total,
            "advance_decline_ratio": (item.advances / item.declines if item.declines else None) if ok else None,
            "advancing_pct": (item.advances / item.total * 100) if ok and item.total else None,
            "usable": ok,
        })

    rotation = []
    for sector in sector_rows:
        ok = _usable(sector.provenance, now=reference, max_age_seconds=max_age_seconds) and skew(sector.provenance) <= max_timestamp_skew_seconds and nifty_ok
        rel_1d = sector.return_1d_pct - nifty.return_1d_pct if ok and sector.return_1d_pct is not None and nifty.return_1d_pct is not None else None
        rel_5d = sector.return_5d_pct - nifty.return_5d_pct if ok and sector.return_5d_pct is not None and nifty.return_5d_pct is not None else None
        label = "unavailable" if rel_5d is None else "leading" if rel_5d >= 1.0 else "lagging" if rel_5d <= -1.0 else "inline"
        rotation.append({"symbol": sector.symbol, "return_1d_pct": sector.return_1d_pct if ok else None,
                         "return_5d_pct": sector.return_5d_pct if ok else None,
                         "relative_strength_1d_pct": rel_1d, "relative_strength_5d_pct": rel_5d,
                         "rotation_label": label, "usable": ok})
    rotation.sort(key=lambda row: row["relative_strength_5d_pct"] if row["relative_strength_5d_pct"] is not None else float("-inf"), reverse=True)

    index_rows = []
    for item in indices:
        ok = _usable(item.provenance, now=reference, max_age_seconds=max_age_seconds) and skew(item.provenance) <= max_timestamp_skew_seconds
        index_rows.append({"symbol": item.symbol, "last_value": item.last_value if ok else None,
                           "return_1d_pct": item.return_1d_pct if ok else None,
                           "return_5d_pct": item.return_5d_pct if ok else None,
                           "return_20d_pct": item.return_20d_pct if ok else None, "usable": ok})

    return {
        "regime": regime,
        "regime_score": round(normalized_score, 2) if normalized_score is not None else None,
        "score_method": "heuristic_weighted_market_context_v1",
        "score_components": components,
        "component_coverage_pct": round(coverage * 100, 2),
        "indices": index_rows,
        "breadth": breadth_rows,
        "breadth_summary": {"average_advancing_pct": round(breadth_pct, 2) if breadth_pct is not None else None,
                            "usable_universes": len(usable_breadth), "submitted_universes": len(breadth)},
        "india_vix": {"value": india_vix.value if vix_ok else None,
                      "change_pct": india_vix.change_pct if vix_ok else None,
                      "zone": vix_zone if vix_ok else "unavailable", "usable": vix_ok,
                      "zone_method": "heuristic_bands_not_exchange_classification"},
        "sector_rotation": rotation,
        "data_quality": {"nifty_usable": nifty_ok, "max_timestamp_skew_seconds": max_timestamp_skew_seconds,
                         "observed_max_skew_seconds": round(max((skew(x.provenance) for x in [*indices, *breadth, india_vix, *sector_rows]), default=0), 2)},
        "interpretation": "Research context only. Regime and sector labels are heuristic diagnostics, not calibrated probabilities or trade instructions.",
        "paper_trading": True,
        "live_execution_enabled": False,
    }
