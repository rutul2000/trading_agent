from datetime import date, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from app.market_data.contracts import (
    BreadthObservation,
    DataProvenance,
    OptionChainObservation,
    OptionContractObservation,
)


NOW = datetime(2026, 12, 31, 4, 30, tzinfo=timezone.utc)


def provenance(key="NFO:TEST"):
    return DataProvenance(
        provider="test-provider",
        source="authenticated-market-feed",
        instrument_key=key,
        exchange="NFO",
        observed_at=NOW,
        received_at=NOW + timedelta(seconds=1),
        data_status="live",
        verified=True,
    )


def option(key, kind="CE", strike=100):
    return OptionContractObservation(
        underlying="TEST",
        expiry=date(2027, 1, 28),
        strike=strike,
        option_type=kind,
        instrument_key=key,
        lot_size=25,
        oi=1000,
        oi_change=100,
        volume=200,
        ltp=10,
        price_change=1,
        bid=9.9,
        ask=10.1,
        iv=0.2,
        provenance=provenance(key),
    )


def test_provenance_freshness_is_explicit():
    p = provenance()
    assert p.is_fresh(5, NOW + timedelta(seconds=4))
    assert not p.is_fresh(2, NOW + timedelta(seconds=4))


def test_naive_timestamps_are_rejected():
    with pytest.raises(ValidationError):
        DataProvenance(
            provider="p", source="s", instrument_key="NFO:X", exchange="NFO",
            observed_at=datetime(2026, 12, 31), received_at=NOW,
            data_status="live", verified=True,
        )


def test_verified_unknown_status_is_rejected():
    with pytest.raises(ValidationError):
        DataProvenance(
            provider="p", source="s", instrument_key="NFO:X", exchange="NFO",
            observed_at=NOW, received_at=NOW, verified=True,
        )


def test_option_chain_accepts_matching_unique_contracts():
    chain = OptionChainObservation(
        underlying="TEST", expiry=date(2027, 1, 28), spot=100,
        provenance=provenance("NFO:CHAIN"),
        contracts=(option("NFO:TESTCE"), option("NFO:TESTPE", "PE")),
    )
    assert chain.is_usable(10, NOW + timedelta(seconds=2))


def test_option_chain_rejects_duplicate_contracts():
    with pytest.raises(ValidationError):
        OptionChainObservation(
            underlying="TEST", expiry=date(2027, 1, 28), spot=100,
            provenance=provenance("NFO:CHAIN"),
            contracts=(option("NFO:TESTCE"), option("NFO:TESTCE")),
        )


def test_option_chain_rejects_contract_for_different_expiry():
    wrong = option("NFO:TESTCE").model_copy(update={"expiry": date(2027, 2, 25)})
    with pytest.raises(ValidationError):
        OptionChainObservation(
            underlying="TEST", expiry=date(2027, 1, 28), spot=100,
            provenance=provenance("NFO:CHAIN"), contracts=(wrong,),
        )


def test_option_bid_ask_cross_is_rejected():
    with pytest.raises(ValidationError):
        OptionContractObservation(
            underlying="TEST", expiry=date(2027, 1, 28), strike=100,
            option_type="CE", instrument_key="NFO:TEST", lot_size=25,
            oi=1, volume=1, ltp=10, bid=11, ask=10,
            provenance=provenance("NFO:TEST"),
        )


def test_breadth_reports_ratio_and_zero_declines():
    breadth = BreadthObservation(
        universe="NIFTY50", advances=30, declines=15, unchanged=5,
        provenance=provenance("NSE:NIFTY50"),
    )
    assert breadth.total == 50
    assert breadth.advance_decline_ratio == 2
