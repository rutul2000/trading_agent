from app import db
from app.routes.strategy_engines import (
    ResearchEvaluationRecordRequest,
    ResearchExperimentCreateRequest,
    ResearchTrialCreateRequest,
    ResearchTrialEventRequest,
    append_research_trial_event,
    create_research_experiment,
    record_research_evaluation,
    register_research_trial,
    research_experiment_governance,
)


def test_experiment_registry_routes_create_register_and_report(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "route-research.sqlite3"))
    experiment = create_research_experiment(
        ResearchExperimentCreateRequest(
            name="Options volatility study",
            objective="Compare IV-aware entry filters",
            metadata={"market": "NSE", "mode": "research"},
        )
    )
    trial = register_research_trial(
        experiment["experiment_id"],
        ResearchTrialCreateRequest(
            strategy_key="options.iv_filter",
            strategy_version="1.0.0",
            parameters={"iv_rank_min": 20, "iv_rank_max": 70},
            universe={"underlyings": ["NIFTY"], "expiry": "nearest_verified"},
            data_provenance={"source": "persisted_verified_snapshots", "snapshot_set": "snap-2026q4"},
            code_revision="deadbeef",
        ),
    )
    assert trial["status"] == "registered"
    assert len(trial["fingerprint_sha256"]) == 64
    running = append_research_trial_event(
        trial["trial_id"],
        ResearchTrialEventRequest(status="running", note="fold evaluation started"),
    )
    assert running["status"] == "running"
    completed = append_research_trial_event(
        trial["trial_id"],
        ResearchTrialEventRequest(status="completed", note="fold evaluation complete"),
    )
    assert completed["status"] == "completed"
    selected = append_research_trial_event(
        trial["trial_id"],
        ResearchTrialEventRequest(status="selected", note="selected for further paper research"),
    )
    assert selected["status"] == "selected"

    diagnostics = (
        "walk_forward",
        "benchmark_relative",
        "active_return_bootstrap",
        "backtest_overfitting",
        "deflated_sharpe",
    )
    for diagnostic in diagnostics:
        record_research_evaluation(
            experiment["experiment_id"],
            ResearchEvaluationRecordRequest(
                diagnostic=diagnostic,
                trial_ids=[trial["trial_id"]],
                report={"diagnostic": diagnostic, "research_only": True},
            ),
        )
    report = research_experiment_governance(experiment["experiment_id"])
    assert report["research_governance_ready"] is True
    assert report["selected_trial_ids"] == [trial["trial_id"]]


def test_evaluation_route_rejects_unknown_trial_ids(tmp_path, monkeypatch):
    from fastapi import HTTPException
    import pytest

    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "invalid-route-research.sqlite3"))
    experiment = create_research_experiment(
        ResearchExperimentCreateRequest(name="Invalid association")
    )
    with pytest.raises(HTTPException) as error:
        record_research_evaluation(
            experiment["experiment_id"],
            ResearchEvaluationRecordRequest(
                diagnostic="deflated_sharpe",
                trial_ids=["missing-trial"],
                report={"method": "deflated_sharpe_ratio"},
            ),
        )
    assert error.value.status_code == 422


def test_registry_backed_walk_forward_computes_and_persists_report(tmp_path, monkeypatch):
    from fastapi import HTTPException
    import pytest
    from app import db
    from app.routes.strategy_engines import (
        ResearchWalkForwardEvaluationRequest,
        evaluate_research_walk_forward,
    )

    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "walk-forward-registry.sqlite3"))
    experiment = create_research_experiment(
        ResearchExperimentCreateRequest(name="Walk-forward integration")
    )
    trial = register_research_trial(
        experiment["experiment_id"],
        ResearchTrialCreateRequest(
            strategy_key="equity.trend",
            strategy_version="1.0.0",
            parameters={"ema_fast": 20, "ema_slow": 50},
            universe={"symbols": ["RELIANCE"], "timeframe": "5minute"},
            data_provenance={"source": "verified_stored_candles", "snapshot": "test-set"},
            code_revision="abc123",
        ),
    )
    with pytest.raises(HTTPException) as error:
        evaluate_research_walk_forward(
            experiment["experiment_id"],
            ResearchWalkForwardEvaluationRequest(
                trial_id=trial["trial_id"],
                folds=[{"fold": 1, "periods": [
                    {"timestamp": "2026-01-01T09:15:00+05:30", "return_pct": 0.2},
                    {"timestamp": "2026-01-01T09:20:00+05:30", "return_pct": -0.1},
                    {"timestamp": "2026-01-01T09:25:00+05:30", "return_pct": 0.3},
                ]}],
            ),
        )
    assert error.value.status_code == 422
    assert "completed or selected" in error.value.detail

    append_research_trial_event(
        trial["trial_id"], ResearchTrialEventRequest(status="running")
    )
    append_research_trial_event(
        trial["trial_id"], ResearchTrialEventRequest(status="completed")
    )
    result = evaluate_research_walk_forward(
        experiment["experiment_id"],
        ResearchWalkForwardEvaluationRequest(
            trial_id=trial["trial_id"],
            folds=[{"fold": 1, "periods": [
                {"timestamp": "2026-01-01T09:15:00+05:30", "return_pct": 0.2},
                {"timestamp": "2026-01-01T09:20:00+05:30", "return_pct": -0.1},
                {"timestamp": "2026-01-01T09:25:00+05:30", "return_pct": 0.3},
            ]}],
        ),
    )
    assert result["computed_by_backend"] is True
    assert result["evaluation"]["diagnostic"] == "walk_forward"
    assert result["evaluation"]["trial_ids"] == [trial["trial_id"]]
    assert result["report"]["fold_count"] == 1
    governance = research_experiment_governance(experiment["experiment_id"])
    assert governance["latest_diagnostics"]["walk_forward"]["trial_ids"] == [trial["trial_id"]]
    assert governance["research_governance_ready"] is False


