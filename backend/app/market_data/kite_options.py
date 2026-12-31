"""Normalization for the documented, read-only Kite CLI option-chain snapshot."""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any

from .contracts import DataProvenance, OptionChainObservation, OptionContractObservation


def normalize_kite_option_chain(payload: dict[str, Any], received_at: datetime | None = None) -> dict[str, Any]:
    """Validate Kite chain rows without inventing missing lot size, IV, Greeks or OI changes.

    The CLI response has no exchange timestamp. The local receipt time is retained
    as a freshness proxy and is explicitly called out in provenance warnings.
    """
    received = received_at or datetime.now(timezone.utc)
    if received.tzinfo is None or received.utcoffset() is None:
        raise ValueError("received_at must be timezone-aware")
    underlying = str(payload.get("underlying") or "").strip().upper()
    expiry_raw = payload.get("expiry")
    spot = _positive_number(payload.get("spot"), "spot")
    rows = payload.get("rows")
    if not underlying or not isinstance(expiry_raw, str) or not isinstance(rows, list) or not rows:
        raise ValueError("Kite option-chain response is missing underlying, expiry, spot or rows")
    try:
        expiry = datetime.strptime(expiry_raw, "%Y-%m-%d").date()
    except ValueError as exc:
        raise ValueError("Kite option-chain expiry must be YYYY-MM-DD") from exc

    warnings = (
        "Kite CLI response does not include an exchange timestamp; received_at is used as a freshness proxy.",
        "Lot size, IV, Greeks, and OI change are not supplied by this CLI snapshot and remain unavailable.",
    )
    chain_provenance = DataProvenance(
        provider="zerodha_kite_cli",
        source="options_chain_snapshot",
        instrument_key=f"NFO:{underlying}:OPTION_CHAIN",
        exchange="NFO",
        observed_at=received,
        received_at=received,
        data_status="live",
        verified=True,
        warnings=warnings,
    )
    contracts: list[OptionContractObservation] = []
    normalized_rows: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Kite option-chain row must be an object")
        strike = _positive_number(row.get("strike"), "strike")
        normalized_row: dict[str, Any] = {"strike": strike, "atm": bool(row.get("atm"))}
        for option_type in ("CE", "PE"):
            quote = row.get("call" if option_type == "CE" else "put")
            if not isinstance(quote, dict):
                continue
            instrument = str(quote.get("instrument") or "").strip().upper()
            if not instrument.startswith("NFO:") or not instrument.endswith(option_type):
                raise ValueError("Kite option instrument must be an NFO contract with matching CE/PE suffix")
            ltp = _nonnegative_number(quote.get("last_price"), "last_price")
            oi = _nonnegative_integer(quote.get("oi"), "oi")
            volume = _nonnegative_integer(quote.get("volume"), "volume")
            bid = _optional_nonnegative_number(quote.get("bid"), "bid")
            ask = _optional_nonnegative_number(quote.get("ask"), "ask")
            if bid is not None and ask is not None and bid > ask:
                raise ValueError("Kite option bid cannot exceed ask")
            contract_provenance = DataProvenance(
                provider="zerodha_kite_cli",
                source="options_chain_snapshot",
                instrument_key=instrument,
                exchange="NFO",
                observed_at=received,
                received_at=received,
                data_status="live",
                verified=True,
                warnings=warnings,
            )
            contract = OptionContractObservation(
                underlying=underlying,
                expiry=expiry,
                strike=strike,
                option_type=option_type,
                instrument_key=instrument,
                lot_size=None,
                oi=oi,
                oi_change=None,
                volume=volume,
                ltp=ltp,
                price_change=None,
                bid=bid,
                ask=ask,
                iv=None,
                provenance=contract_provenance,
            )
            contracts.append(contract)
            normalized_row[option_type.lower()] = contract.model_dump(mode="json")
        if "ce" not in normalized_row and "pe" not in normalized_row:
            raise ValueError("Kite option-chain row contains no call or put quote")
        normalized_rows.append(normalized_row)

    chain = OptionChainObservation(
        underlying=underlying,
        expiry=expiry,
        spot=spot,
        provenance=chain_provenance,
        contracts=tuple(contracts),
    )
    pcr = payload.get("window_pcr")
    if pcr is not None:
        pcr = _nonnegative_number(pcr, "window_pcr")
    return {
        "chain": chain.model_dump(mode="json"),
        "rows": normalized_rows,
        "window_pcr": pcr,
        "pcr_scope": "displayed_strike_window",
        "atm_strikes": [r["strike"] for r in normalized_rows if r["atm"]],
        "freshness_seconds": 0,
        "freshness_basis": "local_receipt_time_proxy_no_exchange_timestamp",
        "warnings": list(warnings),
        "paper_trading": True,
        "live_execution_enabled": False,
    }


def _positive_number(value: Any, field: str) -> float:
    result = _number(value, field)
    if result <= 0:
        raise ValueError(f"{field} must be positive")
    return result


def _nonnegative_number(value: Any, field: str) -> float:
    result = _number(value, field)
    if result < 0:
        raise ValueError(f"{field} cannot be negative")
    return result


def _optional_nonnegative_number(value: Any, field: str) -> float | None:
    return None if value is None else _nonnegative_number(value, field)


def _number(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be numeric")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be numeric") from exc
    if not math.isfinite(result):
        raise ValueError(f"{field} must be finite")
    return result


def _nonnegative_integer(value: Any, field: str) -> int:
    number = _nonnegative_number(value, field)
    if not number.is_integer():
        raise ValueError(f"{field} must be an integer")
    return int(number)
