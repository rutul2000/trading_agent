from datetime import date, datetime, timedelta, timezone
import pytest
from app.market_data.contracts import DataProvenance, FuturesContractObservation, MarketIndexObservation
from app.market_data.futures_analytics import analyze_futures_curve
NOW=datetime(2026,12,31,5,0,tzinfo=timezone.utc)
def prov(key, age=0):
 t=NOW-timedelta(seconds=age)
 return DataProvenance(provider="test",source="snapshot",instrument_key=key,exchange="NFO",observed_at=t,received_at=t,data_status="live",verified=True)
def contract(exp,key,price,oi,oi_change,price_change,age=0):
 return FuturesContractObservation(underlying="NIFTY",expiry=exp,instrument_key=key,lot_size=65,last_price=price,open_interest=oi,oi_change=oi_change,price_change=price_change,volume=1000,provenance=prov(key,age))
def spot():
 return MarketIndexObservation(symbol="NIFTY",last_value=25000,provenance=prov("NSE:NIFTY"))
def test_basis_curve_rollover_proxy():
 near=contract(date(2027,1,5),"NFO:JAN",25050,100,10,50); far=contract(date(2027,2,2),"NFO:FEB",25100,50,5,25)
 r=analyze_futures_curve(spot(),[far,near],now=NOW)
 assert r["contracts"][0]["basis"]==50
 assert r["contracts"][0]["annualized_basis_pct"]>0
 assert r["near_far_calendar_spread"]==50
 assert r["far_expiry_oi_share_pct"]==pytest.approx(100/3)
 assert r["contracts"][0]["buildup_classification"]=="long_buildup"
 assert r["live_execution_enabled"] is False
def test_stale_contract_excluded():
 r=analyze_futures_curve(spot(),[contract(date(2027,1,5),"NFO:JAN",25050,100,10,50,age=600)],now=NOW)
 assert r["contracts"][0]["basis"] is None
 assert r["contracts"][0]["buildup_classification"]=="unclassified"
def test_mismatched_underlying_rejected():
 c=contract(date(2027,1,5),"NFO:X",25050,100,10,50).model_copy(update={"underlying":"BANKNIFTY"})
 with pytest.raises(ValueError,match="underlying"): analyze_futures_curve(spot(),[c],now=NOW)
def test_duplicate_expiry_rejected():
 exp=date(2027,1,5)
 with pytest.raises(ValueError,match="duplicate"):
  analyze_futures_curve(spot(),[contract(exp,"NFO:A",25050,100,1,1),contract(exp,"NFO:B",25060,100,1,1)],now=NOW)
def test_timestamp_skew_marks_contract_unusable():
 c=contract(date(2027,1,5),"NFO:X",25050,100,10,50,age=90)
 r=analyze_futures_curve(spot(),[c],now=NOW,max_age_seconds=120,max_timestamp_skew_seconds=60)
 assert r["contracts"][0]["usable"] is False
 assert "timestamp" in r["contracts"][0]["unavailable_reason"]
 assert r["contracts"][0]["basis"] is None
