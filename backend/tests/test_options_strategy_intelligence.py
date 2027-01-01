from datetime import datetime, timezone

import pytest

from app.market_data.options_strategy_intelligence import (
    compare_expiry_strategy_results,
    evaluate_options_strategy,
)
from app.strategy_engines.core import EngineSignal, EngineType


def _signal(score=65, quality=0.8, confidence=0.5):
    return EngineSignal(EngineType.OPTIONS, score, confidence, quality)


def _engine_input(*, fresh=True, iv_rank=40, side="CE"):
    candidate = {
        "instrument_key": f"NFO:NIFTY27012925000{side}",
        "option_type": side,
        "strike": 25000,
        "expiry": "2027-01-29",
        "midpoint": 180.0,
        "spread_pct": 0.5,
        "absolute_delta": 0.52,
        "iv": 0.24,
        "open_interest": 100000,
        "volume": 25000,
        "breakeven_at_expiry_before_costs_per_unit": 25180.0 if side == "CE" else 24820.0,
        "greeks_per_unit": {"theta_per_day": -4.2},
    }
    return {
        "underlying": "NIFTY",
        "expiry": "2027-01-29",
        "spot": 25000,
        "chain_fresh": fresh,
        "iv_rank": iv_rank,
        "contract_screening": {
            "status": "ok",
            "call_candidates": [candidate] if side == "CE" else [],
            "put_candidates": [candidate] if side == "PE" else [],
        },
    }


def test_bullish_signal_ranks_only_call_candidates_and_keeps_defined_risk():
    result = evaluate_options_strategy(_engine_input(side="CE"), _signal())

    assert result["status"] == "shortlist"
    assert result["direction"] == "BULLISH"
    assert result["selected_option_side"] == "CE"
    assert len(result["candidates"]) == 1
    candidate = result["candidates"][0]
    assert candidate["maximum_premium_risk_per_unit_before_costs"] == 180
    assert candidate["lot_level_risk"] is None
    assert candidate["score"] > 0
    assert result["execution_enabled"] is False


def test_bearish_signal_ranks_only_put_candidates():
    result = evaluate_options_strategy(_engine_input(side="PE"), _signal(score=-55))

    assert result["status"] == "shortlist"
    assert result["direction"] == "BEARISH"
    assert result["selected_option_side"] == "PE"


def test_weak_direction_is_hold_not_forced_into_a_contract():
    result = evaluate_options_strategy(_engine_input(), _signal(score=12))

    assert result["status"] == "no_candidate"
    assert result["direction"] == "HOLD"
    assert result["candidates"] == []


def test_stale_chain_or_low_quality_blocks_contract_shortlist():
    stale = evaluate_options_strategy(_engine_input(fresh=False), _signal())
    low_quality = evaluate_options_strategy(_engine_input(), _signal(quality=0.1))

    assert stale["status"] == "blocked"
    assert low_quality["status"] == "blocked"


def test_missing_iv_rank_renormalizes_weights_without_fabricating_iv_context():
    result = evaluate_options_strategy(_engine_input(iv_rank=None), _signal())

    candidate = result["candidates"][0]
    assert "historical_iv_suitability" not in candidate["score_components"]
    assert sum(candidate["score_weights"].values()) == pytest.approx(1.0)


def test_expiry_comparison_ranks_candidates_but_discloses_cross_expiry_limitations():
    first = evaluate_options_strategy(_engine_input(), _signal())
    later_input = _engine_input()
    later_input["expiry"] = "2027-02-05"
    later_input["contract_screening"]["call_candidates"][0]["expiry"] = "2027-02-05"
    second = evaluate_options_strategy(later_input, _signal(score=50))
    comparison = compare_expiry_strategy_results([first, second])

    assert comparison["expiries_evaluated"] == 2
    assert len(comparison["candidates"]) == 2
    assert "not expected returns" in comparison["comparison_warning"]


@pytest.mark.parametrize("kwargs", [
    {"max_spread_pct": 0},
    {"limit": 0},
])
def test_invalid_strategy_thresholds_are_rejected(kwargs):
    with pytest.raises(ValueError):
        evaluate_options_strategy(_engine_input(), _signal(), **kwargs)



