from __future__ import annotations

import sqlite3

import pytest

from app import db
from app.strategy_engines import experiment_registry as registry


@pytest.fixture
def isolated_registry(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "research.sqlite3"))
    registry.ensure_registry_schema()


def _trial(experiment_id, *, parameters=None, revision="abc123"):
    return registry.register_trial(
        experiment_id=experiment_id,
        strategy_key="equity.trend",
        strategy_version="2.1.0",
        parameters=parameters or {"ema_fast": 20, "ema_slow": 50},
        universe={"symbols": ["RELIANCE", "INFY"], "timeframe": "5minute"},
        data_provenance={
            "source": "kite_cli_read_only",
            "dataset_id": "nse-candles-2026-q4",
            "start": "2026-10-01",
            "end": "2026-12-31",
        },
        code_revision=revision,
    )


def test_trial_fingerprint_is_canonical_and_registration_is_idempotent(isolated_registry):
    experiment = registry.create_experiment("Trend research", "Compare stable EMA variants")
    first = _trial(experiment["experiment_id"])
    duplicate = registry.register_trial(
        experiment_id=experiment["experiment_id"],
        strategy_key="equity.trend",
        strategy_version="2.1.0",
        parameters={"ema_slow": 50, "ema_fast": 20},
        universe={"timeframe": "5minute", "symbols": ["RELIANCE", "INFY"]},
        data_provenance={
            "end": "2026-12-31",
            "dataset_id": "nse-candles-2026-q4",
            "source": "kite_cli_read_only",
            "start": "2026-10-01",
        },
        code_revision="abc123",
    )
    assert first["trial_id"] == duplicate["trial_id"]
    assert first["fingerprint_sha256"] == duplicate["fingerprint_sha256"]
    assert first["fingerprint_algorithm"] == "sha256_canonical_json_v1"
    assert len(first["fingerprint_sha256"]) == 64


def test_trial_fingerprint_changes_when_strategy_inputs_or_provenance_change(isolated_registry):
    experiment = registry.create_experiment("Fingerprint changes")
    first = _trial(experiment["experiment_id"])
    changed = _trial(
        experiment["experiment_id"],
        parameters={"ema_fast": 10, "ema_slow": 50},
    )
    assert first["fingerprint_sha256"] != changed["fingerprint_sha256"]


def test_trial_lifecycle_is_append_only_and_only_one_trial_can_be_selected(isolated_registry):
    experiment = registry.create_experiment("Selection lifecycle")
    first = _trial(experiment["experiment_id"])
    second = _trial(
        experiment["experiment_id"],
        parameters={"ema_fast": 10, "ema_slow": 40},
    )
    for trial in (first, second):
        registry.append_trial_event(trial["trial_id"], "running")
        registry.append_trial_event(trial["trial_id"], "completed")
    selected = registry.append_trial_event(first["trial_id"], "selected")
    assert selected["status"] == "selected"
    with pytest.raises(ValueError, match="already has a selected trial"):
        registry.append_trial_event(second["trial_id"], "selected")
    with db.get_connection() as con:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            con.execute(
                "UPDATE research_trials SET strategy_version = 'tampered' WHERE trial_id = ?",
                (first["trial_id"],),
            )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            con.execute(
                "DELETE FROM research_trial_events WHERE trial_id = ?",
                (first["trial_id"],),
            )
    assert len(registry.get_trial(first["trial_id"])["events"]) == 4


def test_governance_report_requires_full_trial_universe_and_all_diagnostics(isolated_registry):
    experiment = registry.create_experiment("Governance gate")
    first = _trial(experiment["experiment_id"])
    second = _trial(
        experiment["experiment_id"],
        parameters={"ema_fast": 12, "ema_slow": 48},
    )
    for trial in (first, second):
        registry.append_trial_event(trial["trial_id"], "running")
        registry.append_trial_event(trial["trial_id"], "completed")
    registry.append_trial_event(first["trial_id"], "selected")
    all_ids = [first["trial_id"], second["trial_id"]]
    for diagnostic in ("backtest_overfitting", "deflated_sharpe"):
        registry.record_evaluation(
            experiment["experiment_id"], diagnostic, all_ids,
            {"method": diagnostic, "sample_count": 250},
        )
    for diagnostic in ("walk_forward", "benchmark_relative", "active_return_bootstrap"):
        registry.record_evaluation(
            experiment["experiment_id"], diagnostic, [first["trial_id"]],
            {"method": diagnostic, "fold_count": 5},
        )
    report = registry.get_governance_report(experiment["experiment_id"])
    assert report["research_governance_ready"] is True
    assert report["missing_diagnostics"] == []
    assert all(report["governance_checks"].values())
    assert report["paper_trading"] is True
    assert report["live_execution_enabled"] is False


def test_governance_report_flags_incomplete_trial_universe(isolated_registry):
    experiment = registry.create_experiment("Incomplete diagnostics")
    first = _trial(experiment["experiment_id"])
    registry.append_trial_event(first["trial_id"], "running")
    registry.append_trial_event(first["trial_id"], "completed")
    registry.append_trial_event(first["trial_id"], "selected")
    registry.record_evaluation(
        experiment["experiment_id"], "deflated_sharpe", [first["trial_id"]],
        {"method": "deflated_sharpe_ratio"},
    )
    report = registry.get_governance_report(experiment["experiment_id"])
    assert report["research_governance_ready"] is False
    assert "backtest_overfitting" in report["missing_diagnostics"]


def test_registry_rejects_non_finite_fingerprint_values(isolated_registry):
    experiment = registry.create_experiment("Reject invalid values")
    with pytest.raises(ValueError, match="finite JSON-compatible"):
        _trial(experiment["experiment_id"], parameters={"threshold": float("nan")})
