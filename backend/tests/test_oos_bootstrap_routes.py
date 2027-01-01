from datetime import datetime, timedelta, timezone

from app.routes.strategy_engines import (
    ActiveReturnBootstrapRequest,
    research_active_return_bootstrap,
)


def test_active_return_bootstrap_route_returns_uncertainty_interval():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    request = ActiveReturnBootstrapRequest(
        block_length=2,
        bootstrap_samples=500,
        folds=[{
            "fold": 1,
            "observations": [
                {
                    "timestamp": (start + timedelta(days=i)).isoformat(),
                    "strategy_return_pct": strategy,
                    "benchmark_return_pct": benchmark,
                }
                for i, (strategy, benchmark) in enumerate([
                    (1.0, 0.8), (0.6, 0.3), (-0.2, -0.1), (0.8, 0.4)
                ])
            ],
        }],
    )
    result = research_active_return_bootstrap(request)
    assert result["bootstrap"]["replications"] == 500
    assert result["bootstrap"]["confidence_interval_pct"]["lower"] <= result["bootstrap"]["confidence_interval_pct"]["upper"]
