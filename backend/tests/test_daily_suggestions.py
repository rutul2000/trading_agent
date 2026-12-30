from datetime import datetime
from zoneinfo import ZoneInfo

from app.routes import daily_suggestions


def _candles(count=40, start_epoch=None, rising=True):
    if start_epoch is None:
        now = datetime.now(ZoneInfo("Asia/Kolkata"))
        start_epoch = int(now.replace(hour=9, minute=15, second=0, microsecond=0).timestamp())
    rows = []
    for i in range(count):
        close = 100 + i * 0.2 if rising else 110 - i * 0.2
        rows.append({
            "time": start_epoch + i * 300,
            "open": close - 0.1,
            "high": close + 0.5,
            "low": close - 0.5,
            "close": close,
            "volume": 1000 + i * 10,
        })
    return rows


def test_scanner_score_rejects_insufficient_history():
    now = datetime.now(ZoneInfo("Asia/Kolkata"))
    result = daily_suggestions._score(
        "RELIANCE", _candles(29), "5minute", now, int(now.timestamp())
    )
    assert result is None


def test_scanner_score_rejects_previous_session_intraday_data():
    now = datetime.now(ZoneInfo("Asia/Kolkata"))
    old_epoch = int(now.replace(hour=9, minute=15).timestamp()) - 86400
    result = daily_suggestions._score(
        "RELIANCE", _candles(40, old_epoch), "5minute", now, int(now.timestamp())
    )
    assert result is None


def test_scanner_score_returns_bounded_directional_signal_and_risk_references():
    now = datetime.now(ZoneInfo("Asia/Kolkata"))
    candles = _candles(60)
    result = daily_suggestions._score(
        "RELIANCE", candles, "5minute", now, int(now.timestamp())
    )

    assert result is not None
    assert result["symbol"] == "RELIANCE"
    assert result["action"] in {"BUY", "SELL", "HOLD"}
    assert -100 <= result["score"] <= 100
    assert 0 <= result["confidence"] <= 0.95
    assert result["price"] == candles[-1]["close"]
    assert result["stop_loss_reference"] is not None
    assert result["target_reference"] is not None


def test_scanner_snapshot_reports_complete_progress_and_universe_provenance():
    state = daily_suggestions._new_state(2)
    state["cursor"] = 2
    state["processed"] = 2
    state["fresh"].update({"RELIANCE", "TCS"})
    state["success"] = 2
    state["suggestions"] = {
        "RELIANCE": {"symbol": "RELIANCE", "action": "BUY", "score": 50, "relative_volume": 1.2},
        "TCS": {"symbol": "TCS", "action": "SELL", "score": -55, "relative_volume": 1.1},
    }
    metadata = {
        "source": "https://example.invalid/nifty500.csv",
        "stale": False,
        "warning": "Validated official constituent count differs from reference.",
    }

    result = daily_suggestions._snapshot(state, "5minute", "NIFTY500", "NIFTY500", metadata)

    assert result["scan_complete"] is True
    assert result["processed"] == result["universe_count"] == 2
    assert result["data_available"] == result["history_refresh_success"] == 2
    assert (result["buy_count"], result["sell_count"], result["hold_count"]) == (1, 1, 0)
    assert result["universe_source"] == metadata["source"]
    assert result["universe_stale"] is False
    assert result["universe_warning"] == metadata["warning"]
    assert result["paper_trading"] is True
    assert result["live_execution_enabled"] is False


def test_scanner_snapshot_does_not_claim_completion_for_partial_batch():
    state = daily_suggestions._new_state(100)
    state["cursor"] = 40
    state["processed"] = 40

    result = daily_suggestions._snapshot(state, "5minute", "NIFTY500", "NIFTY500")

    assert result["scan_complete"] is False
    assert result["progress_percent"] == 40.0
    assert result["processed"] == 40
