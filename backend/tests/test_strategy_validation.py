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
        stt_sell_rate=0.00025, exchange_transaction_rate=0.0003, stt_buy_rate=0,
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
    assert result["charges"]["stt"] == pytest.approx(0.1)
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


from app.strategy_engines.market_costs import get_nse_cost_schedule
from app.strategy_engines.execution_simulation import simulate_next_bar_fills


@pytest.mark.parametrize(("product", "stt_buy", "stt_sell", "stamp", "exchange"), [
    ("equity_delivery", 0.001, 0.001, 0.00015, 0.0000307),
    ("equity_intraday", 0.0, 0.00025, 0.00003, 0.0000307),
    ("equity_futures", 0.0, 0.0005, 0.00002, 0.0000183),
    ("equity_options", 0.0, 0.0015, 0.00003, 0.0003553),
])
def test_nse_registry_resolves_product_specific_rates(product, stt_buy, stt_sell, stamp, exchange):
    result = get_nse_cost_schedule(product, as_of="2027-01-01")
    schedule = result["schedule"]
    assert schedule["stt_buy_rate"] == stt_buy
    assert schedule["stt_sell_rate"] == stt_sell
    assert schedule["stamp_buy_rate"] == stamp
    assert schedule["exchange_transaction_rate"] == exchange
    assert result["effective_from"] == "2026-04-01"
    assert result["sources"]["stt"].startswith("https://www.nseindia.com/")


def test_nse_registry_rejects_unsupported_product_and_unverified_earlier_date():
    with pytest.raises(ValueError, match="unsupported"):
        get_nse_cost_schedule("currency_options", as_of="2027-01-01")
    with pytest.raises(ValueError, match="no complete verified"):
        get_nse_cost_schedule("equity_delivery", as_of="2026-03-31")


def test_delivery_schedule_applies_stt_on_both_legs():
    registered = get_nse_cost_schedule("equity_delivery", as_of="2027-01-01")
    schedule = IndianMarketCostSchedule(**registered["schedule"])
    result = estimate_round_trip_cost(
        side="BUY", quantity=10, entry_price=100, exit_price=110, schedule=schedule,
    )
    assert result["charges"]["stt"] == pytest.approx(2.1)


def _bar(timestamp, open_, high, low, close, volume):
    return {"timestamp": timestamp, "open": open_, "high": high, "low": low,
            "close": close, "volume": volume}


def test_market_order_fills_only_on_next_bar_with_adverse_slippage():
    bars = [
        _bar("2026-01-01T09:15:00+05:30", 100, 102, 99, 101, 1000),
        _bar("2026-01-01T09:20:00+05:30", 103, 104, 102, 103, 1000),
    ]
    result = simulate_next_bar_fills(bars, [{
        "order_id": "m1", "submitted_at": "2026-01-01T09:15:00+05:30",
        "side": "BUY", "quantity": 10, "order_type": "MARKET",
    }], max_participation_rate=0.05, adverse_slippage_bps=10)
    assert result["fills"][0]["timestamp"] == bars[1]["timestamp"]
    assert result["fills"][0]["price"] == pytest.approx(103.103)
    assert result["orders"][0]["status"] == "FILLED"


def test_stop_market_gap_fills_at_worse_open_and_partial_volume_cap():
    bars = [
        _bar("2026-01-01T09:15:00+05:30", 100, 101, 99, 100, 100),
        _bar("2026-01-01T09:20:00+05:30", 106, 108, 105, 107, 20),
        _bar("2026-01-01T09:25:00+05:30", 107, 109, 106, 108, 20),
    ]
    result = simulate_next_bar_fills(bars, [{
        "order_id": "s1", "submitted_at": "2026-01-01T09:15:00+05:30",
        "side": "BUY", "quantity": 3, "order_type": "STOP_MARKET",
        "stop_price": 104, "max_wait_bars": 2,
    }], max_participation_rate=0.05, adverse_slippage_bps=0)
    assert [f["quantity"] for f in result["fills"]] == [1, 1]
    assert [f["price"] for f in result["fills"]] == [106, 107]
    assert result["orders"][0]["unfilled_quantity"] == 1
    assert result["orders"][0]["status"] == "EXPIRED"


def test_simulator_rejects_naive_or_nonchronological_bars():
    with pytest.raises(ValueError):
        simulate_next_bar_fills([
            _bar("2026-01-01T09:15:00", 100, 101, 99, 100, 100),
        ], [{"order_id": "m", "submitted_at": "2026-01-01T09:14:00+05:30",
             "side": "BUY", "quantity": 1}])


def test_nse_registry_refuses_dates_after_verification_horizon():
    with pytest.raises(ValueError, match="not verified beyond"):
        get_nse_cost_schedule("equity_delivery", as_of="2027-01-02")