def test_registry_backed_benchmark_relative_computes_and_persists_report(tmp_path, monkeypatch):
    import pytest
    from fastapi import HTTPException
    from app.routes.strategy_engines import (
        ResearchBenchmarkRelativeEvaluationRequest,
        evaluate_research_benchmark_relative,
    )

    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "benchmark-registry.sqlite3"))
    experiment = create_research_experiment(
        ResearchExperimentCreateRequest(name="Benchmark integration")
    )
    trial = register_research_trial(
        experiment["experiment_id"],
        ResearchTrialCreateRequest(
            strategy_key="equity.relative_strength",
            strategy_version="1.0.0",
            parameters={"benchmark": "NIFTY50"},
            universe={"symbols": ["RELIANCE"], "timeframe": "1day"},
            data_provenance={"source": "verified_oos_returns", "snapshot": "paired-test-set"},
            code_revision="def456",
        ),
    )
    folds = [{
        "fold": 1,
        "observations": [
            {"timestamp": "2026-01-01T00:00:00+05:30", "strategy_return_pct": 1.2, "benchmark_return_pct": 1.0},
            {"timestamp": "2026-01-02T00:00:00+05:30", "strategy_return_pct": -0.4, "benchmark_return_pct": -0.5},
            {"timestamp": "2026-01-03T00:00:00+05:30", "strategy_return_pct": 0.8, "benchmark_return_pct": 0.5},
            {"timestamp": "2026-01-04T00:00:00+05:30", "strategy_return_pct": -0.2, "benchmark_return_pct": -0.3},
        ],
    }]
    request = ResearchBenchmarkRelativeEvaluationRequest(
        trial_id=trial["trial_id"], folds=folds
    )
    with pytest.raises(HTTPException) as error:
        evaluate_research_benchmark_relative(experiment["experiment_id"], request)
    assert error.value.status_code == 422
    assert "completed or selected" in error.value.detail

    append_research_trial_event(
        trial["trial_id"], ResearchTrialEventRequest(status="running")
    )
    append_research_trial_event(
        trial["trial_id"], ResearchTrialEventRequest(status="completed")
    )
    result = evaluate_research_benchmark_relative(experiment["experiment_id"], request)
    assert result["computed_by_backend"] is True
    assert result["evaluation"]["diagnostic"] == "benchmark_relative"
    assert result["evaluation"]["trial_ids"] == [trial["trial_id"]]
    assert result["report"]["pooled_out_of_sample"]["sample_count"] == 4
    governance = research_experiment_governance(experiment["experiment_id"])
    assert governance["latest_diagnostics"]["benchmark_relative"]["trial_ids"] == [trial["trial_id"]]
    assert governance["research_governance_ready"] is False



def _create_terminal_trial(experiment_id, key, status, suffix):
    trial = register_research_trial(
        experiment_id,
        ResearchTrialCreateRequest(
            strategy_key=key, strategy_version="1.0.0",
            parameters={"variant": suffix},
            universe={"symbols": ["NIFTY50"], "timeframe": "1day"},
            data_provenance={"source": "verified_oos_test", "set": suffix},
            code_revision="registry-integration-test",
        ),
    )
    append_research_trial_event(trial["trial_id"], ResearchTrialEventRequest(status="running"))
    append_research_trial_event(trial["trial_id"], ResearchTrialEventRequest(status="completed"))
    if status != "completed":
        append_research_trial_event(trial["trial_id"], ResearchTrialEventRequest(status=status))
    return trial


