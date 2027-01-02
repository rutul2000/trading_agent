import pytest
from app.strategy_engines.portfolio_risk import assess_portfolio_risk


def inputs():
    holdings=[
        {"symbol":"AAA","side":"LONG","instrument_type":"EQUITY","notional":100000,"average_daily_turnover":5000000},
        {"symbol":"BBB","side":"SHORT","instrument_type":"FUTURE","notional":50000,"average_daily_turnover":2000000,"margin_required":18000},
    ]
    returns={"AAA":[0.001*(i%5-2) for i in range(30)],
             "BBB":[0.0015*(i%5-2) for i in range(30)]}
    curve=[100000,101000,99000,102000,100500]
    stress={"selloff":{"AAA":-5.0,"BBB":-8.0},"recovery":{"AAA":3.0,"BBB":4.0}}
    return holdings,returns,curve,stress


def test_calculates_core_metrics_and_is_paper_only():
    h,r,c,s=inputs()
    out=assess_portfolio_risk(h,capital=200000,returns_by_symbol=r,equity_curve=c,stress_scenarios=s)
    assert out["metrics"]["annualized_portfolio_volatility_pct"]>=0
    assert out["metrics"]["maximum_drawdown_pct"]>0
    assert out["metrics"]["total_derivatives_margin_required"]==18000
    assert len(out["covariance_matrix_daily"])==2
    assert out["paper_trading"] is True and out["live_execution_enabled"] is False
    assert out["execution_allowed"] is False


def test_stress_loss_breach_blocks_research_gate():
    h,r,c,s=inputs(); s["crash"]={"AAA":-20.0,"BBB":-25.0}
    out=assess_portfolio_risk(h,capital=200000,returns_by_symbol=r,equity_curve=c,
                              stress_scenarios=s,max_stress_loss_pct=5)
    assert not out["research_risk_passed"]
    assert "stress_loss" in out["breached_controls"]


def test_liquidity_and_margin_caps_are_enforced():
    h,r,c,s=inputs(); h[0]["average_daily_turnover"]=100000
    out=assess_portfolio_risk(h,capital=200000,returns_by_symbol=r,equity_curve=c,
                              stress_scenarios=s,max_liquidation_days=1,
                              max_margin_utilization_pct=5)
    assert not out["checks"]["liquidity"]
    assert not out["checks"]["derivatives_margin"]


def test_short_position_offsets_adverse_market_stress():
    h=[{"symbol":"AAA","side":"SHORT","instrument_type":"EQUITY",
        "notional":100000,"average_daily_turnover":1000000}]
    out=assess_portfolio_risk(h,capital=100000,
        returns_by_symbol={"AAA":[0.001*(i%3-1) for i in range(25)]},
        equity_curve=[100000,99000],stress_scenarios={"down":{"AAA":-10.0}})
    assert out["stress_scenarios"][0]["pnl"]==10000
    assert out["metrics"]["worst_stress_loss_pct"]<0


def test_requires_complete_returns_for_each_holding():
    h,r,c,s=inputs()
    with pytest.raises(ValueError,match="exactly match holdings"):
        assess_portfolio_risk(h,capital=200000,returns_by_symbol={"AAA":r["AAA"]},
                              equity_curve=c,stress_scenarios=s)


def test_requires_equal_length_aligned_returns():
    h,r,c,s=inputs(); r["BBB"]=r["BBB"][:-1]
    with pytest.raises(ValueError,match="identical aligned"):
        assess_portfolio_risk(h,capital=200000,returns_by_symbol=r,equity_curve=c,stress_scenarios=s)


def test_derivatives_require_margin_and_stress_scenario_coverage():
    h,r,c,s=inputs(); del h[1]["margin_required"]
    with pytest.raises(ValueError,match="margin_required"):
        assess_portfolio_risk(h,capital=200000,returns_by_symbol=r,equity_curve=c,stress_scenarios=s)
    h,r,c,s=inputs(); del s["selloff"]["BBB"]
    with pytest.raises(ValueError,match="exactly every holding"):
        assess_portfolio_risk(h,capital=200000,returns_by_symbol=r,equity_curve=c,stress_scenarios=s)


def test_rejects_nonfinite_returns():
    h,r,c,s=inputs(); r["AAA"][0]=float("nan")
    with pytest.raises(ValueError,match="finite numeric"):
        assess_portfolio_risk(h,capital=200000,returns_by_symbol=r,equity_curve=c,stress_scenarios=s)
