"""Leakage-aware walk-forward splits and configurable Indian-market cost estimates.

This module is deliberately data- and broker-independent. It never fetches data,
fits strategies, places orders, or assumes statutory rates. Callers must provide
a date-effective, verified cost schedule for the relevant exchange/product.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from math import isfinite
from typing import Any, Iterable


def _timestamp(value: Any) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("each observation requires an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("timestamps must be valid ISO-8601 values") from exc
    if parsed.tzinfo is None:
        raise ValueError("timestamps must include a timezone")
    return parsed


def chronological_walk_forward_splits(
    observations: Iterable[dict[str, Any]],
    *,
    train_size: int,
    test_size: int,
    step_size: int | None = None,
    gap: int = 0,
    expanding: bool = True,
) -> dict[str, Any]:
    """Create ordered index windows; gap observations are excluded before each test.

    Input must already be chronologically ordered and have unique timestamps.
    No data is shuffled, resampled, imputed, or modified.
    """
    rows = list(observations)
    if train_size < 2 or test_size < 1 or gap < 0:
        raise ValueError("train_size must be >=2, test_size >=1 and gap >=0")
    step = test_size if step_size is None else step_size
    if step < 1:
        raise ValueError("step_size must be >=1")
    stamps = [_timestamp(row.get("timestamp")) for row in rows]
    if any(stamps[i] <= stamps[i - 1] for i in range(1, len(stamps))):
        raise ValueError("observations must have strictly increasing unique timestamps")

    splits = []
    train_end = train_size
    while train_end + gap + test_size <= len(rows):
        test_start = train_end + gap
        test_end = test_start + test_size
        train_start = 0 if expanding else train_end - train_size
        splits.append({
            "fold": len(splits) + 1,
            "train_start_index": train_start,
            "train_end_index_exclusive": train_end,
            "gap_start_index": train_end,
            "gap_end_index_exclusive": test_start,
            "test_start_index": test_start,
            "test_end_index_exclusive": test_end,
            "train_start": stamps[train_start].isoformat(),
            "train_end": stamps[train_end - 1].isoformat(),
            "test_start": stamps[test_start].isoformat(),
            "test_end": stamps[test_end - 1].isoformat(),
            "train_observations": train_end - train_start,
            "excluded_gap_observations": gap,
            "test_observations": test_size,
        })
        train_end += step
    if not splits:
        raise ValueError("insufficient observations for one complete train/gap/test fold")
    return {
        "split_count": len(splits),
        "observation_count": len(rows),
        "mode": "expanding" if expanding else "rolling",
        "splits": splits,
        "integrity": {
            "chronological": True,
            "timestamps_unique": True,
            "shuffled": False,
            "gap_observations_excluded": True,
            "input_observations_modified": False,
        },
    }


@dataclass(frozen=True)
class IndianMarketCostSchedule:
    """Caller-supplied rates; all rates are decimal fractions, not percentages."""
    brokerage_per_order: float
    brokerage_cap_per_order: float
    stt_sell_rate: float
    exchange_transaction_rate: float
    sebi_turnover_rate: float
    gst_rate: float
    stamp_buy_rate: float
    slippage_rate_per_side: float = 0.0
    dp_charge_per_sell_order: float = 0.0
    schedule_name: str = ""
    effective_from: str = ""
    source_reference: str = ""
    stt_buy_rate: float = 0.0

    def __post_init__(self) -> None:
        numeric = (
            self.brokerage_per_order, self.brokerage_cap_per_order,
            self.stt_sell_rate, self.exchange_transaction_rate,
            self.sebi_turnover_rate, self.gst_rate, self.stamp_buy_rate,
            self.slippage_rate_per_side, self.dp_charge_per_sell_order, self.stt_buy_rate,
        )
        if any(isinstance(v, bool) or not isfinite(float(v)) or v < 0 for v in numeric):
            raise ValueError("cost schedule rates and fixed charges must be finite and non-negative")
        if self.brokerage_cap_per_order <= 0:
            raise ValueError("brokerage_cap_per_order must be > 0")
        if self.gst_rate > 1 or any(v > 1 for v in numeric[2:]):
            raise ValueError("rate fields must be decimal fractions between 0 and 1")


def estimate_round_trip_cost(
    *,
    side: str,
    quantity: int,
    entry_price: float,
    exit_price: float,
    schedule: IndianMarketCostSchedule,
) -> dict[str, Any]:
    """Estimate charges and net P&L for one completed long/short round trip.

    STT is applied to sell turnover and stamp duty to buy turnover. Brokerage,
    exchange and SEBI charges are per their configured schedule; GST is applied
    to brokerage + exchange + SEBI charges. Slippage is modelled on both legs.
    This is an estimate, not a contract note or tax/legal determination.
    """
    direction = side.strip().upper()
    if direction not in {"BUY", "SELL"}:
        raise ValueError("side must be BUY (long) or SELL (short)")
    if isinstance(quantity, bool) or quantity <= 0:
        raise ValueError("quantity must be a positive integer")
    if int(quantity) != quantity:
        raise ValueError("quantity must be a positive integer")
    for name, value in (("entry_price", entry_price), ("exit_price", exit_price)):
        if isinstance(value, bool) or not isfinite(float(value)) or value <= 0:
            raise ValueError(f"{name} must be finite and > 0")

    entry_turnover = quantity * float(entry_price)
    exit_turnover = quantity * float(exit_price)
    buy_turnover, sell_turnover = (
        (entry_turnover, exit_turnover) if direction == "BUY"
        else (exit_turnover, entry_turnover)
    )
    total_turnover = entry_turnover + exit_turnover
    brokerage = 2 * min(schedule.brokerage_per_order, schedule.brokerage_cap_per_order)
    exchange = total_turnover * schedule.exchange_transaction_rate
    sebi = total_turnover * schedule.sebi_turnover_rate
    stt = buy_turnover * schedule.stt_buy_rate + sell_turnover * schedule.stt_sell_rate
    stamp = buy_turnover * schedule.stamp_buy_rate
    gst = (brokerage + exchange + sebi) * schedule.gst_rate
    slippage = total_turnover * schedule.slippage_rate_per_side
    dp = schedule.dp_charge_per_sell_order
    charges = {
        "brokerage": brokerage, "stt": stt, "exchange_transaction": exchange,
        "sebi_turnover": sebi, "gst": gst, "stamp_duty": stamp,
        "slippage": slippage, "dp_charge": dp,
    }
    total_cost = sum(charges.values())
    gross_pnl = quantity * (
        float(exit_price) - float(entry_price)
        if direction == "BUY" else float(entry_price) - float(exit_price)
    )
    net_pnl = gross_pnl - total_cost
    return {
        "side": direction, "quantity": int(quantity),
        "entry_turnover": round(entry_turnover, 4),
        "exit_turnover": round(exit_turnover, 4),
        "gross_pnl": round(gross_pnl, 4),
        "charges": {key: round(value, 4) for key, value in charges.items()},
        "total_cost": round(total_cost, 4),
        "net_pnl": round(net_pnl, 4),
        "net_return_on_entry_turnover_pct": round(net_pnl / entry_turnover * 100, 6),
        "cost_schedule": {
            "name": schedule.schedule_name,
            "effective_from": schedule.effective_from,
            "source_reference": schedule.source_reference,
            "rates_are_caller_supplied": True,
            "stt_buy_rate": schedule.stt_buy_rate,
        },
        "limitations": [
            "Estimate only; verify rates, product classification and effective dates against official sources and broker contract notes.",
            "No market impact, partial fills, latency, liquidity, margin funding or taxes beyond configured line items are modelled.",
            "DP charge is a caller-supplied fixed sell-order amount and may not apply to every product.",
        ],
    }
