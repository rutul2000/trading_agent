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
