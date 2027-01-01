from datetime import datetime, timedelta, timezone

import pytest

from app.market_data.options_strategy import build_options_engine_input


def _snapshot(*, age_seconds=30, verified=True, data_status="live"):
    received = datetime(2027, 1, 1, 6, 0, tzinfo=timezone.utc) - timedelta(seconds=age_seconds)
    contracts = []
    rows = [
        ("CE", 100, 200, 10.0, 9.0, 11.0, 20),
        ("CE", 100, 100, 20.0, 19.0, 21.0, 10),
        ("PE", 150, 250, 8.0, 7.0, 9.0, 30),
        ("PE", 50, 250, 5.0, 4.0, 6.0, 10),
    ]
    for index, (side, oi, volume, ltp, bid, ask, change) in enumerate(rows):
        contracts.append({
            "instrument_key": f"NFO:NIFTY270105{index}{side}",
            "option_type": side,
            "oi": oi,
            "volume": volume,
            "ltp": ltp,
            "bid": bid,
            "ask": ask,
            "oi_change": change,
            "comparison": {"comparable": True},
        })
    return {
        "snapshot_id": 12,
        "underlying": "NIFTY",
        "expiry": "2027-01-05",
        "spot": 25100,
        "received_at": (received).isoformat(),
        "verified": verified,
        "data_status": data_status,
        "contracts": contracts,
    }


def test_options_engine_input_derives_window_pcr_spread_and_full_oi_changes():
    now = datetime(2027, 1, 1, 6, 0, tzinfo=timezone.utc)
    result = build_options_engine_input(_snapshot(), now=now)

    assert result["chain_fresh"] is True
    assert result["pcr_oi"] == pytest.approx(1.0)
    assert result["pcr_volume"] == pytest.approx(500 / 300)
    assert result["call_oi_change_pct"] == pytest.approx(30 / 170 * 100)
    assert result["put_oi_change_pct"] == pytest.approx(40 / 160 * 100)
    assert result["median_spread_pct"] is not None
    assert result["pcr_scope"] == "displayed_strike_window"


def test_partial_oi_comparison_does_not_extrapolate_chain_wide_change():
    snapshot = _snapshot()
    snapshot["contracts"][0]["comparison"] = {"comparable": False}
    now = datetime(2027, 1, 1, 6, 0, 30, tzinfo=timezone.utc)

    result = build_options_engine_input(snapshot, now=now)

    assert result["call_oi_change_pct"] is None
    assert result["put_oi_change_pct"] is not None
    assert result["oi_change_coverage"]["call_comparable_contracts"] == 1


@pytest.mark.parametrize(
    "changes,expected",
    [
        ({"age_seconds": 121}, False),
        ({"verified": False}, False),
        ({"data_status": "historical"}, False),
    ],
)
def test_stale_or_unverified_chain_is_not_usable(changes, expected):
    now = datetime(2027, 1, 1, 6, 2, tzinfo=timezone.utc)
    result = build_options_engine_input(_snapshot(**changes), now=now, max_age_seconds=120)
    assert result["chain_fresh"] is expected


def test_iv_rank_and_contract_candidates_remain_unavailable_without_sources():
    now = datetime(2027, 1, 1, 6, 0, 30, tzinfo=timezone.utc)
    result = build_options_engine_input(_snapshot(), now=now)

    assert result["iv_rank"] is None
    assert result["contract_candidates"] == []
    assert any("historical IV series" in item for item in result["limitations"])


def test_builder_requires_timezone_aware_clock():
    with pytest.raises(ValueError, match="timezone-aware"):
        build_options_engine_input(_snapshot(), now=datetime(2027, 1, 1, 6, 0))


def test_latest_options_strategy_route_returns_directional_context_only(monkeypatch):
    from app.market_data import option_snapshots
    from app.routes.kite_cli import latest_options_strategy

    snapshot = _snapshot(age_seconds=0)
    snapshot["received_at"] = datetime.now(timezone.utc).isoformat()
    monkeypatch.setattr(
        option_snapshots, "latest_option_chain_with_oi_changes",
        lambda underlying, expiry, max_gap_seconds: snapshot,
    )

    result = latest_options_strategy("NIFTY", None, 900, 120)

    assert result["status"] == "directional_context_only"
    assert result["contract_recommendations_enabled"] is False
    assert result["engine"]["metrics"]["contract_candidates"] == []
    assert result["paper_trading"] is True
    assert result["live_execution_enabled"] is False


def test_latest_options_strategy_route_blocks_stale_snapshot(monkeypatch):
    from app.market_data import option_snapshots
    from app.routes.kite_cli import latest_options_strategy

    snapshot = _snapshot(age_seconds=300)
    monkeypatch.setattr(
        option_snapshots, "latest_option_chain_with_oi_changes",
        lambda underlying, expiry, max_gap_seconds: snapshot,
    )

    result = latest_options_strategy("NIFTY", None, 900, 120)

    assert result["status"] == "unusable_snapshot"
    assert result["engine"] is None



def test_options_engine_input_includes_screened_per_unit_candidates_without_enabling_recommendations(monkeypatch):
    from app.market_data.option_analytics import black_scholes_price
    from zoneinfo import ZoneInfo
    from app.market_data import historical_iv

    # This test targets contract-screening integration; historical IV persistence
    # has its own database-backed tests and must not depend on CI DB setup here.
    monkeypatch.setattr(historical_iv, "historical_atm_iv_context", lambda snapshot: {
        "status": "insufficient_history", "reason": "test_isolated_from_history_store",
        "current_atm_iv": None, "iv_rank": None, "iv_percentile": None,
        "history_observations": 0, "minimum_observations": 20,
    })
    now = datetime(2027, 1, 1, 10, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    t = 28 / 365
    contracts = []
    for side, suffix in (("CE", "C"), ("PE", "P")):
        midpoint = black_scholes_price(25000, 25000, t, 0.06, 0.25, side)
        contracts.append({
            "instrument_key": f"NFO:NIFTY2702925000{suffix}",
            "strike": 25000,
            "option_type": side,
            "oi": 100000,
            "volume": 25000,
            "ltp": midpoint,
            "bid": midpoint * 0.995,
            "ask": midpoint * 1.005,
            "comparison": {"comparable": False},
        })
    snapshot = {
        "snapshot_id": 123,
        "underlying": "NIFTY",
        "expiry": "2027-01-29",
        "spot": 25000,
        "provider": "zerodha_kite_cli",
        "source": "kite_cli_options_chain",
        "received_at": (now - timedelta(seconds=10)).isoformat(),
        "verified": True,
        "data_status": "live",
        "contracts": contracts,
    }

    result = build_options_engine_input(snapshot, now=now)

    assert len(result["contract_candidates"]) == 2
    assert result["contract_screening"]["status"] == "ok"
    assert {item["option_type"] for item in result["contract_candidates"]} == {"CE", "PE"}
    assert result["live_execution_enabled"] is False
