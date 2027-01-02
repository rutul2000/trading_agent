"""Fail-closed, research-only portfolio risk assessment."""
from __future__ import annotations
from math import isfinite, sqrt
from typing import Any


def _finite(value: Any, field: str, *, minimum: float | None = None,
            maximum: float | None = None, positive: bool = False) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be finite numeric data")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be finite numeric data") from exc
    if not isfinite(number):
        raise ValueError(f"{field} must be finite numeric data")
    if positive and number <= 0:
        raise ValueError(f"{field} must be greater than zero")
    if minimum is not None and number < minimum:
        raise ValueError(f"{field} must be at least {minimum}")
    if maximum is not None and number > maximum:
        raise ValueError(f"{field} must be at most {maximum}")
    return number


def _cov(left: list[float], right: list[float]) -> float:
    n = len(left)
    ml, mr = sum(left) / n, sum(right) / n
    return sum((a-ml)*(b-mr) for a,b in zip(left,right))/(n-1)


def assess_portfolio_risk(
    holdings: list[dict[str, Any]], *, capital: float,
    returns_by_symbol: dict[str, list[float]], equity_curve: list[float],
    stress_scenarios: dict[str, dict[str, float]],
    max_annual_volatility_pct: float = 25.0,
    max_drawdown_pct: float = 10.0,
    max_stress_loss_pct: float = 5.0,
    max_liquidation_days: float = 3.0,
    max_margin_utilization_pct: float = 70.0,
    max_participation_rate: float = 0.05,
    periods_per_year: int = 252,
) -> dict[str, Any]:
    """Compute covariance, drawdown, stress, turnover-liquidity and margin diagnostics.

    Returns must be synchronized simple daily returns (>=20 observations).
    Stress shocks are percentage price moves. Derivative margin and ADV are
    caller supplied. A passing result is not permission to execute.
    """
    cap = _finite(capital, "capital", positive=True)
    limits = {
        "max_annual_volatility_pct": _finite(max_annual_volatility_pct,"max_annual_volatility_pct",minimum=0),
        "max_drawdown_pct": _finite(max_drawdown_pct,"max_drawdown_pct",minimum=0,maximum=100),
        "max_stress_loss_pct": _finite(max_stress_loss_pct,"max_stress_loss_pct",minimum=0,maximum=100),
        "max_liquidation_days": _finite(max_liquidation_days,"max_liquidation_days",positive=True),
        "max_margin_utilization_pct": _finite(max_margin_utilization_pct,"max_margin_utilization_pct",minimum=0,maximum=100),
        "max_participation_rate": _finite(max_participation_rate,"max_participation_rate",minimum=0.000001,maximum=0.25),
    }
    if isinstance(periods_per_year,bool) or not isinstance(periods_per_year,int) or not 1<=periods_per_year<=10000:
        raise ValueError("periods_per_year must be an integer between 1 and 10000")
    if not isinstance(holdings,list) or not holdings or len(holdings)>100:
        raise ValueError("holdings must contain between 1 and 100 positions")
    if not isinstance(returns_by_symbol,dict):
        raise ValueError("returns_by_symbol must map symbols to aligned returns")
    if not isinstance(equity_curve,list) or len(equity_curve)<2:
        raise ValueError("equity_curve must contain at least two positive observations")
    if not isinstance(stress_scenarios,dict) or not stress_scenarios:
        raise ValueError("at least one stress scenario is required")

    rows=[]; seen=set()
    for raw in holdings:
        if not isinstance(raw,dict): raise ValueError("each holding must be an object")
        symbol=str(raw.get("symbol","")).strip().upper()
        side=str(raw.get("side","")).strip().upper()
        kind=str(raw.get("instrument_type","")).strip().upper()
        if not symbol or len(symbol)>80 or symbol in seen:
            raise ValueError("holding symbols must be unique, non-empty and at most 80 characters")
        if side not in {"LONG","SHORT"}: raise ValueError(f"{symbol}.side must be LONG or SHORT")
        if kind not in {"EQUITY","FUTURE","OPTION"}:
            raise ValueError(f"{symbol}.instrument_type must be EQUITY, FUTURE or OPTION")
        notional=_finite(raw.get("notional"),f"{symbol}.notional",positive=True)
        adv=_finite(raw.get("average_daily_turnover"),f"{symbol}.average_daily_turnover",positive=True)
        mr=raw.get("margin_required")
        margin=_finite(mr if mr is not None and kind=="EQUITY" else mr,
                        f"{symbol}.margin_required",minimum=0,positive=kind!="EQUITY")
        if kind=="EQUITY" and mr is None: margin=0.0
        seen.add(symbol)
        rows.append({"symbol":symbol,"side":side,"instrument_type":kind,
                     "notional":notional,"adv":adv,"margin":margin})
    if set(returns_by_symbol)!=seen:
        raise ValueError(f"returns_by_symbol must exactly match holdings; missing={sorted(seen-set(returns_by_symbol))}, extra={sorted(set(returns_by_symbol)-seen)}")
    returns={}; lengths=set()
    for symbol in sorted(seen):
        values=returns_by_symbol[symbol]
        if not isinstance(values,list) or len(values)<20:
            raise ValueError(f"{symbol} requires at least 20 aligned daily returns")
        series=[_finite(v,f"{symbol}.return[{i}]",minimum=-1) for i,v in enumerate(values)]
        if any(v<=-1 for v in series): raise ValueError(f"{symbol} returns must be greater than -100%")
        returns[symbol]=series; lengths.add(len(series))
    if len(lengths)!=1: raise ValueError("all return series must have identical aligned observation counts")

    symbols=sorted(seen)
    weights={r["symbol"]:(1 if r["side"]=="LONG" else -1)*r["notional"]/cap for r in rows}
    cov={(a,b):_cov(returns[a],returns[b]) for a in symbols for b in symbols}
    variance=sum(weights[a]*weights[b]*cov[(a,b)] for a in symbols for b in symbols)
    if variance < -1e-12: raise ValueError("computed portfolio variance is materially negative")
    daily=sqrt(max(0,variance)); annual=daily*sqrt(periods_per_year)*100
    marginal={}
    for s in symbols:
        part=weights[s]*sum(weights[o]*cov[(s,o)] for o in symbols)
        marginal[s]=part/variance if variance>1e-18 else 0.0

    curve=[_finite(v,f"equity_curve[{i}]",positive=True) for i,v in enumerate(equity_curve)]
    peak=curve[0]; maxdd=0.0
    for value in curve:
        peak=max(peak,value); maxdd=max(maxdd,(peak-value)/peak*100)
    currentdd=(max(curve)-curve[-1])/max(curve)*100

    scenarios=[]
    for name,shocks in sorted(stress_scenarios.items()):
        if not isinstance(name,str) or not name.strip() or not isinstance(shocks,dict):
            raise ValueError("stress_scenarios must map names to symbol shock objects")
        if set(shocks)!=seen: raise ValueError(f"stress scenario {name} must contain exactly every holding symbol")
        pnl=0.0
        for row in rows:
            shock=_finite(shocks[row["symbol"]],f"{name}.{row['symbol']}",minimum=-100,maximum=100)
            pnl+=(1 if row["side"]=="LONG" else -1)*row["notional"]*shock/100
        loss=-pnl/cap*100
        scenarios.append({"scenario":name,"pnl":round(pnl,2),"loss_pct_of_capital":round(loss,6),
                          "breaches_limit":loss>limits["max_stress_loss_pct"]})

    liquidity=[{"symbol":r["symbol"],"average_daily_turnover":round(r["adv"],2),
                "participation_rate":limits["max_participation_rate"],
                "estimated_liquidation_days":round(r["notional"]/(r["adv"]*limits["max_participation_rate"]),6)}
               for r in rows]
    worst_days=max(x["estimated_liquidation_days"] for x in liquidity)
    margin=sum(r["margin"] for r in rows); margin_pct=margin/cap*100
    gross=sum(r["notional"] for r in rows)
    net=sum((1 if r["side"]=="LONG" else -1)*r["notional"] for r in rows)
    worst_stress=max(x["loss_pct_of_capital"] for x in scenarios)
    checks={
        "annualized_volatility":annual<=limits["max_annual_volatility_pct"],
        "maximum_drawdown":maxdd<=limits["max_drawdown_pct"],
        "stress_loss":worst_stress<=limits["max_stress_loss_pct"],
        "liquidity":worst_days<=limits["max_liquidation_days"],
        "derivatives_margin":margin_pct<=limits["max_margin_utilization_pct"],
    }
    matrix=[{"symbol":a,**{b:round(cov[(a,b)],12) for b in symbols}} for a in symbols]
    return {
        "assessment_method":"caller_supplied_covariance_drawdown_stress_liquidity_margin_v1",
        "research_risk_passed":all(checks.values()),
        "breached_controls":[k for k,v in checks.items() if not v],"checks":checks,
        "metrics":{"capital":round(cap,2),"gross_notional":round(gross,2),"net_notional":round(net,2),
                   "gross_exposure_pct":round(gross/cap*100,6),"net_exposure_pct":round(net/cap*100,6),
                   "daily_portfolio_volatility_pct":round(daily*100,6),
                   "annualized_portfolio_volatility_pct":round(annual,6),
                   "maximum_drawdown_pct":round(maxdd,6),"current_drawdown_pct":round(currentdd,6),
                   "worst_stress_loss_pct":round(worst_stress,6),
                   "total_derivatives_margin_required":round(margin,2),
                   "margin_utilization_pct":round(margin_pct,6),
                   "return_observations":next(iter(lengths)),"periods_per_year":periods_per_year},
        "covariance_matrix_daily":matrix,
        "marginal_variance_contribution":{k:round(v,8) for k,v in marginal.items()},
        "stress_scenarios":scenarios,"liquidity":liquidity,"limits":limits,
        "input_contract":{"returns_are_caller_supplied":True,"returns_must_be_synchronized_and_same_horizon":True,
                          "equity_curve_is_caller_supplied":True,"stress_shocks_are_percent_price_moves":True,
                          "liquidity_is_caller_supplied_turnover":True,"derivatives_margin_is_caller_supplied":True},
        "limitations":[
            "Return timestamps are not verified; callers must align observations and use a common horizon.",
            "Covariance is historical and may understate tail dependence or regime shifts.",
            "Stress scenarios are deterministic caller-defined shocks, not probabilistic forecasts.",
            "Liquidity uses average daily turnover and a fixed participation cap, not executable depth or impact.",
            "Derivative margin is caller-supplied and not verified against broker/exchange margin files.",
            "Drawdown uses the supplied equity curve and is not independently reconciled.",
            "A passed research gate is not investment advice or permission to execute trades."
        ],
        "paper_trading":True,"live_execution_enabled":False,"execution_allowed":False
    }
