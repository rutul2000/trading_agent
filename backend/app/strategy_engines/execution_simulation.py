"""Conservative next-bar event-driven paper fill simulation from OHLCV bars."""
from __future__ import annotations

from datetime import datetime
from math import floor, isfinite
from typing import Any, Iterable


def _aware_timestamp(value: Any) -> datetime:
    if not isinstance(value, str):
        raise ValueError("timestamps must be ISO-8601 strings with a timezone")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("timestamps must be valid ISO-8601 values") from exc
    if parsed.tzinfo is None:
        raise ValueError("timestamps must include a timezone")
    return parsed


def simulate_next_bar_fills(
    bars: Iterable[dict[str, Any]],
    orders: Iterable[dict[str, Any]],
    *,
    max_participation_rate: float = 0.05,
    adverse_slippage_bps: float = 5.0,
    allow_partial_fills: bool = True,
) -> dict[str, Any]:
    """Simulate MARKET/STOP_MARKET orders only after their submission bar.

    OHLCV does not reveal queue position, spread, intrabar path or executable
    depth. Volume participation is shared across orders per bar; stop gaps fill
    from the worse of the open and stop, then adverse slippage is applied.
    """
    if not isfinite(float(max_participation_rate)) or not 0 < max_participation_rate <= 0.25:
        raise ValueError("max_participation_rate must be >0 and <=0.25")
    if not isfinite(float(adverse_slippage_bps)) or adverse_slippage_bps < 0 or adverse_slippage_bps > 500:
        raise ValueError("adverse_slippage_bps must be between 0 and 500")

    rows = list(bars)
    parsed_bars = []
    for row in rows:
        stamp = _aware_timestamp(row.get("timestamp"))
        try:
            o, h, l, c, v = (float(row[k]) for k in ("open", "high", "low", "close", "volume"))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("each bar requires numeric open/high/low/close/volume") from exc
        if any(not isfinite(x) for x in (o, h, l, c, v)) or min(o, h, l, c) <= 0 or v < 0:
            raise ValueError("OHLC must be finite and positive; volume must be finite and non-negative")
        if h < max(o, c, l) or l > min(o, c, h):
            raise ValueError("bar high/low do not contain open, close and low/high")
        parsed_bars.append((stamp, o, h, l, c, v))
    if any(parsed_bars[i][0] <= parsed_bars[i - 1][0] for i in range(1, len(parsed_bars))):
        raise ValueError("bars must have strictly increasing unique timestamps")

    active = []
    seen_ids = set()
    for raw in orders:
        oid = str(raw.get("order_id", "")).strip()
        side = str(raw.get("side", "")).upper()
        kind = str(raw.get("order_type", "MARKET")).upper()
        submitted = _aware_timestamp(raw.get("submitted_at"))
        qty = raw.get("quantity")
        max_wait = raw.get("max_wait_bars", 3)
        if not oid or oid in seen_ids:
            raise ValueError("orders require unique non-empty order_id values")
        seen_ids.add(oid)
        if side not in {"BUY", "SELL"} or kind not in {"MARKET", "STOP_MARKET"}:
            raise ValueError("side must be BUY/SELL and order_type MARKET/STOP_MARKET")
        if isinstance(qty, bool) or not isinstance(qty, int) or qty <= 0:
            raise ValueError("order quantity must be a positive integer")
        if isinstance(max_wait, bool) or not isinstance(max_wait, int) or max_wait < 1:
            raise ValueError("max_wait_bars must be a positive integer")
        stop = raw.get("stop_price")
        if kind == "STOP_MARKET":
            if isinstance(stop, bool) or not isinstance(stop, (int, float)) or not isfinite(float(stop)) or stop <= 0:
                raise ValueError("STOP_MARKET requires a positive finite stop_price")
        active.append({
            "order_id": oid, "side": side, "order_type": kind, "submitted": submitted,
            "quantity": qty, "remaining": qty, "max_wait": max_wait, "bars_waited": 0,
            "stop_price": float(stop) if stop is not None else None, "status": "PENDING",
        })
    active.sort(key=lambda item: (item["submitted"], item["order_id"]))
    fills = []
    bar_capacity_used: dict[int, int] = {}

    for bar_index, (stamp, open_, high, low, close, volume) in enumerate(parsed_bars):
        capacity = floor(volume * max_participation_rate)
        used = 0
        for order in active:
            if order["status"] != "PENDING" or stamp <= order["submitted"]:
                continue
            order["bars_waited"] += 1
            triggered = order["order_type"] == "MARKET"
            reference = open_
            if order["order_type"] == "STOP_MARKET":
                stop = order["stop_price"]
                triggered = high >= stop if order["side"] == "BUY" else low <= stop
                if triggered:
                    reference = max(open_, stop) if order["side"] == "BUY" else min(open_, stop)
            available = max(0, capacity - used)
            fill_qty = min(order["remaining"], available) if triggered else 0
            if not allow_partial_fills and fill_qty < order["remaining"]:
                fill_qty = 0
            if fill_qty:
                slip = adverse_slippage_bps / 10000.0
                fill_price = reference * (1 + slip if order["side"] == "BUY" else 1 - slip)
                fills.append({
                    "order_id": order["order_id"], "bar_index": bar_index,
                    "timestamp": stamp.isoformat(), "side": order["side"],
                    "quantity": fill_qty, "price": round(fill_price, 8),
                    "reference_price": reference, "adverse_slippage_bps": adverse_slippage_bps,
                    "bar_volume": int(volume), "bar_participation": fill_qty / volume if volume else 0,
                })
                order["remaining"] -= fill_qty
                used += fill_qty
                if order["remaining"] == 0:
                    order["status"] = "FILLED"
            if order["status"] == "PENDING" and order["bars_waited"] >= order["max_wait"]:
                order["status"] = "EXPIRED"
        bar_capacity_used[bar_index] = used

    summaries = [{
        "order_id": o["order_id"], "side": o["side"], "order_type": o["order_type"],
        "requested_quantity": o["quantity"], "filled_quantity": o["quantity"] - o["remaining"],
        "unfilled_quantity": o["remaining"], "status": o["status"],
        "bars_waited": o["bars_waited"],
    } for o in active]
    return {
        "fill_count": len(fills), "fills": fills, "orders": summaries,
        "assumptions": {
            "fill_timing": "first eligible bar strictly after submitted_at",
            "market_reference": "next eligible bar open",
            "stop_reference": "worse of next eligible bar open and stop price",
            "volume_cap": max_participation_rate,
            "shared_bar_volume_budget": True,
            "partial_fills": allow_partial_fills,
            "unfilled_orders": "remain pending up to max_wait_bars, then expire",
            "slippage": "fixed adverse basis points per fill",
        },
        "limitations": [
            "OHLCV proxy only; no bid/ask, queue priority, order book depth, latency or intrabar path.",
            "A touched stop is not proof of executable liquidity; volume participation is a conservative cap, not a queue model.",
            "No limit orders, market impact calibration, brokerage, statutory charges, margin or corporate actions.",
            "Research simulation only; no broker connection or order placement.",
        ],
        "paper_trading": True,
        "live_execution_enabled": False,
    }
