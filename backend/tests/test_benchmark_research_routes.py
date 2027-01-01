from datetime import datetime, timezone

from app.routes.strategy_engines import (
    BenchmarkRelativePerformanceRequest,
    research_benchmark_relative_performance,
)


def test_benchmark_relative_research_route_returns_diagnostics():
    result = research_benchmark_relative_performance(BenchmarkRelativePerformanceRequest(
        periods_per_year=252,
        folds=[{"fold": 1, "observations": [
            {
                "timestamp": datetime(2026, 1, 1, tzinfo=timezone.utc).isoformat(),
                "strategy_return_pct": 1.2,
                "benchmark_return_pct": 1.0,
            },
            {
                "timestamp": datetime(2026, 1, 2, tzinfo=timezone.utc).isoformat(),
                "strategy_return_pct": -0.2,
                "benchmark_return_pct": -0.3,
            },
        ]}],
    ))
    assert result["pooled_out_of_sample"]["sample_count"] == 2
    assert result["integrity"]["paired_timestamps_required"] is True
