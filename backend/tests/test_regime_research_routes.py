from datetime import datetime, timezone

from app.routes.strategy_engines import (
    RegimeClassificationRequest,
    RegimeConditionedPerformanceRequest,
    research_regime_classification,
    research_regime_conditioned_performance,
)


def test_regime_research_route_handlers_are_wired_and_return_diagnostics():
    timestamp = datetime(2026, 1, 1, tzinfo=timezone.utc).isoformat()
    classification = research_regime_classification(RegimeClassificationRequest(
        regimes=["bull", "range"],
        folds=[{"fold": 1, "observations": [
            {"timestamp": timestamp, "actual_regime": "bull", "predicted_regime": "bull"}
        ]}],
    ))
    assert classification["pooled_out_of_fold"]["accuracy"] == 1.0

    performance = research_regime_conditioned_performance(RegimeConditionedPerformanceRequest(
        regimes=["bull", "range"],
        folds=[{"fold": 1, "observations": [
            {"timestamp": timestamp, "regime": "bull", "return_pct": 0.5}
        ]}],
    ))
    assert performance["pooled_out_of_sample"]["by_regime"]["bull"]["mean_return_pct"] == 0.5
