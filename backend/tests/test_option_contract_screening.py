from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.market_data.option_analytics import black_scholes_price
from app.market_data.option_contract_screening import screen_option_contracts

IST = ZoneInfo("Asia/Kolkata")


def _snapshot(as_of=None):
    as_of = as_of or datetime(2027, 1, 1, 10, 0, tzinfo=IST)
    expiry = "2027-01-29"
    t = 28 / 365
    contracts = []
    for side, suffix in (("CE", "C"), ("PE", "P")):
        mid = black_scholes_price(25000, 25000, t, 0.06, 0.25, side)
        contracts.append({
            "instrument_key": f"NFO:NIFTY2702925000{suffix}",
            "strike": 25000,
            "option_type": side,
            "bid": mid * 0.995,
            "ask": mid * 1.005,
            "oi": 100000,
            "volume": 25000,
        })
    return {
        "underlying": "NIFTY",
        "expiry": expiry,
        "spot": 25000,
        "received_at": (as_of - timedelta(seconds=10)).isoformat(),
        "verified": True,
        "data_status": "live",
        "contracts": contracts,
    }, as_of


def test_screen_returns_both_sides_with_per_unit_payoff_and_no_lot_assumption():
    snapshot, as_of = _snapshot()
    result = screen_option_contracts(snapshot, as_of=as_of)

    assert result["status"] == "ok"
    assert len(result["call_candidates"]) == 1
    assert len(result["put_candidates"]) == 1
    call = result["call_candidates"][0]
    put = result["put_candidates"][0]
    assert call["option_type"] == "CE"
    assert put["option_type"] == "PE"
    assert call["lot_size"] is None
    assert call["lot_level_payoff"] is None
    assert call["premium_at_risk_per_unit_for_long_option"] == pytest.approx(call["midpoint"])
    assert call["breakeven_at_expiry_before_costs_per_unit"] == pytest.approx(25000 + call["midpoint"])
    assert call["greeks_per_unit"]["delta"] > 0
    assert put["greeks_per_unit"]["delta"] < 0
    assert result["policy"]["both_sides_screened_without_directional_preference"] is True
    assert result["live_execution_enabled"] is False


@pytest.mark.parametrize("verified,status,age", [
    (False, "live", 10),
    (True, "historical", 10),
    (True, "live", 180),
])
def test_screen_blocks_unverified_non_live_or_stale_snapshots(verified, status, age):
    snapshot, as_of = _snapshot()
    snapshot["verified"] = verified
    snapshot["data_status"] = status
    snapshot["received_at"] = (as_of - timedelta(seconds=age)).isoformat()

    result = screen_option_contracts(snapshot, as_of=as_of, max_age_seconds=120)

    assert result["status"] == "unavailable"
    assert result["call_candidates"] == []
    assert result["put_candidates"] == []


def test_screen_rejects_wide_spreads_and_insufficient_liquidity():
    snapshot, as_of = _snapshot()
    snapshot["contracts"][0]["ask"] = snapshot["contracts"][0]["bid"] * 1.10
    snapshot["contracts"][1]["oi"] = 1

    result = screen_option_contracts(
        snapshot, as_of=as_of, max_spread_pct=2.0, min_open_interest=1000
    )

    assert result["screened_count"] == 0
    assert result["rejected_counts"]["wide_spread"] == 1
    assert result["rejected_counts"]["insufficient_oi_or_volume"] == 1


def test_screen_requires_aware_clock_and_valid_thresholds():
    snapshot, as_of = _snapshot()
    with pytest.raises(ValueError, match="timezone-aware"):
        screen_option_contracts(snapshot, as_of=datetime(2027, 1, 1, 10, 0))
    with pytest.raises(ValueError, match="delta bounds"):
        screen_option_contracts(snapshot, as_of=as_of, delta_min=0.8, delta_max=0.2)
