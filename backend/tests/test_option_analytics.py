from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.market_data.option_analytics import (
    analyze_option_chain,
    black_scholes_price,
    calculate_greeks,
    implied_volatility,
    time_to_expiry_years,
)

IST = ZoneInfo("Asia/Kolkata")


def test_iv_solver_recovers_known_call_volatility():
    t = 30 / 365
    price = black_scholes_price(25000, 25100, t, 0.06, 0.22, "CE", 0.01)
    result = implied_volatility(price, 25000, 25100, t, 0.06, "CE", 0.01)
    assert result["status"] == "ok"
    assert result["iv"] == pytest.approx(0.22, abs=1e-6)


def test_iv_solver_recovers_known_put_volatility():
    t = 12 / 365
    price = black_scholes_price(25000, 24900, t, 0.06, 0.31, "PE", 0.0)
    result = implied_volatility(price, 25000, 24900, t, 0.06, "PE", 0.0)
    assert result["status"] == "ok"
    assert result["iv"] == pytest.approx(0.31, abs=1e-6)


@pytest.mark.parametrize("price,reason", [
    (0.0, "non_positive_option_price"),
    (1.0, "price_at_or_below_model_intrinsic_bound"),
    (30000.0, "price_at_or_above_theoretical_upper_bound"),
])
def test_iv_rejects_invalid_price_bounds(price, reason):
    result = implied_volatility(price, 25000, 24000, 30 / 365, 0.06, "CE")
    assert result["iv"] is None
    assert result["reason"] == reason


def test_iv_returns_unavailable_after_expiry():
    result = implied_volatility(100, 25000, 25000, 0, 0.06, "CE")
    assert result["reason"] == "non_positive_spot_strike_or_time"


def test_time_to_expiry_uses_ist_cutoff_and_requires_aware_time():
    now = datetime(2027, 1, 5, 15, 0, tzinfo=IST)
    assert time_to_expiry_years("2027-01-05", now) == pytest.approx(30 / 60 / 24 / 365)
    with pytest.raises(ValueError):
        time_to_expiry_years("2027-01-05", datetime(2027, 1, 5, 15, 0))


def test_call_and_put_greeks_have_expected_delta_signs():
    call = calculate_greeks(25000, 25000, 30 / 365, 0.06, 0.2, "CE")
    put = calculate_greeks(25000, 25000, 30 / 365, 0.06, 0.2, "PE")
    assert 0 < call["delta"] < 1
    assert -1 < put["delta"] < 0
    assert call["gamma"] > 0 and put["gamma"] > 0
    assert call["vega_per_vol_point"] > 0 and put["vega_per_vol_point"] > 0


def test_chain_analytics_keeps_quote_sources_separate_and_labels_assumptions():
    as_of = datetime(2026, 12, 31, 10, 0, tzinfo=IST)
    snapshot = {
        "snapshot_id": 7, "underlying": "NIFTY", "expiry": "2027-01-05",
        "spot": 25000,
        "contracts": [{
            "instrument_key": "NFO:NIFTY2710525000CE", "strike": 25000,
            "option_type": "CE", "bid": 120, "ask": 122, "ltp": 119,
        }],
    }
    result = analyze_option_chain(snapshot, risk_free_rate=0.06, dividend_yield=0.0, as_of=as_of)
    contract = result["contracts"][0]
    assert contract["model_analytics"]["midpoint"]["market_price"] == 121
    assert contract["model_analytics"]["bid"]["market_price"] == 120
    assert contract["model_analytics"]["ask"]["market_price"] == 122
    assert contract["model_analytics"]["ltp"]["market_price"] == 119
    assert "ltp_outside_current_bid_ask" in contract["analytics_warnings"][0]
    assert result["analytics_model"] == "black_scholes_merton_european"
    assert result["paper_trading"] is True
    assert result["live_execution_enabled"] is False


def test_missing_bid_ask_does_not_create_midpoint():
    snapshot = {
        "expiry": "2027-01-05", "spot": 25000,
        "contracts": [{"strike": 25000, "option_type": "CE", "bid": None, "ask": 120, "ltp": 119}],
    }
    result = analyze_option_chain(
        snapshot, as_of=datetime(2026, 12, 31, 10, 0, tzinfo=IST)
    )
    midpoint = result["contracts"][0]["model_analytics"]["midpoint"]
    assert midpoint["iv"] is None
    assert midpoint["reason"] == "quote_not_supplied"


def test_invalid_rate_is_rejected():
    with pytest.raises(ValueError):
        analyze_option_chain({"expiry": "2027-01-05", "spot": 25000, "contracts": []}, risk_free_rate=0.9)


@pytest.mark.parametrize("age_seconds,expected", [(30, "fresh"), (180, "stale")])
def test_snapshot_freshness_is_separate_from_provider_status(age_seconds, expected):
    as_of = datetime(2026, 12, 31, 10, 0, tzinfo=IST)
    received_at = (as_of.replace() - timedelta(seconds=age_seconds)).isoformat()
    snapshot = {
        "snapshot_id": 8, "underlying": "NIFTY", "expiry": "2027-01-05",
        "spot": 25000, "received_at": received_at, "data_status": "live", "verified": True,
        "warnings": ["Lot size, IV, Greeks, and OI change are not supplied by this CLI snapshot and remain unavailable."],
        "contracts": [{"instrument_key": "NFO:NIFTY2710525000CE", "strike": 25000,
                       "option_type": "CE", "bid": 120, "ask": 122, "ltp": 121}],
    }
    result = analyze_option_chain(snapshot, as_of=as_of)
    assert result["data_status"] == "live"
    assert result["freshness"]["status"] == expected
    assert result["freshness"]["usable_for_current_market_research"] is (expected == "fresh")
    assert "model-derived" in result["source_warnings"][0]
    assert result["warnings"] == result["source_warnings"]
    if expected == "stale":
        assert any("snapshot is stale" in warning for warning in result["source_warnings"])


def test_snapshot_without_receipt_timestamp_has_unknown_freshness():
    result = analyze_option_chain({
        "expiry": "2027-01-05", "spot": 25000,
        "contracts": [{"strike": 25000, "option_type": "CE", "bid": 120, "ask": 122, "ltp": 121}],
    }, as_of=datetime(2026, 12, 31, 10, 0, tzinfo=IST))
    assert result["freshness"]["status"] == "unknown"
    assert result["freshness"]["usable_for_current_market_research"] is False
