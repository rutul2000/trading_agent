from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import sqlite3

import pytest

from app.market_data import option_snapshots
from app.market_data.kite_options import normalize_kite_option_chain


@pytest.fixture
def isolated_db(tmp_path, monkeypatch):
    path = tmp_path / "options.sqlite3"

    @contextmanager
    def connection():
        con = sqlite3.connect(path)
        con.row_factory = sqlite3.Row
        try:
            yield con
            con.commit()
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()

    monkeypatch.setattr(option_snapshots, "get_connection", connection)
    return path


def payload(oi=1000, ltp=10.0, stamp=None, expiry="2027-01-05"):
    return {
        "underlying": "NIFTY",
        "expiry": expiry,
        "spot": 25100,
        "window_pcr": 1.2,
        "rows": [{
            "strike": 25100,
            "atm": True,
            "call": {
                "instrument": "NFO:NIFTY2710525100CE",
                "last_price": ltp, "oi": oi, "volume": 1000,
                "bid": ltp - 0.05, "ask": ltp + 0.05,
            },
            "put": {
                "instrument": "NFO:NIFTY2710525100PE",
                "last_price": 8.0, "oi": 2000, "volume": 1200,
                "bid": 7.95, "ask": 8.05,
            },
        }],
    }


def save(oi, ltp, stamp, expiry="2027-01-05"):
    normalized = normalize_kite_option_chain(
        payload(oi, ltp, expiry=expiry),
        received_at=stamp,
    )
    return option_snapshots.persist_option_chain_snapshot(normalized)


def test_first_snapshot_is_baseline_and_never_invents_oi_change(isolated_db):
    now = datetime(2026, 12, 31, 5, 0, tzinfo=timezone.utc)
    saved = save(1000, 10.0, now)
    result = option_snapshots.latest_option_chain_with_oi_changes("NIFTY")

    assert saved["contracts_saved"] == 2
    call = next(c for c in result["contracts"] if c["option_type"] == "CE")
    assert call["oi_change"] is None
    assert call["oi_change_pct"] is None
    assert call["price_change_pct"] is None
    assert call["buildup_classification"] == "unclassified"
    assert call["comparison"]["comparable"] is False


def test_comparable_snapshots_calculate_oi_price_and_buildup(isolated_db):
    first = datetime(2026, 12, 31, 5, 0, tzinfo=timezone.utc)
    second = first + timedelta(seconds=60)
    save(1000, 10.0, first)
    save(1100, 11.0, second)

    result = option_snapshots.latest_option_chain_with_oi_changes("NIFTY")
    call = next(c for c in result["contracts"] if c["option_type"] == "CE")
    put = next(c for c in result["contracts"] if c["option_type"] == "PE")

    assert call["oi_change"] == 100
    assert call["oi_change_pct"] == pytest.approx(10.0)
    assert call["price_change_pct"] == pytest.approx(10.0)
    assert call["buildup_classification"] == "long_buildup"
    assert call["comparison"]["comparable"] is True
    assert put["oi_change"] == 0
    assert put["buildup_classification"] == "unchanged"


def test_stale_baseline_is_not_used(isolated_db):
    first = datetime(2026, 12, 31, 5, 0, tzinfo=timezone.utc)
    save(1000, 10.0, first)
    save(1100, 11.0, first + timedelta(minutes=20))

    result = option_snapshots.latest_option_chain_with_oi_changes(
        "NIFTY", max_gap_seconds=900
    )
    call = next(c for c in result["contracts"] if c["option_type"] == "CE")
    assert call["oi_change"] is None
    assert call["buildup_classification"] == "unclassified"
    assert call["comparison"]["comparable"] is False
    assert call["comparison"]["interval_seconds"] == 1200


def test_expiry_filter_and_missing_history(isolated_db):
    assert option_snapshots.latest_option_chain_with_oi_changes("NIFTY") is None
    now = datetime(2026, 12, 31, 5, 0, tzinfo=timezone.utc)
    save(1000, 10.0, now)
    assert option_snapshots.latest_option_chain_with_oi_changes(
        "NIFTY", "2027-02-05"
    ) is None


@pytest.mark.parametrize("gap", [0, -1, 86401])
def test_invalid_comparison_window_rejected(isolated_db, gap):
    with pytest.raises(ValueError):
        option_snapshots.latest_option_chain_with_oi_changes(
            "NIFTY", max_gap_seconds=gap
        )



def test_list_stored_expiries_returns_only_verified_live_delayed_expiries(isolated_db):
    now = datetime(2026, 12, 31, 5, 0, tzinfo=timezone.utc)
    save(1000, 10.0, now - timedelta(days=2), expiry="2026-12-30")
    save(1000, 10.0, now, expiry="2027-01-05")
    save(1000, 10.0, now + timedelta(minutes=1), expiry="2027-01-12")
    expiries = option_snapshots.list_stored_option_expiries("NIFTY", limit=6)

    assert expiries == ["2027-01-05", "2027-01-12"]


def test_list_stored_expiries_validates_limit(isolated_db):
    with pytest.raises(ValueError, match="limit"):
        option_snapshots.list_stored_option_expiries("NIFTY", limit=0)
