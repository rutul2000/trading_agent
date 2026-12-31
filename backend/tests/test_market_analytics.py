from datetime import datetime, timedelta, timezone

import pytest

from app.market_data.contracts import BreadthObservation, DataProvenance
from app.market_data.market_analytics import (
    IndiaVixSnapshot, IndexSnapshot, SectorSnapshot, analyze_market_regime,
)


NOW = datetime(2026, 12, 31, 10, 0, tzinfo=timezone.utc)


def provenance(key: str, *, age_seconds: int = 10, verified: bool = True, status: str = "live"):
    observed = NOW - timedelta(seconds=age_seconds)
    return DataProvenance(
        provider="test-feed", source="market-snapshot", instrument_key=key,
        exchange="NSE", observed_at=observed, received_at=NOW,
        data_status=status, verified=verified,
    )


def sample_inputs():
    indices = [
        IndexSnapshot(symbol="NIFTY", last_value=26000, return_1d_pct=0.8,
                      return_5d_pct=2.0, return_20d_pct=4.0, provenance=provenance("NSE:NIFTY")),
        IndexSnapshot(symbol="BANKNIFTY", last_value=59000, return_1d_pct=0.6,
                      return_5d_pct=1.5, return_20d_pct=3.0, provenance=provenance("NSE:BANKNIFTY")),
    ]
    breadth = [BreadthObservation(universe="NIFTY500", advances=330, declines=150,
                                  unchanged=20, provenance=provenance("NSE:NIFTY500:BREADTH"))]
    vix = IndiaVixSnapshot(value=14.2, change_pct=-3.0, provenance=provenance("NSE:INDIAVIX"))
    sectors = [
        SectorSnapshot(symbol="NIFTY IT", return_1d_pct=1.4, return_5d_pct=3.8,
                       provenance=provenance("NSE:NIFTYIT")),
        SectorSnapshot(symbol="NIFTY AUTO", return_1d_pct=-0.2, return_5d_pct=0.1,
                       provenance=provenance("NSE:NIFTAUTO")),
    ]
    return indices, breadth, vix, sectors


def test_bullish_context_and_sector_rotation_are_calculated():
    indices, breadth, vix, sectors = sample_inputs()
    result = analyze_market_regime(indices, breadth, vix, sectors, now=NOW)
    assert result["regime"] == "bullish"
    assert result["regime_score"] > 25
    assert result["breadth_summary"]["average_advancing_pct"] > 60
    assert result["sector_rotation"][0]["symbol"] == "NIFTY IT"
    assert result["sector_rotation"][0]["rotation_label"] == "leading"
    assert result["paper_trading"] is True
    assert result["live_execution_enabled"] is False


def test_unverified_or_stale_observations_are_not_used():
    indices, breadth, vix, sectors = sample_inputs()
    stale_indices = [indices[0].model_copy(update={"provenance": provenance("NSE:NIFTY", age_seconds=900)})]
    result = analyze_market_regime(stale_indices, breadth, vix, sectors, now=NOW, max_age_seconds=120)
    assert result["regime"] != "bullish"
    assert result["indices"][0]["usable"] is False
    assert result["regime_score"] is not None  # remaining verified breadth/VIX context is retained


def test_missing_components_are_not_silently_treated_as_zero():
    indices, breadth, vix, sectors = sample_inputs()
    only_nifty = [indices[0].model_copy(update={"return_1d_pct": None, "return_5d_pct": None, "return_20d_pct": None})]
    result = analyze_market_regime(only_nifty, breadth, vix, [], now=NOW)
    assert result["score_components"]["nifty_1d_momentum"] is None
    assert result["score_components"]["banknifty_5d_momentum"] is None
    assert result["component_coverage_pct"] < 100


def test_timestamp_skew_excludes_non_aligned_sector():
    indices, breadth, vix, sectors = sample_inputs()
    delayed_sector = sectors[0].model_copy(update={"provenance": provenance("NSE:NIFTYIT", age_seconds=10)})
    # Rebuild with a much older observation than the NIFTY benchmark.
    old = NOW - timedelta(minutes=20)
    delayed_sector = delayed_sector.model_copy(update={"provenance": DataProvenance(
        provider="test-feed", source="market-snapshot", instrument_key="NSE:NIFTYIT", exchange="NSE",
        observed_at=old, received_at=NOW, data_status="live", verified=True,
    )})
    result = analyze_market_regime(indices, breadth, vix, [delayed_sector], now=NOW, max_timestamp_skew_seconds=60)
    assert result["sector_rotation"][0]["usable"] is False
    assert result["sector_rotation"][0]["rotation_label"] == "unavailable"


def test_duplicate_index_or_breadth_universe_is_rejected():
    indices, breadth, vix, sectors = sample_inputs()
    with pytest.raises(ValueError, match="duplicate index"):
        analyze_market_regime(indices + [indices[0]], breadth, vix, sectors, now=NOW)
    with pytest.raises(ValueError, match="duplicate breadth"):
        analyze_market_regime(indices, breadth + [breadth[0]], vix, sectors, now=NOW)


def test_no_trade_or_live_execution_path_is_returned():
    indices, breadth, vix, sectors = sample_inputs()
    result = analyze_market_regime(indices, breadth, vix, sectors, now=NOW)
    assert "orders" not in result
    assert "action" not in result
    assert result["live_execution_enabled"] is False
