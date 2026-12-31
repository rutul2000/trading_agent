from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.main import app


def payload():
    now = datetime.now(timezone.utc)
    def p(key):
        return {"provider": "test-feed", "source": "snapshot", "instrument_key": key,
                "exchange": "NSE", "observed_at": (now - timedelta(seconds=5)).isoformat(),
                "received_at": now.isoformat(), "data_status": "live", "verified": True}
    return {
        "indices": [
            {"symbol": "NIFTY", "last_value": 25000, "return_1d_pct": 0.5,
             "return_5d_pct": 1.2, "return_20d_pct": 2.5, "provenance": p("NSE:NIFTY")},
            {"symbol": "BANKNIFTY", "last_value": 57000, "return_1d_pct": 0.3,
             "return_5d_pct": 0.9, "return_20d_pct": 1.8, "provenance": p("NSE:BANKNIFTY")},
        ],
        "breadth": [{"universe": "NIFTY50", "advances": 32, "declines": 15,
                     "unchanged": 3, "provenance": p("NSE:NIFTY50:BREADTH")}],
        "india_vix": {"value": 15.1, "change_pct": -1.5, "provenance": p("NSE:INDIAVIX")},
        "sectors": [{"symbol": "NIFTY IT", "return_1d_pct": 1.1, "return_5d_pct": 2.6,
                     "provenance": p("NSE:NIFTYIT")}],
    }


def test_market_intelligence_endpoint_returns_read_only_diagnostics():
    with TestClient(app) as client:
        response = client.post("/api/market-intelligence/analyze", json=payload())
    assert response.status_code == 200
    body = response.json()
    assert body["regime"] in {"bullish", "bearish", "neutral"}
    assert body["sector_rotation"][0]["rotation_label"] == "leading"
    assert body["paper_trading"] is True
    assert body["live_execution_enabled"] is False


def test_market_intelligence_endpoint_rejects_missing_nifty():
    data = payload()
    data["indices"] = [data["indices"][1]]
    with TestClient(app) as client:
        response = client.post("/api/market-intelligence/analyze", json=data)
    assert response.status_code == 422


def test_market_intelligence_endpoint_rejects_unverified_inputs_only_as_unusable():
    data = payload()
    data["india_vix"]["provenance"]["verified"] = False
    with TestClient(app) as client:
        response = client.post("/api/market-intelligence/analyze", json=data)
    assert response.status_code == 200
    assert response.json()["india_vix"]["usable"] is False
