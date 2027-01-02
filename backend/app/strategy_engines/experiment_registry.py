"""Durable, append-only experiment and strategy-trial governance registry.

This module stores research metadata and caller-computed diagnostic reports only.
It never fetches market data, fits models, selects strategies, or places orders.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

from ..db import get_connection, now_ts

_ALLOWED_STATUSES = {"registered", "running", "completed", "rejected", "discarded", "selected"}
_ALLOWED_DIAGNOSTICS = {
    "walk_forward",
    "benchmark_relative",
    "active_return_bootstrap",
    "backtest_overfitting",
    "deflated_sharpe",
}
_TRANSITIONS = {
    "registered": {"running", "rejected", "discarded"},
    "running": {"completed", "rejected", "discarded"},
    "completed": {"selected", "rejected", "discarded"},
    "selected": {"discarded"},
    "rejected": set(),
    "discarded": set(),
}
_EXPECTED_DIAGNOSTICS = tuple(sorted(_ALLOWED_DIAGNOSTICS))


def _canonical_json(value: Any, field_name: str) -> str:
    try:
        return json.dumps(
            value, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False, allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must contain finite JSON-compatible values") from exc


def _decode(value: str) -> Any:
    return json.loads(value)


def ensure_registry_schema() -> None:
    """Create registry tables and immutability triggers idempotently."""
    with get_connection() as con:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS research_experiments (
                experiment_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                objective TEXT NOT NULL DEFAULT '',
                metadata_json TEXT NOT NULL,
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS research_trials (
                trial_id TEXT PRIMARY KEY,
                experiment_id TEXT NOT NULL,
                strategy_key TEXT NOT NULL,
                strategy_version TEXT NOT NULL,
                parameters_json TEXT NOT NULL,
                universe_json TEXT NOT NULL,
                data_provenance_json TEXT NOT NULL,
                code_revision TEXT NOT NULL DEFAULT '',
                fingerprint_sha256 TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                UNIQUE(experiment_id, fingerprint_sha256),
                FOREIGN KEY(experiment_id) REFERENCES research_experiments(experiment_id)
            );
            CREATE INDEX IF NOT EXISTS idx_research_trials_experiment
                ON research_trials(experiment_id, created_at);
            CREATE TABLE IF NOT EXISTS research_trial_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                trial_id TEXT NOT NULL,
                status TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                metadata_json TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                FOREIGN KEY(trial_id) REFERENCES research_trials(trial_id)
            );
            CREATE INDEX IF NOT EXISTS idx_research_trial_events_latest
                ON research_trial_events(trial_id, event_id DESC);
            CREATE TABLE IF NOT EXISTS research_experiment_evaluations (
                evaluation_id TEXT PRIMARY KEY,
                experiment_id TEXT NOT NULL,
                diagnostic TEXT NOT NULL,
                trial_ids_json TEXT NOT NULL,
                report_json TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                FOREIGN KEY(experiment_id) REFERENCES research_experiments(experiment_id)
            );
            CREATE INDEX IF NOT EXISTS idx_research_evaluations_latest
                ON research_experiment_evaluations(experiment_id, diagnostic, created_at DESC);
            CREATE TRIGGER IF NOT EXISTS research_experiments_no_update
                BEFORE UPDATE ON research_experiments
                BEGIN SELECT RAISE(ABORT, 'research experiment records are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS research_experiments_no_delete
                BEFORE DELETE ON research_experiments
                BEGIN SELECT RAISE(ABORT, 'research experiment records are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS research_trials_no_update
                BEFORE UPDATE ON research_trials
                BEGIN SELECT RAISE(ABORT, 'research trial records are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS research_trials_no_delete
                BEFORE DELETE ON research_trials
                BEGIN SELECT RAISE(ABORT, 'research trial records are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS research_trial_events_no_update
                BEFORE UPDATE ON research_trial_events
                BEGIN SELECT RAISE(ABORT, 'research trial events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS research_trial_events_no_delete
                BEFORE DELETE ON research_trial_events
                BEGIN SELECT RAISE(ABORT, 'research trial events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS research_evaluations_no_update
                BEFORE UPDATE ON research_experiment_evaluations
                BEGIN SELECT RAISE(ABORT, 'research evaluations are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS research_evaluations_no_delete
                BEFORE DELETE ON research_experiment_evaluations
                BEGIN SELECT RAISE(ABORT, 'research evaluations are append-only'); END;
            """
        )


