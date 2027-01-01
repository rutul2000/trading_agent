"""Versioned, provenance-aware exchange trading calendars.

Only calendars backed by an exchange-issued source are registered here.
Unknown exchanges/years remain unknown; this module never infers an exchange
holiday schedule from a different exchange or from generic public holidays.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any


NSE_FO_2027 = {
    "exchange": "NSE",
    "segment": "FO",
    "year": 2027,
    "version": "2027.1",
    "published_at": "2026-12-22",
    "circular_number": "NSE/FAOP/78112",
    "circular_reference": "179/2026",
    "source_url": "https://archives.nseindia.com/content/circulars/FAOP78112.pdf",
    "holidays": {
        "2027-01-26": "Republic Day",
        "2027-03-10": "Id-Ul-Fitr (Ramadan Eid)",
        "2027-03-22": "Holi",
        "2027-03-26": "Good Friday",
        "2027-04-14": "Dr. Baba Saheb Ambedkar Jayanti",
        "2027-04-15": "Shri Ram Navami",
        "2027-04-19": "Shri Mahavir Jayanti",
        "2027-05-17": "Bakri Id",
        "2027-06-16": "Muharram",
        "2027-10-29": "Diwali Laxmi Pujan",
    },
    "special_sessions": {
        "2027-10-29": {
            "name": "Muhurat Trading",
            "timings_status": "notified_separately",
            "regular_session": False,
        }
    },
}


def _calendar(exchange: str, segment: str, year: int) -> dict[str, Any] | None:
    normalized_exchange = str(exchange or "").strip().upper()
    normalized_segment = str(segment or "").strip().upper()
    if (normalized_exchange, normalized_segment, year) == ("NSE", "FO", 2027):
        return NSE_FO_2027
    return None


def inspect_trading_date(
    exchange: str, session_date: str | date, *, segment: str = "FO"
) -> dict[str, Any]:
    """Return verified session status, or unknown when no sourced calendar exists."""
    day = date.fromisoformat(session_date) if isinstance(session_date, str) else session_date
    if not isinstance(day, date):
        raise ValueError("session_date must be a date or YYYY-MM-DD string")
    calendar = _calendar(exchange, segment, day.year)
    if calendar is None:
        return {
            "status": "unknown",
            "is_trading_day": None,
            "is_regular_session": None,
            "exchange": str(exchange or "").upper(),
            "segment": str(segment or "").upper(),
            "date": day.isoformat(),
            "calendar_version": None,
            "reason": "verified_exchange_calendar_not_available",
            "source": None,
        }

    holiday_name = calendar["holidays"].get(day.isoformat())
    special = calendar["special_sessions"].get(day.isoformat())
    weekend = day.weekday() >= 5
    is_trading_day = not weekend and holiday_name is None
    if special:
        is_trading_day = True
    if weekend:
        status = "weekend"
    elif holiday_name and special:
        status = "special_session"
    elif holiday_name:
        status = "holiday"
    elif special:
        status = "special_session"
    else:
        status = "open"

    return {
        "status": status,
        "is_trading_day": is_trading_day,
        "is_regular_session": bool(is_trading_day and not special),
        "exchange": calendar["exchange"],
        "segment": calendar["segment"],
        "date": day.isoformat(),
        "holiday_name": holiday_name,
        "special_session": special,
        "calendar_version": calendar["version"],
        "published_at": calendar["published_at"],
        "circular_number": calendar["circular_number"],
        "circular_reference": calendar["circular_reference"],
        "source": calendar["source_url"],
    }


def previous_trading_day(
    exchange: str, session_date: str | date, *, segment: str = "FO",
    max_lookback_days: int = 14,
) -> dict[str, Any]:
    """Find the previous verified trading day without changing a contract expiry."""
    day = date.fromisoformat(session_date) if isinstance(session_date, str) else session_date
    if isinstance(max_lookback_days, bool) or not isinstance(max_lookback_days, int) or not 1 <= max_lookback_days <= 31:
        raise ValueError("max_lookback_days must be an integer between 1 and 31")
    for offset in range(1, max_lookback_days + 1):
        candidate = day - timedelta(days=offset)
        result = inspect_trading_date(exchange, candidate, segment=segment)
        if result["status"] == "unknown":
            return {
                "status": "unknown",
                "date": None,
                "reason": "verified_exchange_calendar_not_available",
                "calendar": result,
            }
        if result["is_trading_day"]:
            return {
                "status": "ok",
                "date": candidate.isoformat(),
                "calendar": result,
            }
    return {
        "status": "unavailable",
        "date": None,
        "reason": "no_previous_trading_day_within_lookback",
        "calendar": None,
    }


def list_calendar_holidays(exchange: str, year: int, *, segment: str = "FO") -> dict[str, Any]:
    """Return the sourced holiday list; never substitute another exchange/year."""
    calendar = _calendar(exchange, segment, year)
    if calendar is None:
        return {
            "status": "unknown",
            "exchange": str(exchange or "").upper(),
            "segment": str(segment or "").upper(),
            "year": year,
            "holidays": [],
            "source": None,
        }
    return {
        "status": "ok",
        "exchange": calendar["exchange"],
        "segment": calendar["segment"],
        "year": calendar["year"],
        "calendar_version": calendar["version"],
        "published_at": calendar["published_at"],
        "circular_number": calendar["circular_number"],
        "circular_reference": calendar["circular_reference"],
        "source": calendar["source_url"],
        "holidays": [
            {"date": day, "name": name}
            for day, name in sorted(calendar["holidays"].items())
        ],
        "special_sessions": calendar["special_sessions"],
    }
