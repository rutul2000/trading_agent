from datetime import datetime, timezone

import pytest

from app.market_data.option_payoff import (
    calculate_expiry_payoff,
    match_option_instrument,
    normalize_option_instrument_metadata,
)


NOW = datetime(2027, 1, 1, 10, 0, tzinfo=timezone.utc)


def _metadata(**overrides):
    record = {
        "exchange": "NFO",
        "segment": "NFO-OPT",
        "instrument_type": "CE",
        "tradingsymbol": "NIFTY27JAN25000CE",
        "name": "NIFTY",
        "expiry": "2027-01-28",
        "strike": 25000,
        "lot_size": 65,
        "tick_size": 0.05,
        "instrument_token": 123456,
    }
    record.update(overrides)
    cache = {"exists": True, "stale": False,
             "modified_unix_seconds": NOW.timestamp() - 3600}
    return normalize_option_instrument_metadata(record, cache, as_of=NOW)


def _candidate(**overrides):
    item = {
        "instrument_key": "NFO:NIFTY27JAN25000CE",
        "expiry": "2027-01-28",
        "strike": 25000,
        "option_type": "CE",
        "midpoint": 100.0,
    }
    item.update(overrides)
    return item


def test_verified_instrument_metadata_is_normalized_with_provenance():
    result = _metadata()
    assert result["status"] == "ok"
    assert result["verified"] is True
    assert result["metadata"]["lot_size"] == 65
    assert result["metadata"]["tick_size"] == 0.05
    assert result["metadata"]["instrument_token"] == 123456
    assert result["metadata"]["source"] == "zerodha_kite_cli_daily_instrument_master"


@pytest.mark.parametrize("cache", [
    {"exists": False, "stale": False, "modified_unix_seconds": NOW.timestamp()},
    {"exists": True, "stale": True, "modified_unix_seconds": NOW.timestamp()},
    {"exists": True, "stale": False, "modified_unix_seconds": NOW.timestamp() + 60},
    {"exists": True, "stale": False, "modified_unix_seconds": NOW.timestamp() - 200000},
    {"exists": True, "stale": False},
])
def test_unavailable_or_stale_master_never_verifies_metadata(cache):
    record = {
        "exchange": "NFO", "segment": "NFO-OPT", "instrument_type": "CE",
        "tradingsymbol": "NIFTY27JAN25000CE", "name": "NIFTY",
        "expiry": "2027-01-28", "strike": 25000, "lot_size": 65,
        "tick_size": 0.05, "instrument_token": 123456,
    }
    result = normalize_option_instrument_metadata(record, cache, as_of=NOW)
    assert result["status"] == "unavailable"
    assert result["verified"] is False
    assert result["metadata"] is None


@pytest.mark.parametrize("overrides", [
    {"lot_size": None},
    {"lot_size": 0},
    {"lot_size": 65.5},
    {"tick_size": 0},
    {"strike": float("nan")},
    {"instrument_token": 0},
    {"instrument_type": "FUT"},
    {"exchange": "NSE"},
    {"segment": "NFO-FUT"},
])
def test_invalid_instrument_master_rows_are_rejected(overrides):
    record = {
        "exchange": "NFO", "segment": "NFO-OPT", "instrument_type": "CE",
        "tradingsymbol": "NIFTY27JAN25000CE", "name": "NIFTY",
        "expiry": "2027-01-28", "strike": 25000, "lot_size": 65,
        "tick_size": 0.05, "instrument_token": 123456,
    }
    record.update(overrides)
    result = normalize_option_instrument_metadata(
        record, {"exists": True, "stale": False,
                 "modified_unix_seconds": NOW.timestamp()}, as_of=NOW
    )
    assert result["status"] == "unavailable"
    assert result["metadata"] is None


def test_metadata_join_requires_exact_contract_identity():
    verified = _metadata()
    assert match_option_instrument(_candidate(), verified)["status"] == "ok"
    mismatch = match_option_instrument(_candidate(strike=25100), verified)
    assert mismatch["status"] == "mismatch"
    assert mismatch["metadata"] is None


def test_long_call_payoff_scenarios_per_unit_and_per_lot():
    result = calculate_expiry_payoff(
        _candidate(), _metadata(), position="long", lots=2,
        scenario_spot_prices=[24000, 25000, 25100, 25300],
    )
    assert result["status"] == "ok"
    assert result["per_unit"]["breakeven_at_expiry"] == 25100
    assert result["per_lot"]["quantity"] == 130
    assert result["per_lot"]["premium_value"] == 13000
    assert result["scenarios"][0]["pnl_for_requested_lots_before_costs"] == -13000
    assert result["scenarios"][2]["pnl_for_requested_lots_before_costs"] == 0
    assert result["scenarios"][3]["pnl_for_requested_lots_before_costs"] == 26000
    assert result["live_execution_enabled"] is False


