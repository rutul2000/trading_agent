from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import sqlite3

import pytest

from app.market_data import historical_iv, option_snapshots
from app.market_data.option_analytics import black_scholes_price


@pytest.fixture
def iv_db(tmp_path, monkeypatch):
    path = tmp_path / "historical_iv.sqlite3"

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
    monkeypatch.setattr(historical_iv, "get_connection", connection)
    with connection() as con:
        option_snapshots._ensure_schema(con)
    return path


def _store(stamp, iv, *, expiry="2027-02-05", provider="zerodha_kite_cli",
           source="kite_cli_option_chain", verified=True, data_status="live"):
    spot, strike = 25000.0, 25000.0
    t = historical_iv.time_to_expiry_years(expiry, stamp)
    call = black_scholes_price(spot, strike, t, 0.06, iv, "CE")
    put = black_scholes_price(spot, strike, t, 0.06, iv, "PE")
    with historical_iv.get_connection() as con:
        cursor = con.execute(
            """INSERT INTO option_chain_snapshots
               (underlying, expiry, spot, provider, source, observed_at, received_at,
                data_status, verified, warnings_json, inserted_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', ?)""",
            ("NIFTY", expiry, spot, provider, source, stamp.isoformat(),
             stamp.isoformat(), data_status, int(verified), stamp.isoformat()),
        )
        sid = cursor.lastrowid
        for side, price in (("CE", call), ("PE", put)):
            con.execute(
                """INSERT INTO option_contract_snapshots
                   (snapshot_id, instrument_key, strike, option_type, oi, volume, ltp, bid, ask)
                   VALUES (?, ?, ?, ?, 1000, 100, ?, ?, ?)""",
                (sid, f"NFO:NIFTY:{expiry}:25000:{side}", strike, side,
                 price, price * 0.999, price * 1.001),
            )
    return sid


def _current(stamp, iv=0.30):
    _store(stamp, iv)
    return option_snapshots.latest_option_chain_with_oi_changes("NIFTY", "2027-02-05")


def test_historical_atm_iv_rank_and_percentile_use_prior_observations_only(iv_db):
    start = datetime(2027, 1, 1, 4, 0, tzinfo=timezone.utc)
    for index in range(20):
        _store(start + timedelta(minutes=index), 0.15 + index * 0.005)
    current = _current(start + timedelta(minutes=20), 0.30)

    result = historical_iv.historical_atm_iv_context(current)

    assert result["status"] == "ok"
    assert result["history_observations"] == 20
    assert result["iv_rank"] == pytest.approx(100.0)
    assert result["iv_percentile"] == pytest.approx(100.0)
    assert result["current_atm_iv"] == pytest.approx(0.30, abs=1e-4)


def test_insufficient_history_does_not_emit_rank(iv_db):
    stamp = datetime(2027, 1, 1, 4, 0, tzinfo=timezone.utc)
    for index in range(19):
        _store(stamp + timedelta(minutes=index), 0.20 + index * 0.001)
    current = _current(stamp + timedelta(minutes=19), 0.25)

    result = historical_iv.historical_atm_iv_context(current)

    assert result["status"] == "insufficient_history"
    assert result["iv_rank"] is None
    assert result["iv_percentile"] is None


def test_history_excludes_future_and_unverified_or_incomparable_snapshots(iv_db):
    stamp = datetime(2027, 1, 1, 4, 0, tzinfo=timezone.utc)
    for index in range(18):
        _store(stamp + timedelta(minutes=index), 0.20 + index * 0.002)
    _store(stamp + timedelta(minutes=18), 0.22, verified=False)
    _store(stamp + timedelta(minutes=18), 0.22, provider="other_provider")
    _store(stamp + timedelta(minutes=18), 0.22, source="other_source")
    _store(stamp + timedelta(minutes=22), 0.23)  # future relative to current
    current = _current(stamp + timedelta(minutes=20), 0.25)

    result = historical_iv.historical_atm_iv_context(current)

    assert result["history_observations"] == 18
    assert result["status"] == "insufficient_history"


def test_expiry_mismatch_and_invalid_midpoint_are_excluded(iv_db):
    stamp = datetime(2027, 1, 1, 4, 0, tzinfo=timezone.utc)
    for index in range(20):
        _store(stamp + timedelta(minutes=index), 0.20 + index * 0.001,
               expiry="2027-02-12")
    current = _current(stamp + timedelta(minutes=20), 0.25)
    result = historical_iv.historical_atm_iv_context(current)
    assert result["history_observations"] == 0
    assert result["status"] == "insufficient_history"

    current["contracts"][0]["bid"] = 0
    current["contracts"][1]["ask"] = None
    invalid = historical_iv.historical_atm_iv_context(current)
    assert invalid["status"] == "unavailable"
    assert invalid["iv_rank"] is None


def test_history_requires_timezone_aware_current_snapshot(iv_db):
    current = {
        "snapshot_id": 1, "underlying": "NIFTY", "expiry": "2027-02-05",
        "provider": "zerodha_kite_cli", "source": "kite_cli_option_chain",
        "received_at": "2027-01-01T10:00:00", "spot": 25000, "contracts": [],
    }
    with pytest.raises(ValueError, match="timezone-aware"):
        historical_iv.historical_atm_iv_context(current)
