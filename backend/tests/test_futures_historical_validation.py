from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.market_data.futures_historical_validation import validate_futures_history

IST = ZoneInfo("Asia/Kolkata")


def _stamp(day: int, hour: int = 10, minute: int = 0):
    return datetime(2027, 1, day, hour, minute, tzinfo=IST)


def _provenance(key: str, stamp: datetime, *, provider="kite_cli", source="futures_quote"):
    return {
        "provider": provider,
        "source": source,
        "instrument_key": key,
        "exchange": "NSE" if key.startswith("NSE:") else "NFO",
        "observed_at": stamp.isoformat(),
        "received_at": stamp.isoformat(),
        "data_status": "historical",
        "verified": True,
    }


def _snapshot(stamp, spot_price, near_price, near_oi, far_price, far_oi, *,
              near_lot=65, far_lot=65, source="futures_quote"):
    spot = {
        "symbol": "NIFTY",
        "last_value": spot_price,
        "provenance": _provenance("NSE:NIFTY", stamp, source=source),
    }
    near_key, far_key = "NFO:NIFTY:JAN:1", "NFO:NIFTY:FEB:1"
    contracts = [
        {
            "underlying": "NIFTY",
            "expiry": date(2027, 1, 28).isoformat(),
            "instrument_key": near_key,
            "lot_size": near_lot,
            "last_price": near_price,
            "open_interest": near_oi,
            "oi_change": None,
            "price_change": None,
            "volume": 1000,
            "provenance": _provenance(near_key, stamp, source=source),
        },
        {
            "underlying": "NIFTY",
            "expiry": date(2027, 2, 25).isoformat(),
            "instrument_key": far_key,
            "lot_size": far_lot,
            "last_price": far_price,
            "open_interest": far_oi,
            "oi_change": None,
            "price_change": None,
            "volume": 1200,
            "provenance": _provenance(far_key, stamp, source=source),
        },
    ]
    return {"spot": spot, "contracts": contracts}


def test_historical_futures_validation_computes_price_oi_basis_and_rollover_proxy():
    history = [
        _snapshot(_stamp(15), 25000, 25050, 1000, 25100, 400),
        _snapshot(_stamp(16), 25050, 25100, 600, 25150, 800),
        _snapshot(_stamp(28, 15, 0), 25200, 25201, 500, 25250, 900),
    ]

    # This deliberately spans 13 calendar days; opt into a wider observation window.
    result = validate_futures_history(
        history, min_abs_change_pct=0.01, max_snapshot_gap_seconds=14 * 24 * 60 * 60
    )

    assert result["status"] == "ok"
    assert result["snapshot_count"] == 3
    second_near = result["snapshots"][1]["contracts"][0]
    assert second_near["price_change_pct_since_prior_snapshot"] == pytest.approx(
        (25100 - 25050) / 25050 * 100
    )
    assert second_near["oi_change_pct_since_prior_snapshot"] == pytest.approx(-40)
    assert second_near["buildup_classification"] == "short_covering"
    rollover = result["rollover_observations"][0]
    assert rollover["rollover_proxy_detected"] is True
    assert rollover["matched_oi_transfer_proxy_units"] == 26000
    expiry = result["expiry_session_basis_observations"]
    # Only the near-month contract expires on this observation date; the far month does not.
    assert len(expiry) == 1
    assert expiry[0]["within_convergence_threshold"] is True
    assert "not official settlement" in expiry[0]["interpretation"]
    assert result["live_execution_enabled"] is False
    assert result["execution_enabled"] is False


def test_rollover_proxy_accounts_for_lot_size_changes():
    history = [
        _snapshot(_stamp(15), 25000, 25050, 100, 25100, 100, near_lot=65, far_lot=65),
        _snapshot(_stamp(16), 25000, 25050, 50, 25100, 150, near_lot=75, far_lot=65),
    ]
    result = validate_futures_history(history)
    # Near OI units: 6,500 -> 3,750 (reduction 2,750); far: 6,500 -> 9,750 (+3,250).
    assert result["rollover_observations"][0]["near_oi_change_underlying_units"] == -2750
    assert result["rollover_observations"][0]["far_oi_change_underlying_units"] == 3250
    assert result["rollover_observations"][0]["matched_oi_transfer_proxy_units"] == 2750


def test_expiry_observation_after_1530_is_not_used():
    history = [
        _snapshot(_stamp(27), 25000, 25010, 100, 25020, 50),
        _snapshot(_stamp(28, 15, 31), 25000, 25000, 90, 25010, 60),
    ]
    result = validate_futures_history(history, max_snapshot_gap_seconds=2 * 24 * 60 * 60)
    assert result["expiry_session_basis_observations"] == []


@pytest.mark.parametrize(
    "mutator, message",
    [
        (lambda h: h.reverse(), "strictly increasing"),
        (lambda h: h[1]["spot"]["provenance"].update({"source": "other_feed"}), "lineage changed"),
        (lambda h: h[1]["contracts"][0]["provenance"].update({"verified": False}), "unverified"),
    ],
)
def test_invalid_history_lineage_and_order_are_rejected(mutator, message):
    history = [
        _snapshot(_stamp(15), 25000, 25050, 100, 25100, 50),
        _snapshot(_stamp(16), 25010, 25060, 90, 25110, 60),
    ]
    mutator(history)
    with pytest.raises(ValueError, match=message):
        validate_futures_history(history)


def test_large_snapshot_gap_is_rejected():
    history = [
        _snapshot(_stamp(1), 25000, 25050, 100, 25100, 50),
        _snapshot(_stamp(16), 25010, 25060, 90, 25110, 60),
    ]
    with pytest.raises(ValueError, match="gap"):
        validate_futures_history(history)


def test_route_exposes_read_only_historical_validation():
    history = [
        _snapshot(_stamp(15), 25000, 25050, 100, 25100, 50),
        _snapshot(_stamp(16), 25010, 25060, 90, 25110, 60),
    ]
    response = TestClient(app).post("/api/futures/history/validate", json={"snapshots": history})
    assert response.status_code == 200
    assert response.json()["paper_trading"] is True
    assert response.json()["live_execution_enabled"] is False


def test_route_rejects_invalid_history_with_422():
    response = TestClient(app).post("/api/futures/history/validate", json={"snapshots": []})
    assert response.status_code == 422


def test_changed_instrument_key_is_not_treated_as_same_contract_or_rollover():
    history = [
        _snapshot(_stamp(15), 25000, 25050, 1000, 25100, 400),
        _snapshot(_stamp(16), 25050, 25100, 600, 25150, 800),
    ]
    history[1]["contracts"][0]["instrument_key"] = "NFO:NIFTY:JAN:REPLACED"
    history[1]["contracts"][0]["provenance"]["instrument_key"] = "NFO:NIFTY:JAN:REPLACED"

    result = validate_futures_history(history)

    assert result["snapshots"][1]["contracts"][0]["buildup_classification"] == "unclassified"
    assert result["rollover_observations"] == []
