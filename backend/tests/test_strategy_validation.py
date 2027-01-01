from datetime import datetime, timedelta, timezone

import pytest

from app.strategy_engines.validation import (
    IndianMarketCostSchedule,
    chronological_walk_forward_splits,
    estimate_round_trip_cost,
)


def observations(count):
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return [{"timestamp": (start + timedelta(days=i)).isoformat(), "value": i} for i in range(count)]


def test_expanding_walk_forward_respects_gap_and_order():
    result = chronological_walk_forward_splits(
        observations(14), train_size=6, test_size=3, step_size=3, gap=2,
    )
    assert result["split_count"] == 2
    first, second = result["splits"]
    assert first["train_end_index_exclusive"] == 6
    assert first["test_start_index"] == 8
    assert first["test_end_index_exclusive"] == 11
    assert second["train_observations"] == 9
    assert result["integrity"]["shuffled"] is False


def test_rolling_walk_forward_keeps_fixed_train_window():
    result = chronological_walk_forward_splits(
        observations(15), train_size=5, test_size=2, step_size=2, expanding=False,
    )
    assert result["splits"][0]["train_observations"] == 5
    assert result["splits"][1]["train_observations"] == 5
    assert result["splits"][1]["train_start_index"] == 2


@pytest.mark.parametrize("rows", [
    [{"timestamp": "2026-01-02T00:00:00+00:00"}, {"timestamp": "2026-01-01T00:00:00+00:00"}],
    [{"timestamp": "2026-01-01T00:00:00+00:00"}, {"timestamp": "2026-01-01T00:00:00+00:00"}],
    [{"timestamp": "2026-01-01T00:00:00"}],
])
def test_walk_forward_rejects_bad_timestamps(rows):
    with pytest.raises(ValueError):
        chronological_walk_forward_splits(rows, train_size=2, test_size=1)


def test_walk_forward_rejects_insufficient_history():
    with pytest.raises(ValueError, match="insufficient"):
        chronological_walk_forward_splits(observations(5), train_size=4, test_size=2)


def sample_schedule(**overrides):
    values = dict(
        brokerage_per_order=20, brokerage_cap_per_order=20,
        stt_sell_rate=0.00025, exchange_transaction_rate=0.0003,
        sebi_turnover_rate=0.000001, gst_rate=0.18, stamp_buy_rate=0.00003,
        slippage_rate_per_side=0.0005, dp_charge_per_sell_order=0,
        schedule_name="test-only", effective_from="2026-01-01",
        source_reference="fixture",
    )
    values.update(overrides)
    return IndianMarketCostSchedule(**values)


def test_round_trip_cost_long_applies_stt_to_sell_and_stamp_to_buy():
    result = estimate_round_trip_cost(
        side="BUY", quantity=10, entry_price=100, exit_price=110,
        schedule=sample_schedule(),
    )
    assert result["gross_pnl"] == 100
    assert result["charges"]["stt"] == pytest.approx(0.275)
    assert result["charges"]["stamp_duty"] == pytest.approx(0.03)
    assert result["net_pnl"] < result["gross_pnl"]
    assert result["cost_schedule"]["rates_are_caller_supplied"] is True


def test_round_trip_cost_short_reverses_buy_and_sell_turnover():
    result = estimate_round_trip_cost(
        side="SELL", quantity=2, entry_price=200, exit_price=190,
        schedule=sample_schedule(),
    )
    assert result["gross_pnl"] == 20
    assert result["charges"]["stt"] == pytest.approx(0.095)
    assert result["charges"]["stamp_duty"] == pytest.approx(0.0114)


@pytest.mark.parametrize("kwargs", [
    {"side": "HOLD", "quantity": 1, "entry_price": 10, "exit_price": 11},
    {"side": "BUY", "quantity": 0, "entry_price": 10, "exit_price": 11},
    {"side": "BUY", "quantity": 1, "entry_price": 0, "exit_price": 11},
])
def test_round_trip_cost_rejects_invalid_trade(kwargs):
    with pytest.raises(ValueError):
        estimate_round_trip_cost(**kwargs, schedule=sample_schedule())


def test_cost_schedule_rejects_invalid_rates():
    with pytest.raises(ValueError):
        sample_schedule(stt_sell_rate=-0.01)


def test_brokerage_is_capped_per_order():
    schedule = sample_schedule(brokerage_per_order=50, brokerage_cap_per_order=20)
    result = estimate_round_trip_cost(
        side="BUY", quantity=1, entry_price=100, exit_price=105, schedule=schedule,
    )
    assert result["charges"]["brokerage"] == 40
