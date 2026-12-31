from datetime import datetime, timezone

import pytest

from app.market_data.kite_options import normalize_kite_option_chain


@pytest.fixture
def kite_payload():
    return {
        "underlying": "NIFTY",
        "expiry": "2027-01-05",
        "spot": 25115.25,
        "window_pcr": 1.25,
        "rows": [{
            "strike": 25100,
            "atm": True,
            "call": {
                "instrument": "NFO:NIFTY2710525100CE",
                "last_price": 176.4, "oi": 6100965, "oi_change": None,
                "volume": 51273365, "bid": 176.35, "ask": 176.75,
            },
            "put": {
                "instrument": "NFO:NIFTY2710525100PE",
                "last_price": 118.15, "oi": 8719815, "oi_change": None,
                "volume": 66871675, "bid": 117.9, "ask": 118.25,
            },
        }],
    }


def test_kite_chain_normalizes_both_sides_and_preserves_missing_fields(kite_payload):
    now = datetime(2026, 12, 31, 4, 30, tzinfo=timezone.utc)
    result = normalize_kite_option_chain(kite_payload, now)
    assert result["chain"]["underlying"] == "NIFTY"
    assert result["chain"]["spot"] == 25115.25
    assert len(result["chain"]["contracts"]) == 2
    call = result["chain"]["contracts"][0]
    assert call["option_type"] == "CE"
    assert call["oi_change"] is None
    assert call["lot_size"] is None
    assert call["iv"] is None
    assert result["window_pcr"] == 1.25
    assert result["atm_strikes"] == [25100.0]
    assert result["paper_trading"] is True
    assert result["live_execution_enabled"] is False


def test_kite_chain_marks_receipt_time_as_timestamp_proxy(kite_payload):
    result = normalize_kite_option_chain(kite_payload)
    provenance = result["chain"]["provenance"]
    assert provenance["observed_at"] == provenance["received_at"]
    assert "does not include an exchange timestamp" in provenance["warnings"][0]
    assert result["freshness_basis"] == "local_receipt_time_proxy_no_exchange_timestamp"


@pytest.mark.parametrize("bad_spot", [None, 0, -1, float("nan"), float("inf")])
def test_kite_chain_rejects_invalid_spot(kite_payload, bad_spot):
    kite_payload["spot"] = bad_spot
    with pytest.raises(ValueError):
        normalize_kite_option_chain(kite_payload)


def test_kite_chain_rejects_crossed_market(kite_payload):
    kite_payload["rows"][0]["call"]["bid"] = 177
    with pytest.raises(ValueError):
        normalize_kite_option_chain(kite_payload)


def test_kite_chain_rejects_wrong_contract_suffix(kite_payload):
    kite_payload["rows"][0]["call"]["instrument"] = "NFO:NIFTY2710525100PE"
    with pytest.raises(ValueError):
        normalize_kite_option_chain(kite_payload)


def test_kite_chain_rejects_empty_rows(kite_payload):
    kite_payload["rows"] = []
    with pytest.raises(ValueError):
        normalize_kite_option_chain(kite_payload)