def test_long_put_and_short_call_risk_profiles():
    put_metadata = _metadata(instrument_type="PE", tradingsymbol="NIFTY27JAN25000PE")
    put = _candidate(instrument_key="NFO:NIFTY27JAN25000PE", option_type="PE")
    long_put = calculate_expiry_payoff(put, put_metadata)
    assert long_put["per_unit"]["breakeven_at_expiry"] == 24900
    assert long_put["per_unit"]["max_profit"] == 24900
    short_call = calculate_expiry_payoff(_candidate(), _metadata(), position="short")
    assert short_call["per_lot"]["unbounded_risk"] is True
    assert short_call["per_lot"]["max_profit"] == 6500
    assert short_call["per_lot"]["max_loss"] is None


def test_missing_or_mismatched_metadata_withholds_lot_payoff():
    unavailable = {"status": "unavailable", "verified": False, "metadata": None}
    result = calculate_expiry_payoff(_candidate(), unavailable)
    assert result["status"] == "unavailable"
    assert result["per_lot"] is None
    mismatch = calculate_expiry_payoff(_candidate(strike=25100), _metadata())
    assert mismatch["status"] == "mismatch"
    assert mismatch["per_lot"] is None


@pytest.mark.parametrize("kwargs", [
    {"position": "unknown"},
    {"lots": 0},
    {"lots": True},
])
def test_payoff_rejects_invalid_position_or_lot_count(kwargs):
    with pytest.raises(ValueError):
        calculate_expiry_payoff(_candidate(), _metadata(), **kwargs)


def test_payoff_rejects_invalid_scenario_prices():
    with pytest.raises(ValueError, match="cannot be negative"):
        calculate_expiry_payoff(_candidate(), _metadata(), scenario_spot_prices=[-1])


def test_expiry_profile_uses_ist_cutoff_and_does_not_guess_calendar_class():
    from app.market_data.option_payoff import expiry_profile
    profile = expiry_profile("2027-01-01", as_of=datetime(2027, 1, 1, 9, 0, tzinfo=timezone.utc))
    assert profile["status"] == "expiry_day"
    assert profile["cutoff_convention"] == "15:30 Asia/Kolkata"
    assert profile["weekly_or_monthly_classification"] is None
    assert profile["holiday_adjustment"] == "not applied; listed expiry must come from verified instrument master"


def test_expired_contract_is_reported_without_payoff_recommendation():
    from app.market_data.option_payoff import expiry_profile
    profile = expiry_profile("2026-12-31", as_of=datetime(2027, 1, 1, 10, 0, tzinfo=timezone.utc))
    assert profile["status"] == "expired"
    assert profile["time_to_expiry_years_act_365"] < 0



def test_expiry_profile_attaches_nse_fo_calendar_without_rewriting_listed_expiry():
    from app.market_data.option_payoff import expiry_profile

    profile = expiry_profile(
        "2027-03-26",
        as_of=datetime(2027, 3, 1, 10, 0, tzinfo=timezone.utc),
        exchange="NFO",
    )
    assert profile["exchange"] == "NSE"
    assert profile["exchange_calendar"]["status"] == "holiday"
    assert profile["exchange_calendar"]["is_trading_day"] is False
    assert profile["previous_trading_day_candidate"]["date"] == "2027-03-25"
    assert profile["expiry"] == "2027-03-26"
    assert profile["expiry_date_adjustment_applied"] is False


def test_expiry_profile_does_not_reuse_nse_calendar_for_bse():
    from app.market_data.option_payoff import expiry_profile

    profile = expiry_profile(
        "2027-03-26",
        as_of=datetime(2027, 3, 1, 10, 0, tzinfo=timezone.utc),
        exchange="BFO",
    )
    assert profile["exchange"] == "BSE"
    assert profile["exchange_calendar"]["status"] == "unknown"
    assert profile["exchange_calendar"]["is_trading_day"] is None
    assert profile["previous_trading_day_candidate"] is None


def test_expiry_profile_flags_muhurat_session_cutoff_as_unverified():
    from app.market_data.option_payoff import expiry_profile

    profile = expiry_profile(
        "2027-10-29",
        as_of=datetime(2027, 10, 1, 10, 0, tzinfo=timezone.utc),
        exchange="NFO",
    )
    assert profile["exchange_calendar"]["status"] == "special_session"
    assert profile["cutoff_status"] == "special_session_timings_not_yet_published"
    assert profile["expiry_date_adjustment_applied"] is False
