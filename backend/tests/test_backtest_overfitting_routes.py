from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException

from app.routes.strategy_engines import (
    BacktestOverfittingRequest,
    research_backtest_overfitting,
)


def test_backtest_overfitting_route_returns_cscv_report():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    request = BacktestOverfittingRequest(
        slices=4,
        selection_metric="mean_return",
        observations=[
            {
                "timestamp": (start + timedelta(days=i)).isoformat(),
                "returns": {
                    "trend": 0.5 if i % 2 else -0.1,
                    "mean_reversion": 0.2,
                },
            }
            for i in range(8)
        ],
    )
    result = research_backtest_overfitting(request)
    assert result["method"] == "combinatorially_symmetric_cross_validation"
    assert result["partition_count"] == 3
    assert 0 <= result["probability_of_backtest_overfitting"] <= 1


def test_backtest_overfitting_route_maps_invalid_data_to_422():
    request = BacktestOverfittingRequest(
        slices=4,
        observations=[
            {
                "timestamp": f"2026-01-{i + 1:02d}T00:00:00+00:00",
                "returns": {"a": 0.1, "b": 0.2},
            }
            for i in range(8)
        ],
    )
    request.observations[0]["returns"] = {"a": 0.1, "c": 0.2}
    with pytest.raises(HTTPException) as error:
        research_backtest_overfitting(request)
    assert error.value.status_code == 422
