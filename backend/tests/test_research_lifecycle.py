import pytest

from app.strategy_engines import research_lifecycle


def _runner_result(count=32):
    timestamps = [f"2026-01-{(index // 24) + 1:02d}T09:{index % 24:02d}:00+00:00" for index in range(count)]
    return {
        "experiment_id": "experiment-1",
        "synchronized_return_matrix": {
            "complete": True,
            "timestamps": timestamps,
            "trial_returns_pct": {
                "trial-a": [
                    {"timestamp": stamp, "return_pct": 0.1 + index * 0.001}
                    for index, stamp in enumerate(timestamps)
                ],
                "trial-b": [
                    {"timestamp": stamp, "return_pct": 0.05 - index * 0.0005}
                    for index, stamp in enumerate(timestamps)
                ],
            },
        },
    }


def test_lifecycle_persists_walk_forward_benchmark_bootstrap_and_pbo(monkeypatch):
    calls = {"walk": [], "benchmark": [], "bootstrap": [], "pbo": []}
    monkeypatch.setattr(
        research_lifecycle.experiment_registry,
        "evaluate_and_record_walk_forward",
        lambda *args, **kwargs: calls["walk"].append((args, kwargs)) or {"ok": True},
    )
    monkeypatch.setattr(
        research_lifecycle.experiment_registry,
        "evaluate_and_record_benchmark_relative",
        lambda *args, **kwargs: calls["benchmark"].append((args, kwargs)) or {"ok": True},
    )
    monkeypatch.setattr(
        research_lifecycle.experiment_registry,
        "evaluate_and_record_active_return_bootstrap",
        lambda *args, **kwargs: calls["bootstrap"].append((args, kwargs)) or {"ok": True},
    )
    monkeypatch.setattr(
        research_lifecycle.experiment_registry,
        "evaluate_and_record_backtest_overfitting",
        lambda *args, **kwargs: calls["pbo"].append((args, kwargs)) or {"ok": True},
    )
    monkeypatch.setattr(
        research_lifecycle.experiment_registry,
        "_experiment_trials_with_status",
        lambda experiment_id: [
            {"trial_id": "trial-a", "status": "completed"},
            {"trial_id": "trial-b", "status": "completed"},
        ],
    )
    result = research_lifecycle.run_research_lifecycle(
        _runner_result(),
        benchmark_returns=[
            {"timestamp": stamp, "return_pct": 0.02}
            for stamp in _runner_result()["synchronized_return_matrix"]["timestamps"]
        ],
        fold_count=4,
        block_length=5,
        bootstrap_samples=500,
    )
    assert result["development_observations"] == 26
    assert result["untouched_holdout_observations"] == 6
    assert len(calls["walk"]) == 2
    assert len(calls["benchmark"]) == 2
    assert len(calls["bootstrap"]) == 2
    assert len(calls["pbo"]) == 0
    assert result["pbo_skipped_reason"] is not None
    assert result["dsr"]["status"] == "deferred"
    assert result["paper_trading"] is True
    assert result["live_execution_enabled"] is False


def test_lifecycle_records_pbo_only_for_complete_trial_universe(monkeypatch):
    runner = _runner_result(40)
    calls = []
    monkeypatch.setattr(
        research_lifecycle.experiment_registry,
        "evaluate_and_record_walk_forward",
        lambda *args, **kwargs: {"ok": True},
    )
    monkeypatch.setattr(
        research_lifecycle.experiment_registry,
        "evaluate_and_record_backtest_overfitting",
        lambda *args, **kwargs: calls.append((args, kwargs)) or {"ok": True},
    )
    monkeypatch.setattr(
        research_lifecycle.experiment_registry,
        "_experiment_trials_with_status",
        lambda experiment_id: [
            {"trial_id": "trial-a", "status": "completed"},
            {"trial_id": "trial-b", "status": "completed"},
        ],
    )
    result = research_lifecycle.run_research_lifecycle(
        runner, fold_count=4, holdout_fraction=0.2
    )
    assert len(calls) == 1
    assert calls[0][1]["slices"] == 8
    assert result["pbo"] == {"ok": True}


def test_lifecycle_skips_pbo_when_experiment_contains_additional_trials(monkeypatch):
    monkeypatch.setattr(
        research_lifecycle.experiment_registry,
        "evaluate_and_record_walk_forward",
        lambda *args, **kwargs: {"ok": True},
    )
    monkeypatch.setattr(
        research_lifecycle.experiment_registry,
        "_experiment_trials_with_status",
        lambda experiment_id: [
            {"trial_id": "trial-a", "status": "completed"},
            {"trial_id": "trial-b", "status": "completed"},
            {"trial_id": "older-trial", "status": "completed"},
        ],
    )
    result = research_lifecycle.run_research_lifecycle(_runner_result(40))
    assert result["pbo"] is None
    assert "complete registered trial universe" in result["pbo_skipped_reason"]


def test_lifecycle_rejects_misaligned_benchmark_before_persisting(monkeypatch):
    called = []
    monkeypatch.setattr(
        research_lifecycle.experiment_registry,
        "evaluate_and_record_walk_forward",
        lambda *args, **kwargs: called.append(True) or {"ok": True},
    )
    runner = _runner_result()
    with pytest.raises(ValueError, match="benchmark timestamps"):
        research_lifecycle.run_research_lifecycle(
            runner,
            benchmark_returns=[{"timestamp": "wrong", "return_pct": 0.1}] * 32,
        )
    assert called == []


def test_lifecycle_rejects_incomplete_or_misaligned_trial_matrix():
    runner = _runner_result()
    runner["synchronized_return_matrix"]["complete"] = False
    with pytest.raises(ValueError, match="complete synchronized"):
        research_lifecycle.run_research_lifecycle(runner)


def test_lifecycle_skips_pbo_for_single_trial(monkeypatch):
    runner = _runner_result(40)
    runner["synchronized_return_matrix"]["trial_returns_pct"].pop("trial-b")
    monkeypatch.setattr(
        research_lifecycle.experiment_registry,
        "evaluate_and_record_walk_forward",
        lambda *args, **kwargs: {"ok": True},
    )
    monkeypatch.setattr(
        research_lifecycle.experiment_registry,
        "_experiment_trials_with_status",
        lambda experiment_id: [{"trial_id": "trial-a", "status": "completed"}],
    )
    result = research_lifecycle.run_research_lifecycle(runner)
    assert result["pbo"] is None
    assert "at least two" in result["pbo_skipped_reason"]