def create_experiment(
    name: str, objective: str = "", metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not isinstance(name, str) or not name.strip():
        raise ValueError("experiment name is required")
    metadata_json = _canonical_json(metadata or {}, "metadata")
    ensure_registry_schema()
    experiment_id = str(uuid.uuid4())
    created_at = now_ts()
    with get_connection() as con:
        con.execute(
            """INSERT INTO research_experiments
               (experiment_id, name, objective, metadata_json, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            (experiment_id, name.strip(), str(objective or ""), metadata_json, created_at),
        )
    return get_experiment(experiment_id)


def register_trial(
    experiment_id: str,
    strategy_key: str,
    strategy_version: str,
    parameters: dict[str, Any],
    universe: dict[str, Any],
    data_provenance: dict[str, Any],
    code_revision: str = "",
) -> dict[str, Any]:
    required = {
        "strategy_key": strategy_key,
        "strategy_version": strategy_version,
    }
    if any(not isinstance(v, str) or not v.strip() for v in required.values()):
        raise ValueError("strategy_key and strategy_version are required")
    if not isinstance(parameters, dict) or not isinstance(universe, dict) or not isinstance(data_provenance, dict):
        raise ValueError("parameters, universe, and data_provenance must be JSON objects")
    parameters_json = _canonical_json(parameters, "parameters")
    universe_json = _canonical_json(universe, "universe")
    provenance_json = _canonical_json(data_provenance, "data_provenance")
    fingerprint_payload = {
        "strategy_key": strategy_key.strip(),
        "strategy_version": strategy_version.strip(),
        "parameters": _decode(parameters_json),
        "universe": _decode(universe_json),
        "data_provenance": _decode(provenance_json),
        "code_revision": str(code_revision or "").strip(),
    }
    fingerprint = hashlib.sha256(
        _canonical_json(fingerprint_payload, "fingerprint payload").encode("utf-8")
    ).hexdigest()
    ensure_registry_schema()
    created_at = now_ts()
    with get_connection() as con:
        experiment = con.execute(
            "SELECT experiment_id FROM research_experiments WHERE experiment_id = ?",
            (experiment_id,),
        ).fetchone()
        if experiment is None:
            raise ValueError("experiment_id does not exist")
        existing = con.execute(
            """SELECT trial_id FROM research_trials
               WHERE experiment_id = ? AND fingerprint_sha256 = ?""",
            (experiment_id, fingerprint),
        ).fetchone()
        if existing:
            return get_trial(existing["trial_id"])
        trial_id = str(uuid.uuid4())
        con.execute(
            """INSERT INTO research_trials
               (trial_id, experiment_id, strategy_key, strategy_version,
                parameters_json, universe_json, data_provenance_json,
                code_revision, fingerprint_sha256, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                trial_id, experiment_id, strategy_key.strip(), strategy_version.strip(),
                parameters_json, universe_json, provenance_json,
                str(code_revision or "").strip(), fingerprint, created_at,
            ),
        )
        con.execute(
            """INSERT INTO research_trial_events
               (trial_id, status, note, metadata_json, created_at)
               VALUES (?, 'registered', 'trial registered', '{}', ?)""",
            (trial_id, created_at),
        )
    return get_trial(trial_id)


def _latest_status(con, trial_id: str) -> str:
    row = con.execute(
        """SELECT status FROM research_trial_events
           WHERE trial_id = ? ORDER BY event_id DESC LIMIT 1""",
        (trial_id,),
    ).fetchone()
    return row["status"] if row else "unknown"


def append_trial_event(
    trial_id: str, status: str, note: str = "",
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if status not in _ALLOWED_STATUSES:
        raise ValueError(f"status must be one of: {', '.join(sorted(_ALLOWED_STATUSES))}")
    metadata_json = _canonical_json(metadata or {}, "metadata")
    ensure_registry_schema()
    with get_connection() as con:
        trial = con.execute(
            "SELECT experiment_id FROM research_trials WHERE trial_id = ?", (trial_id,)
        ).fetchone()
        if trial is None:
            raise ValueError("trial_id does not exist")
        current = _latest_status(con, trial_id)
        if status not in _TRANSITIONS.get(current, set()):
            raise ValueError(f"invalid trial status transition: {current} -> {status}")
        if status == "selected":
            selected = con.execute(
                """SELECT t.trial_id FROM research_trials t
                   JOIN research_trial_events e ON e.trial_id = t.trial_id
                   WHERE t.experiment_id = ?
                     AND e.event_id = (
                       SELECT MAX(e2.event_id) FROM research_trial_events e2
                       WHERE e2.trial_id = t.trial_id
                     )
                     AND e.status = 'selected'""",
                (trial["experiment_id"],),
            ).fetchone()
            if selected:
                raise ValueError("experiment already has a selected trial; deselect it before selecting another")
        con.execute(
            """INSERT INTO research_trial_events
               (trial_id, status, note, metadata_json, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            (trial_id, status, str(note or ""), metadata_json, now_ts()),
        )
    return get_trial(trial_id)


def record_evaluation(
    experiment_id: str, diagnostic: str, trial_ids: list[str],
    report: dict[str, Any],
) -> dict[str, Any]:
    if diagnostic not in _ALLOWED_DIAGNOSTICS:
        raise ValueError(f"diagnostic must be one of: {', '.join(sorted(_ALLOWED_DIAGNOSTICS))}")
    if not isinstance(trial_ids, list) or not trial_ids or len(set(trial_ids)) != len(trial_ids):
        raise ValueError("trial_ids must be a non-empty list of unique trial IDs")
    if not isinstance(report, dict):
        raise ValueError("report must be a JSON object")
    trial_ids_json = _canonical_json(sorted(trial_ids), "trial_ids")
    report_json = _canonical_json(report, "report")
    ensure_registry_schema()
    with get_connection() as con:
        experiment = con.execute(
            "SELECT experiment_id FROM research_experiments WHERE experiment_id = ?",
            (experiment_id,),
        ).fetchone()
        if experiment is None:
            raise ValueError("experiment_id does not exist")
        placeholders = ",".join("?" for _ in trial_ids)
        rows = con.execute(
            f"""SELECT trial_id FROM research_trials
                WHERE experiment_id = ? AND trial_id IN ({placeholders})""",
            (experiment_id, *trial_ids),
        ).fetchall()
        if len(rows) != len(trial_ids):
            raise ValueError("every trial_id must belong to the specified experiment")
        evaluation_id = str(uuid.uuid4())
        created_at = now_ts()
        con.execute(
            """INSERT INTO research_experiment_evaluations
               (evaluation_id, experiment_id, diagnostic, trial_ids_json, report_json, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (evaluation_id, experiment_id, diagnostic, trial_ids_json, report_json, created_at),
        )
    return {
        "evaluation_id": evaluation_id,
        "experiment_id": experiment_id,
        "diagnostic": diagnostic,
        "trial_ids": sorted(trial_ids),
        "created_at": created_at,
        "append_only": True,
    }


def get_trial(trial_id: str) -> dict[str, Any]:
    ensure_registry_schema()
    with get_connection() as con:
        row = con.execute(
            "SELECT * FROM research_trials WHERE trial_id = ?", (trial_id,)
        ).fetchone()
        if row is None:
            raise ValueError("trial_id does not exist")
        events = con.execute(
            """SELECT event_id, status, note, metadata_json, created_at
               FROM research_trial_events WHERE trial_id = ? ORDER BY event_id""",
            (trial_id,),
        ).fetchall()
        result = dict(row)
        result["parameters"] = _decode(result.pop("parameters_json"))
        result["universe"] = _decode(result.pop("universe_json"))
        result["data_provenance"] = _decode(result.pop("data_provenance_json"))
        result["events"] = [
            {
                "event_id": event["event_id"],
                "status": event["status"],
                "note": event["note"],
                "metadata": _decode(event["metadata_json"]),
                "created_at": event["created_at"],
            }
            for event in events
        ]
        result["status"] = events[-1]["status"] if events else "unknown"
        result["fingerprint_algorithm"] = "sha256_canonical_json_v1"
        return result


def get_experiment(experiment_id: str) -> dict[str, Any]:
    ensure_registry_schema()
    with get_connection() as con:
        row = con.execute(
            "SELECT * FROM research_experiments WHERE experiment_id = ?", (experiment_id,)
        ).fetchone()
        if row is None:
            raise ValueError("experiment_id does not exist")
        trials = con.execute(
            """SELECT t.trial_id, t.strategy_key, t.strategy_version,
                      t.fingerprint_sha256, t.created_at,
                      (SELECT e.status FROM research_trial_events e
                       WHERE e.trial_id = t.trial_id ORDER BY e.event_id DESC LIMIT 1) AS status
               FROM research_trials t WHERE t.experiment_id = ?
               ORDER BY t.created_at, t.trial_id""",
            (experiment_id,),
        ).fetchall()
        result = dict(row)
        result["metadata"] = _decode(result.pop("metadata_json"))
        result["trials"] = [dict(item) for item in trials]
        return result


def list_experiments(limit: int = 50) -> list[dict[str, Any]]:
    ensure_registry_schema()
    with get_connection() as con:
        rows = con.execute(
            """SELECT e.experiment_id, e.name, e.objective, e.created_at,
                      COUNT(t.trial_id) AS trial_count
               FROM research_experiments e
               LEFT JOIN research_trials t ON t.experiment_id = e.experiment_id
               GROUP BY e.experiment_id
               ORDER BY e.created_at DESC LIMIT ?""",
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]


def get_governance_report(experiment_id: str) -> dict[str, Any]:
    experiment = get_experiment(experiment_id)
    ensure_registry_schema()
    with get_connection() as con:
        trials = con.execute(
            """SELECT t.trial_id,
                      (SELECT e.status FROM research_trial_events e
                       WHERE e.trial_id = t.trial_id ORDER BY e.event_id DESC LIMIT 1) AS status
               FROM research_trials t WHERE t.experiment_id = ?""",
            (experiment_id,),
        ).fetchall()
        evaluations = con.execute(
            """SELECT evaluation_id, diagnostic, trial_ids_json, report_json, created_at
               FROM research_experiment_evaluations
               WHERE experiment_id = ?
               ORDER BY created_at DESC, evaluation_id DESC""",
            (experiment_id,),
        ).fetchall()
    trial_ids = {row["trial_id"] for row in trials}
    statuses: dict[str, int] = {}
    for row in trials:
        statuses[row["status"] or "unknown"] = statuses.get(row["status"] or "unknown", 0) + 1
    latest: dict[str, dict[str, Any]] = {}
    for row in evaluations:
        if row["diagnostic"] not in latest:
            covered = _decode(row["trial_ids_json"])
            latest[row["diagnostic"]] = {
                "evaluation_id": row["evaluation_id"],
                "created_at": row["created_at"],
                "trial_ids": covered,
                "trial_coverage_count": len(covered),
                "trial_coverage_ratio": round(len(set(covered) & trial_ids) / len(trial_ids), 4) if trial_ids else 0.0,
                "report": _decode(row["report_json"]),
            }
    selected_count = statuses.get("selected", 0)
    unresolved_count = statuses.get("registered", 0) + statuses.get("running", 0)
    checks = {
        "exactly_one_selected_trial": selected_count == 1,
        "no_unresolved_trials": unresolved_count == 0,
        "pbo_covers_all_registered_trials": (
            "backtest_overfitting" in latest
            and set(latest["backtest_overfitting"]["trial_ids"]) == trial_ids
        ),
        "dsr_covers_all_registered_trials": (
            "deflated_sharpe" in latest
            and set(latest["deflated_sharpe"]["trial_ids"]) == trial_ids
        ),
        "walk_forward_includes_selected_trial": (
            "walk_forward" in latest
            and bool(set(latest["walk_forward"]["trial_ids"]) & {
                row["trial_id"] for row in trials if row["status"] == "selected"
            })
        ),
        "benchmark_analysis_includes_selected_trial": (
            "benchmark_relative" in latest
            and bool(set(latest["benchmark_relative"]["trial_ids"]) & {
                row["trial_id"] for row in trials if row["status"] == "selected"
            })
        ),
        "bootstrap_analysis_includes_selected_trial": (
            "active_return_bootstrap" in latest
            and bool(set(latest["active_return_bootstrap"]["trial_ids"]) & {
                row["trial_id"] for row in trials if row["status"] == "selected"
            })
        ),
    }
    return {
        "experiment": experiment,
        "trial_count": len(trials),
        "status_counts": statuses,
        "selected_trial_ids": [row["trial_id"] for row in trials if row["status"] == "selected"],
        "latest_diagnostics": latest,
        "required_diagnostics": list(_EXPECTED_DIAGNOSTICS),
        "missing_diagnostics": [name for name in _EXPECTED_DIAGNOSTICS if name not in latest],
        "governance_checks": checks,
        "research_governance_ready": bool(trials) and all(checks.values()),
        "limitations": [
            "Diagnostic reports are caller-computed snapshots; this registry does not independently reproduce or verify their calculations.",
            "A trial fingerprint identifies the supplied strategy/version/parameters/universe/data provenance/code revision; it cannot prove the source data or code revision is authentic.",
            "PBO and DSR coverage checks only verify trial IDs attached to the report, not whether every attempted variant was disclosed.",
            "Governance readiness is a completeness checklist, not a profitability finding, deployment approval, or trading recommendation.",
        ],
        "paper_trading": True,
        "live_execution_enabled": False,
    }



def evaluate_and_record_walk_forward(
    experiment_id: str,
    trial_id: str,
    folds: list[dict[str, Any]],
    *,
    holdout: dict[str, Any] | None = None,
    periods_per_year: int = 252,
) -> dict[str, Any]:
    """Compute and persist walk-forward diagnostics for one completed registry trial.

    The diagnostic is computed by the backend evaluator; callers cannot submit
    an arbitrary report through this workflow. Trial definitions and source data
    remain immutable, and the evaluation is appended as a new snapshot.
    """
    trial = get_trial(trial_id)
    if trial["experiment_id"] != experiment_id:
        raise ValueError("trial_id does not belong to the specified experiment")
    if trial["status"] not in {"completed", "selected"}:
        raise ValueError("walk-forward evaluation requires a completed or selected trial")

    # Import locally to keep the registry's storage primitives independent.
    from .research_evaluation import evaluate_out_of_sample_folds

    report = evaluate_out_of_sample_folds(
        folds, holdout=holdout, periods_per_year=periods_per_year
    )
    evaluation = record_evaluation(
        experiment_id, "walk_forward", [trial_id], report
    )
    return {
        "evaluation": evaluation,
        "report": report,
        "trial_status_at_evaluation": trial["status"],
        "computed_by_backend": True,
        "source_observations_modified": False,
        "paper_trading": True,
        "live_execution_enabled": False,
    }


def evaluate_and_record_benchmark_relative(
    experiment_id: str,
    trial_id: str,
    folds: list[dict[str, Any]],
    *,
    periods_per_year: int = 252,
) -> dict[str, Any]:
    """Compute paired benchmark-relative OOS metrics and append a registry snapshot."""
    trial = get_trial(trial_id)
    if trial["experiment_id"] != experiment_id:
        raise ValueError("trial_id does not belong to the specified experiment")
    if trial["status"] not in {"completed", "selected"}:
        raise ValueError("benchmark-relative evaluation requires a completed or selected trial")

    from .benchmark_research import evaluate_benchmark_relative_performance

    report = evaluate_benchmark_relative_performance(
        folds, periods_per_year=periods_per_year
    )
    evaluation = record_evaluation(
        experiment_id, "benchmark_relative", [trial_id], report
    )
    return {
        "evaluation": evaluation,
        "report": report,
        "trial_status_at_evaluation": trial["status"],
        "computed_by_backend": True,
        "source_observations_modified": False,
        "paper_trading": True,
        "live_execution_enabled": False,
    }


def _experiment_trials_with_status(experiment_id: str) -> list[dict[str, Any]]:
    """Return registered trial IDs and their latest lifecycle status."""
    experiment = get_experiment(experiment_id)
    del experiment
    with get_connection() as con:
        rows = con.execute(
            """SELECT t.trial_id,
                      (SELECT e.status FROM research_trial_events e
                       WHERE e.trial_id = t.trial_id ORDER BY e.event_id DESC LIMIT 1) AS status
               FROM research_trials t WHERE t.experiment_id = ?
               ORDER BY t.created_at, t.trial_id""",
            (experiment_id,),
        ).fetchall()
    return [{"trial_id": row["trial_id"], "status": row["status"] or "unknown"} for row in rows]


def evaluate_and_record_active_return_bootstrap(
    experiment_id: str,
    trial_id: str,
    folds: list[dict[str, Any]],
    *,
    block_length: int = 5,
    bootstrap_samples: int = 2000,
    confidence_level: float = 0.95,
    seed: int = 7,
) -> dict[str, Any]:
    """Compute paired active-return bootstrap uncertainty and persist its snapshot."""
    trial = get_trial(trial_id)
    if trial["experiment_id"] != experiment_id:
        raise ValueError("trial_id does not belong to the specified experiment")
    if trial["status"] not in {"completed", "selected"}:
        raise ValueError("active-return bootstrap requires a completed or selected trial")
    from .oos_bootstrap import evaluate_active_return_bootstrap
    report = evaluate_active_return_bootstrap(
        folds, block_length=block_length, bootstrap_samples=bootstrap_samples,
        confidence_level=confidence_level, seed=seed,
    )
    evaluation = record_evaluation(experiment_id, "active_return_bootstrap", [trial_id], report)
    return {
        "evaluation": evaluation, "report": report,
        "trial_status_at_evaluation": trial["status"],
        "computed_by_backend": True, "source_observations_modified": False,
        "paper_trading": True, "live_execution_enabled": False,
    }


def evaluate_and_record_backtest_overfitting(
    experiment_id: str,
    observations: list[dict[str, Any]],
    *,
    slices: int = 8,
    selection_metric: str = "sharpe",
    max_partitions: int = 10000,
) -> dict[str, Any]:
    """Compute CSCV/PBO over the exact registered trial universe and persist it."""
    trials = _experiment_trials_with_status(experiment_id)
    if len(trials) < 2:
        raise ValueError("PBO requires at least two registered experiment trials")
    expected_ids = {item["trial_id"] for item in trials}
    if not isinstance(observations, list) or not observations:
        raise ValueError("observations must be a non-empty list")
    for row in observations:
        if not isinstance(row, dict) or not isinstance(row.get("returns"), dict):
            raise ValueError("each PBO observation must contain a returns mapping keyed by trial_id")
        if set(row["returns"]) != expected_ids:
            raise ValueError("each PBO observation must contain exactly every registered trial_id")
    if any(item["status"] in {"registered", "running", "unknown"} for item in trials):
        raise ValueError("PBO requires every registered trial to have a terminal research status")
    from .backtest_overfitting import evaluate_probability_of_backtest_overfitting
    report = evaluate_probability_of_backtest_overfitting(
        observations, slices=slices, selection_metric=selection_metric,
        max_partitions=max_partitions,
    )
    trial_ids = sorted(expected_ids)
    evaluation = record_evaluation(experiment_id, "backtest_overfitting", trial_ids, report)
    return {
        "evaluation": evaluation, "report": report,
        "trial_statuses_included": {item["trial_id"]: item["status"] for item in trials},
        "computed_by_backend": True, "complete_registered_trial_universe": True,
        "source_observations_modified": False,
        "paper_trading": True, "live_execution_enabled": False,
    }


def evaluate_and_record_deflated_sharpe(
    experiment_id: str,
    observations: list[dict[str, Any]],
    *,
    effective_trial_count: int | None = None,
    risk_free_rate_pct: float = 0.0,
) -> dict[str, Any]:
    """Compute DSR from the selected trial and complete terminal registry."""
    trials = _experiment_trials_with_status(experiment_id)
    if len(trials) < 2:
        raise ValueError("Deflated Sharpe requires at least two registered experiment trials")
    if any(item["status"] not in {"selected", "discarded", "rejected"} for item in trials):
        raise ValueError("Deflated Sharpe requires exactly one selected trial and all other trials discarded or rejected")
    selected = [item for item in trials if item["status"] == "selected"]
    if len(selected) != 1:
        raise ValueError("Deflated Sharpe requires exactly one selected trial")
    from .deflated_sharpe import evaluate_deflated_sharpe_ratio
    report = evaluate_deflated_sharpe_ratio(
        observations, trials, effective_trial_count=effective_trial_count,
        risk_free_rate_pct=risk_free_rate_pct,
    )
    if report["selected_trial_id"] != selected[0]["trial_id"]:
        raise ValueError("selected trial identity did not match the registry")
    trial_ids = sorted(item["trial_id"] for item in trials)
    evaluation = record_evaluation(experiment_id, "deflated_sharpe", trial_ids, report)
    return {
        "evaluation": evaluation, "report": report,
        "selected_trial_id": selected[0]["trial_id"],
        "computed_by_backend": True, "complete_registered_trial_universe": True,
        "source_observations_modified": False,
        "paper_trading": True, "live_execution_enabled": False,
    }
