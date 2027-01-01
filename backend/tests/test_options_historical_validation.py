from contextlib import contextmanager
from datetime import datetime, timedelta
import sqlite3
from zoneinfo import ZoneInfo

import pytest

from app.market_data import option_snapshots, options_historical_validation
from app.market_data.option_analytics import black_scholes_price, time_to_expiry_years

IST = ZoneInfo("Asia/Kolkata")
EXPIRY = "2026-12-31"


@pytest.fixture
def history_db(tmp_path, monkeypatch):
    path = tmp_path / "options_history.sqlite3"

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

    monkeypatch.setattr(options_historical_validation, "get_connection", connection)
    monkeypatch.setattr(option_snapshots, "get_connection", connection)
    with connection() as con:
        option_snapshots._ensure_schema(con)
    return connection


def _snapshot(connection, stamp, spot, *, expiry=EXPIRY, verified=True,
              data_status="live", iv=0.30, ltp_override=None):
    years = max(time_to_expiry_years(expiry, stamp), 1e-6)
    theoretical = black_scholes_price(spot, 100, years, 0.06, iv, "CE")
    ltp = float(ltp_override if ltp_override is not None else theoretical)
    with connection() as con:
        cursor = con.execute(
            """INSERT INTO option_chain_snapshots
               (underlying, expiry, spot, provider, source, observed_at, received_at,
                data_status, verified, warnings_json, inserted_at)
               VALUES ('NIFTY', ?, ?, 'zerodha_kite_cli', 'kite_cli_option_chain',
                       ?, ?, ?, ?, '[]', ?)""",
            (expiry, spot, stamp.isoformat(), stamp.isoformat(), data_status,
             int(verified), stamp.isoformat()),
        )
        snapshot_id = int(cursor.lastrowid)
        con.execute(
            """INSERT INTO option_contract_snapshots
               (snapshot_id, instrument_key, strike, option_type, oi, volume, ltp, bid, ask)
               VALUES (?, 'NFO:NIFTY:TEST:100CE', 100, 'CE', 1000, 100, ?, ?, ?)""",
            (snapshot_id, ltp, max(0.01, ltp - 0.01), ltp + 0.01),
        )
    return snapshot_id


def test_expiry_validation_uses_only_verified_expiry_day_spot_and_reports_gross_outcomes(history_db):
    entry = datetime(2026, 12, 21, 10, 0, tzinfo=IST)
    pre_expiry = datetime(2026, 12, 30, 10, 0, tzinfo=IST)
    expiry_observation = datetime(2026, 12, 31, 15, 0, tzinfo=IST)
    _snapshot(history_db, entry, 100, iv=0.30)
    _snapshot(history_db, pre_expiry, 105, iv=0.25)
    terminal_id = _snapshot(history_db, expiry_observation, 120, ltp_override=20)

    result = options_historical_validation.validate_historical_option_expiries(
        "nifty", EXPIRY, min_samples=1
    )

    assert result["status"] == "ok"
    assert result["sample_count"] == 3
    expiry_result = result["expiries"][0]
    assert expiry_result["expiry_spot_observation"]["snapshot_id"] == terminal_id
    assert expiry_result["expiry_spot_observation"]["spot"] == 120
    first = expiry_result["samples"][0]
    assert first["expiry_intrinsic_per_unit"] == 20
    assert first["expiry_pnl_per_unit_before_costs"] == pytest.approx(
        20 - first["entry_premium_ltp"]
    )
    assert first["expiry_return_pct_before_costs"] == pytest.approx(
        first["expiry_pnl_per_unit_before_costs"] / first["entry_premium_ltp"] * 100
    )
    assert first["premium_markout_pct"] is not None
    assert first["iv_at_entry"] is not None\n    assert first["iv_change_points"] is not None\n    assert first["iv_comparison_observed_at"] is not None
    assert first["entry_theta_per_day"] < 0
    assert result["live_execution_enabled"] is False
    assert result["execution_enabled"] is False
    assert "not a simulated or guaranteed fill" in result["methodology"]["entry_mark"]


def test_unverified_expiry_day_observation_cannot_be_used_as_terminal_spot(history_db):
    _snapshot(history_db, datetime(2026, 12, 20, 10, 0, tzinfo=IST), 100)
    _snapshot(history_db, datetime(2026, 12, 31, 15, 0, tzinfo=IST), 120, verified=False)

    result = options_historical_validation.validate_historical_option_expiries(
        "NIFTY", EXPIRY, min_samples=1
    )

    assert result["status"] == "unavailable"
    assert result["expiries"][0]["reason"] == "verified_expiry_session_spot_observation_missing"
    assert result["expiries"][0]["sample_count"] == 0


def test_missing_expiry_day_spot_is_not_replaced_with_previous_day_spot(history_db):
    _snapshot(history_db, datetime(2026, 12, 30, 15, 0, tzinfo=IST), 100)

    result = options_historical_validation.validate_historical_option_expiries(
        "NIFTY", EXPIRY, min_samples=1
    )

    assert result["status"] == "unavailable"
    assert "expiry_spot_observation" not in result["expiries"][0]


@pytest.mark.parametrize("kwargs", [
    {"max_entry_snapshots": 0},
    {"max_entry_snapshots": 5001},
    {"min_samples": 0},
])
def test_invalid_validation_limits_are_rejected(kwargs):
    with pytest.raises(ValueError):
        options_historical_validation.validate_historical_option_expiries("NIFTY", **kwargs)


def test_historical_validation_route_calls_service_and_keeps_execution_disabled(monkeypatch):
    from app.market_data import options_historical_validation as service
    from app.routes import options_contracts

    expected = {"status": "insufficient_history", "paper_trading": True,
                "live_execution_enabled": False, "execution_enabled": False}
    monkeypatch.setattr(service, "validate_historical_option_expiries",
                        lambda underlying, expiry, **kwargs: expected)

    result = options_contracts.historical_options_strategy_validation("NIFTY", EXPIRY, 100, 3)

    assert result is expected
