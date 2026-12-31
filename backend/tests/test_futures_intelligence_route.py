from datetime import date,datetime,timezone
from fastapi.testclient import TestClient
from app.main import app
NOW=datetime.now(timezone.utc).replace(microsecond=0)
def p(key):
 return {"provider":"test","source":"snapshot","instrument_key":key,"exchange":"NFO","observed_at":NOW.isoformat(),"received_at":NOW.isoformat(),"data_status":"live","verified":True}
def test_route_returns_paper_only_read_only_analysis():
 payload={"spot":{"symbol":"NIFTY","last_value":25000,"provenance":p("NSE:NIFTY")},"contracts":[{"underlying":"NIFTY","expiry":date(2027,1,5).isoformat(),"instrument_key":"NFO:JAN","lot_size":65,"last_price":25050,"open_interest":100,"oi_change":10,"price_change":50,"volume":1000,"provenance":p("NFO:JAN")}]}
 r=TestClient(app).post("/api/futures/analyze",json=payload)
 assert r.status_code==200
 assert r.json()["paper_trading"] is True
 assert r.json()["live_execution_enabled"] is False
 assert r.json()["contracts"][0]["basis"]==50
