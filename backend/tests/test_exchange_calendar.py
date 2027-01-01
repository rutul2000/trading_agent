from datetime import date

import pytest

from app.market_data.exchange_calendar import (
    inspect_trading_date,
    list_calendar_holidays,
    previous_trading_day,
)


def test_nse_fo_2027_calendar_has_official_provenance_and_expected_holidays():
    result = list_calendar_holidays("NSE", 2027, segment="FO")
    assert result["status"] == "ok"
    assert result["calendar_version"] == "2027.1"
    assert result["published_at"] == "2026-12-22"
    assert result["circular_number"] == "NSE/FAOP/78112"
    assert result["circular_reference"] == "179/2026"
    assert result["source"].endswith("/FAOP78112.pdf")
    assert len(result["holidays"]) == 10
    assert {"date": "2027-03-26", "name": "Good Friday"} in result["holidays"]


@pytest.mark.parametrize("day", [
    "2027-01-26", "2027-03-10", "2027-03-22", "2027-03-26",
    "2027-04-14", "2027-04-15", "2027-04-19", "2027-05-17",
    "2027-06-16",
])
def test_nse_fo_weekday_holidays_are_not_trading_days(day):
    result = inspect_trading_date("NSE", day, segment="FO")
    assert result["status"] == "holiday"
    assert result["is_trading_day"] is False
    assert result["calendar_version"] == "2027.1"


def test_nse_muhurat_date_is_special_session_not_regular_session():
    result = inspect_trading_date("NSE", "2027-10-29", segment="FO")
    assert result["status"] == "special_session"
    assert result["is_trading_day"] is True
    assert result["is_regular_session"] is False
    assert result["special_session"]["name"] == "Muhurat Trading"
    assert result["special_session"]["timings_status"] == "notified_separately"


def test_weekends_are_closed_in_verified_calendar():
    result = inspect_trading_date("NSE", date(2027, 1, 2), segment="FO")
    assert result["status"] == "weekend"
    assert result["is_trading_day"] is False


@pytest.mark.parametrize("exchange,year", [
    ("BSE", 2027), ("NSE", 2026), ("NSE", 2028),
])
def test_unknown_exchange_or_year_is_not_inferred(exchange, year):
    result = list_calendar_holidays(exchange, year, segment="FO")
    assert result["status"] == "unknown"
    assert result["holidays"] == []
    assert result["source"] is None


def test_previous_trading_day_finds_previous_open_session_without_mutating_expiry():
    result = previous_trading_day("NSE", "2027-03-29", segment="FO")
    assert result["status"] == "ok"
    assert result["date"] == "2027-03-25"


def test_previous_trading_day_returns_unknown_without_verified_calendar():
    result = previous_trading_day("BSE", "2027-03-29", segment="FO")
    assert result["status"] == "unknown"
    assert result["date"] is None


def test_previous_trading_day_rejects_invalid_lookback():
    with pytest.raises(ValueError):
        previous_trading_day("NSE", "2027-03-29", max_lookback_days=0)
