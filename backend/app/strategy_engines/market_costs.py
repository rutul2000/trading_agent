"""Verified, date-effective NSE statutory/market charge schedule registry.

Only the NSE cash and equity-derivatives segments are included. Broker-specific
brokerage and DP charges are deliberately zero until supplied by the caller.
Rates are decimal fractions of the documented charge base.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from .validation import IndianMarketCostSchedule

NSE_COST_SOURCES = {
    "exchange_transaction": "https://nsearchives.nseindia.com/content/circulars/FA73061.pdf",
    "stt": "https://www.nseindia.com/static/products-services/equity-derivatives-securities-transaction-tax",
    "stamp_duty": "https://www.nseindia.com/static/invest/first-time-investor-stamp-duty-charges-taxes",
    "sebi_turnover": "https://www.nseindia.com/static/invest/first-time-investor-sebi-turnover-fees-stt-other-levies",
    "gst_on_sebi_fees": "https://nsearchives.nseindia.com/web/sites/default/files/inline-files/SEBI_CIRCULAR_18072022.pdf",
}

# Verified inputs: NSE transaction charges effective 2026-03-01; STT values
# effective 2026-04-01; central stamp duty rates effective 2020-07-01;
# SEBI turnover fee 0.0001% and GST on SEBI fees 18%.
# Registry availability starts 2026-04-01 because that is the latest effective
# date among the included source schedules.
_EFFECTIVE_FROM = date(2026, 4, 1)
_VERIFIED_THROUGH = date(2027, 1, 1)
_PRODUCTS: dict[str, dict[str, Any]] = {
    "equity_delivery": {
        "exchange_transaction_rate": 0.0000307,
        "stt_buy_rate": 0.001,
        "stt_sell_rate": 0.001,
        "stamp_buy_rate": 0.00015,
        "basis": "cash turnover, both sides",
    },
    "equity_intraday": {
        "exchange_transaction_rate": 0.000030699,
        "stt_buy_rate": 0.0,
        "stt_sell_rate": 0.00025,
        "stamp_buy_rate": 0.00003,
        "basis": "cash turnover, both sides",
    },
    "equity_futures": {
        "exchange_transaction_rate": 0.0000183,
        "stt_buy_rate": 0.0,
        "stt_sell_rate": 0.0005,
        "stamp_buy_rate": 0.00002,
        "basis": "futures traded value, both sides",
    },
    "equity_options": {
        "exchange_transaction_rate": 0.0003553,
        "stt_buy_rate": 0.0,
        "stt_sell_rate": 0.0015,
        "stamp_buy_rate": 0.00003,
        "basis": "option premium turnover, both sides",
    },
}


def get_nse_cost_schedule(
    product: str,
    *,
    as_of: str,
    brokerage_per_order: float = 0.0,
    brokerage_cap_per_order: float = 1.0,
    dp_charge_per_sell_order: float = 0.0,
    slippage_rate_per_side: float = 0.0,
) -> dict[str, Any]:
    """Return a verified NSE schedule or reject dates/products not covered."""
    try:
        requested_date = date.fromisoformat(as_of)
    except (TypeError, ValueError) as exc:
        raise ValueError("as_of must be an ISO date (YYYY-MM-DD)") from exc
    key = product.strip().lower()
    if key not in _PRODUCTS:
        raise ValueError(f"unsupported NSE product; choose one of: {', '.join(_PRODUCTS)}")
    if requested_date < _EFFECTIVE_FROM:
        raise ValueError("no complete verified NSE schedule is registered for this date")
    if requested_date > _VERIFIED_THROUGH:
        raise ValueError("NSE schedule is not verified beyond 2027-01-01")
    values = _PRODUCTS[key]
    schedule = IndianMarketCostSchedule(
        brokerage_per_order=brokerage_per_order,
        brokerage_cap_per_order=brokerage_cap_per_order,
        stt_sell_rate=values["stt_sell_rate"],
        exchange_transaction_rate=values["exchange_transaction_rate"],
        sebi_turnover_rate=0.000001,
        gst_rate=0.18,
        stamp_buy_rate=values["stamp_buy_rate"],
        slippage_rate_per_side=slippage_rate_per_side,
        dp_charge_per_sell_order=dp_charge_per_sell_order,
        schedule_name=f"NSE {key} statutory schedule",
        effective_from=_EFFECTIVE_FROM.isoformat(),
        source_reference=";".join(NSE_COST_SOURCES.values()),
        stt_buy_rate=values["stt_buy_rate"],
    )
    return {
        "product": key,
        "exchange": "NSE",
        "requested_as_of": requested_date.isoformat(),
        "effective_from": _EFFECTIVE_FROM.isoformat(),
        "effective_to": None,
        "verified_through": _VERIFIED_THROUGH.isoformat(),
        "charge_base": values["basis"],
        "schedule": schedule.__dict__,
        "sources": dict(NSE_COST_SOURCES),
        "provenance": {
            "exchange_transaction_effective_from": "2026-03-01",
            "stt_effective_from": "2026-04-01",
            "stamp_duty_effective_from": "2020-07-01",
            "sebi_turnover_fee_rate": "Rs 10 per crore (0.0001%)",
            "gst_on_sebi_fees": "18% from 2022-07-18",
            "brokerage_and_dp": "not statutory; caller supplied",
        },
        "limitations": [
            "NSE only; BSE, MCX, currency, commodities and debt products are not covered.",
            "Brokerage and DP charges are broker/account-specific and are not populated.",
            "Options exercise STT on intrinsic value is not modelled by this round-trip premium schedule.",
            "Exchange fee and STT rounding/contract-note aggregation may differ from this estimate.",
        ],
    }
