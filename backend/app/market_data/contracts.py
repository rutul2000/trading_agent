"""Provider-neutral, provenance-aware market-data contracts.

These models validate observations; they do not fetch data or imply that a
provider currently exposes a particular feed. Adapters must populate them only
from an authenticated, documented source.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class StrictMarketModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class DataProvenance(StrictMarketModel):
    provider: str = Field(min_length=1, max_length=80)
    source: str = Field(min_length=1, max_length=120)
    instrument_key: str = Field(min_length=1, max_length=120)
    exchange: str = Field(min_length=2, max_length=12)
    observed_at: datetime
    received_at: datetime
    data_status: Literal["live", "delayed", "historical", "unknown"] = "unknown"
    verified: bool = False
    warnings: tuple[str, ...] = ()

    @field_validator("observed_at", "received_at")
    @classmethod
    def require_timezone_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_order(self) -> "DataProvenance":
        if self.received_at < self.observed_at:
            raise ValueError("received_at cannot precede observed_at")
        if self.verified and self.data_status == "unknown":
            raise ValueError("verified data must declare live, delayed or historical status")
        return self

    def age_seconds(self, now: datetime | None = None) -> float:
        reference = now or datetime.now(timezone.utc)
        if reference.tzinfo is None or reference.utcoffset() is None:
            raise ValueError("now must be timezone-aware")
        return max(0.0, (reference - self.observed_at).total_seconds())

    def is_fresh(self, max_age_seconds: float, now: datetime | None = None) -> bool:
        if max_age_seconds <= 0:
            raise ValueError("max_age_seconds must be positive")
        return self.age_seconds(now) <= max_age_seconds


class OptionContractObservation(StrictMarketModel):
    underlying: str = Field(min_length=1, max_length=40)
    expiry: date
    strike: float = Field(gt=0)
    option_type: Literal["CE", "PE"]
    instrument_key: str = Field(min_length=1, max_length=120)
    instrument_token: int | None = Field(default=None, gt=0)
    # Kite's chain snapshot omits lot size; keep it unknown until joined to a verified instrument master.
    lot_size: int | None = Field(default=None, gt=0)
    oi: int = Field(ge=0)
    oi_change: int | None = None
    volume: int = Field(ge=0)
    ltp: float = Field(ge=0)
    price_change: float | None = None
    bid: float | None = Field(default=None, ge=0)
    ask: float | None = Field(default=None, ge=0)
    iv: float | None = Field(default=None, ge=0, le=5)
    provenance: DataProvenance

    @model_validator(mode="after")
    def validate_market_fields(self) -> "OptionContractObservation":
        if self.bid is not None and self.ask is not None and self.bid > self.ask:
            raise ValueError("bid cannot exceed ask")
        if self.provenance.instrument_key != self.instrument_key:
            raise ValueError("provenance instrument_key must match contract instrument_key")
        return self


class OptionChainObservation(StrictMarketModel):
    underlying: str = Field(min_length=1, max_length=40)
    expiry: date
    spot: float = Field(gt=0)
    provenance: DataProvenance
    contracts: tuple[OptionContractObservation, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_contract_set(self) -> "OptionChainObservation":
        seen: set[tuple[date, float, str]] = set()
        for contract in self.contracts:
            if contract.underlying != self.underlying or contract.expiry != self.expiry:
                raise ValueError("all contracts must match chain underlying and expiry")
            key = (contract.expiry, contract.strike, contract.option_type)
            if key in seen:
                raise ValueError("duplicate option contract in chain")
            seen.add(key)
        return self

    def is_usable(self, max_age_seconds: float, now: datetime | None = None) -> bool:
        return (
            self.provenance.verified
            and self.provenance.data_status in {"live", "delayed"}
            and self.provenance.is_fresh(max_age_seconds, now)
            and all(c.provenance.verified for c in self.contracts)
        )


class FuturesContractObservation(StrictMarketModel):
    underlying: str = Field(min_length=1, max_length=40)
    expiry: date
    instrument_key: str = Field(min_length=1, max_length=120)
    instrument_token: int | None = Field(default=None, gt=0)
    lot_size: int = Field(gt=0)
    last_price: float = Field(gt=0)
    open_interest: int = Field(ge=0)
    oi_change: int | None = None
    price_change: float | None = None
    volume: int = Field(ge=0)
    provenance: DataProvenance

    @model_validator(mode="after")
    def validate_identity(self) -> "FuturesContractObservation":
        if self.provenance.instrument_key != self.instrument_key:
            raise ValueError("provenance instrument_key must match futures instrument_key")
        return self


class MarketIndexObservation(StrictMarketModel):
    symbol: str = Field(min_length=1, max_length=40)
    last_value: float = Field(gt=0)
    change: float | None = None
    change_percent: float | None = None
    provenance: DataProvenance


class BreadthObservation(StrictMarketModel):
    universe: str = Field(min_length=1, max_length=80)
    advances: int = Field(ge=0)
    declines: int = Field(ge=0)
    unchanged: int = Field(ge=0)
    provenance: DataProvenance

    @property
    def total(self) -> int:
        return self.advances + self.declines + self.unchanged

    @property
    def advance_decline_ratio(self) -> float | None:
        if self.declines == 0:
            return None if self.advances == 0 else float("inf")
        return self.advances / self.declines