def test_multi_expiry_route_returns_research_shortlist_and_never_enables_execution(monkeypatch):
    from app.market_data import option_snapshots, options_strategy
    from app.routes.options_contracts import compare_option_strategies
    from app.strategy_engines.options import OptionsEngine

    engine_input = _engine_input()
    monkeypatch.setattr(option_snapshots, "list_stored_option_expiries",
                        lambda underlying, limit: ["2027-01-29", "2027-02-05"])
    monkeypatch.setattr(option_snapshots, "latest_option_chain_with_oi_changes",
                        lambda underlying, expiry, max_gap_seconds: {"expiry": expiry})
    monkeypatch.setattr(options_strategy, "build_options_engine_input",
                        lambda snapshot, max_age_seconds: {
                            **engine_input, "expiry": snapshot["expiry"],
                            "contract_screening": {
                                **engine_input["contract_screening"],
                                "call_candidates": [{
                                    **engine_input["contract_screening"]["call_candidates"][0],
                                    "expiry": snapshot["expiry"],
                                }],
                            },
                        })
    monkeypatch.setattr(OptionsEngine, "analyze", lambda self, data: _signal())

    result = compare_option_strategies("NIFTY", 6, 900, 120, 2.0, 20.0, 10)

    assert result["status"] == "shortlist"
    assert len(result["expiry_results"]) == 2
    assert len(result["comparison"]["candidates"]) == 2
    assert result["paper_trading"] is True
    assert result["live_execution_enabled"] is False
    assert result["execution_enabled"] is False


def test_expiry_aware_candidate_exposes_theta_breakeven_and_scenario_risk():
    data = _engine_input()
    candidate = data["contract_screening"]["call_candidates"][0]
    candidate["greeks_per_unit"]["vega_per_vol_point"] = 2.0

    result = evaluate_options_strategy(data, _signal())

    assert result["status"] == "shortlist"
    selected = result["candidates"][0]
    risk = selected["expiry_aware_risk"]
    assert risk["time_to_expiry_days"] > 0
    assert risk["breakeven_at_expiry"] == 25180
    assert risk["breakeven_move_pct_from_spot"] == pytest.approx(0.72)
    assert risk["theta_burn_pct_of_premium"] == pytest.approx(4.6667, abs=0.001)
    assert risk["vega_pnl_for_5_vol_point_contraction_per_unit"] == -10.0
    assert risk["scenario"]["type"] == "expiry_intrinsic_value_sensitivity_not_forecast"
    assert selected["risk_adjusted_score"] <= selected["score"]


def test_unfavourable_theta_burden_rejects_contract():
    data = _engine_input()
    data["contract_screening"]["call_candidates"][0]["greeks_per_unit"]["theta_per_day"] = -30.0

    result = evaluate_options_strategy(data, _signal())

    assert result["status"] == "no_candidate"
    assert result["rejected_counts"]["theta_decay_burden_above_limit"] == 1


def test_extreme_historical_iv_rank_rejects_long_option_candidate():
    result = evaluate_options_strategy(_engine_input(iv_rank=90), _signal())

    assert result["status"] == "no_candidate"
    assert result["rejected_counts"]["historical_iv_rank_above_limit"] == 1


def test_weak_expiry_scenario_reward_risk_rejects_candidate():
    result = evaluate_options_strategy(
        _engine_input(), _signal(), scenario_move_pct=0.1,
        min_scenario_reward_risk=0.25,
    )

    assert result["status"] == "no_candidate"
    assert result["rejected_counts"]["expiry_scenario_reward_risk_below_limit"] == 1


def test_expired_contract_is_rejected_even_when_snapshot_gate_is_fresh():
    data = _engine_input()
    data["expiry"] = "2026-12-31"
    data["contract_screening"]["call_candidates"][0]["expiry"] = "2026-12-31"

    result = evaluate_options_strategy(data, _signal())

    assert result["status"] == "no_candidate"
    assert result["rejected_counts"]["expired_or_non_positive_time_to_expiry"] == 1


@pytest.mark.parametrize("kwargs", [
    {"theta_horizon_days": 0},
    {"max_theta_burn_pct": 101},
    {"max_iv_rank": 0},
    {"scenario_move_pct": 26},
    {"min_scenario_reward_risk": 21},
])
def test_invalid_expiry_risk_controls_are_rejected(kwargs):
    with pytest.raises(ValueError):
        evaluate_options_strategy(_engine_input(), _signal(), **kwargs)