def test_registry_backed_active_return_bootstrap_computes_and_persists(tmp_path, monkeypatch):
    import pytest
    from fastapi import HTTPException
    from app.routes.strategy_engines import (
        ResearchActiveReturnBootstrapEvaluationRequest,
        evaluate_research_active_return_bootstrap,
    )
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "active-bootstrap-registry.sqlite3"))
    experiment = create_research_experiment(ResearchExperimentCreateRequest(name="Bootstrap integration"))
    trial = register_research_trial(
        experiment["experiment_id"],
        ResearchTrialCreateRequest(
            strategy_key="equity.active", strategy_version="1.0.0",
            parameters={"variant": "selected"}, universe={"symbols": ["NIFTY50"]},
            data_provenance={"source": "paired_oos"}, code_revision="test",
        ),
    )
    folds = [{"fold": 1, "observations": [
        {"timestamp": f"2026-01-{day:02d}T00:00:00+05:30", "strategy_return_pct": s, "benchmark_return_pct": b}
        for day, s, b in [(1, 1.1, 1.0), (2, -0.2, -0.3), (3, 0.8, 0.5), (4, 0.4, 0.2), (5, -0.1, -0.2), (6, 0.7, 0.4)]
    ]}]
    request = ResearchActiveReturnBootstrapEvaluationRequest(trial_id=trial["trial_id"], folds=folds, block_length=2, bootstrap_samples=500)
    with pytest.raises(HTTPException) as error:
        evaluate_research_active_return_bootstrap(experiment["experiment_id"], request)
    assert error.value.status_code == 422
    append_research_trial_event(trial["trial_id"], ResearchTrialEventRequest(status="running"))
    append_research_trial_event(trial["trial_id"], ResearchTrialEventRequest(status="completed"))
    result = evaluate_research_active_return_bootstrap(experiment["experiment_id"], request)
    assert result["computed_by_backend"] is True
    assert result["evaluation"]["diagnostic"] == "active_return_bootstrap"
    assert result["report"]["bootstrap"]["replications"] == 500
    assert research_experiment_governance(experiment["experiment_id"])["latest_diagnostics"]["active_return_bootstrap"]["trial_ids"] == [trial["trial_id"]]


def test_registry_backed_pbo_requires_and_covers_exact_trial_universe(tmp_path, monkeypatch):
    import pytest
    from fastapi import HTTPException
    from app.routes.strategy_engines import ResearchBacktestOverfittingEvaluationRequest, evaluate_research_backtest_overfitting
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "pbo-registry.sqlite3"))
    experiment = create_research_experiment(ResearchExperimentCreateRequest(name="PBO integration"))
    first = _create_terminal_trial(experiment["experiment_id"], "equity.variant", "selected", "a")
    second = _create_terminal_trial(experiment["experiment_id"], "equity.variant", "discarded", "b")
    observations = [
        {"timestamp": f"2026-{month:02d}-01T00:00:00+05:30", "returns": {
            first["trial_id"]: 0.2 + (month % 3) * 0.1,
            second["trial_id"]: 0.1 + (month % 2) * 0.05,
        }} for month in range(1, 9)
    ]
    request = ResearchBacktestOverfittingEvaluationRequest(observations=observations, slices=4)
    result = evaluate_research_backtest_overfitting(experiment["experiment_id"], request)
    assert result["computed_by_backend"] is True
    assert result["complete_registered_trial_universe"] is True
    assert result["evaluation"]["diagnostic"] == "backtest_overfitting"
    assert set(result["evaluation"]["trial_ids"]) == {first["trial_id"], second["trial_id"]}
    assert research_experiment_governance(experiment["experiment_id"])["latest_diagnostics"]["backtest_overfitting"]["trial_coverage_ratio"] == 1.0


def test_registry_backed_dsr_uses_selected_and_all_terminal_trials(tmp_path, monkeypatch):
    import pytest
    from fastapi import HTTPException
    from app.routes.strategy_engines import ResearchDeflatedSharpeEvaluationRequest, evaluate_research_deflated_sharpe
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "dsr-registry.sqlite3"))
    experiment = create_research_experiment(ResearchExperimentCreateRequest(name="DSR integration"))
    selected = _create_terminal_trial(experiment["experiment_id"], "equity.variant", "selected", "selected")
    rejected = _create_terminal_trial(experiment["experiment_id"], "equity.variant", "rejected", "rejected")
    observations = [
        {"timestamp": f"2026-01-{day:02d}T00:00:00+05:30", "return_pct": value}
        for day, value in enumerate([0.2, -0.1, 0.4, 0.1, -0.05, 0.3, 0.15, -0.08], start=1)
    ]
    result = evaluate_research_deflated_sharpe(
        experiment["experiment_id"], ResearchDeflatedSharpeEvaluationRequest(observations=observations)
    )
    assert result["computed_by_backend"] is True
    assert result["selected_trial_id"] == selected["trial_id"]
    assert result["evaluation"]["diagnostic"] == "deflated_sharpe"
    assert set(result["evaluation"]["trial_ids"]) == {selected["trial_id"], rejected["trial_id"]}
    governance = research_experiment_governance(experiment["experiment_id"])
    assert governance["latest_diagnostics"]["deflated_sharpe"]["trial_coverage_ratio"] == 1.0
