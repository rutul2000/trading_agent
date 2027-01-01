from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException

from app.routes.strategy_engines import (
    DeflatedSharpeRequest,
    research_deflated_sharpe,
)


def _request():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    observations = [
        {
            "timestamp": (start + timedelta(days=i)).isoformat(),
            "return_pct": 0.2 + ((i * 11) % 9 - 4) * 0.13,
        }
        for i in range(40)
    ]
    return DeflatedSharpeRequest(
        observations=observations,
        trial_registry=[
            {"trial_id": "selected", "status": "selected"},
            {"trial_id": "discarded_a", "status": "discarded"},
            {"trial_id": "rejected_b", "status": "rejected"},
        ],
        effective_trial_count=2,
    )


def test_dsr_route_returns_auditable_report():
    result = research_deflated_sharpe(_request())
    assert result["method"] == "deflated_sharpe_ratio"
    assert result["selection_bias"]["trial_count"] == 3
    assert result["selection_bias"]["effective_independent_trial_count"] == 2


def test_dsr_route_maps_invalid_research_input_to_422():
    request = _request()
    request.trial_registry[0]["status"] = "discarded"
    with pytest.raises(HTTPException) as error:
        research_deflated_sharpe(request)
    assert error.value.status_code == 422
