"""Append-only execution-attempt tracking for registered research trials.

A trial is a strategy variant; a run is one concrete attempt to evaluate that
variant. Repeated runs therefore receive distinct run IDs without mutating the
trial fingerprint or manufacturing duplicate trial variants.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

from ..db import get_connection, now_ts
from .experiment_registry import get_trial

_RUN_STATUSES = {"registered", "running", "completed", "failed"}


def _json(value: Any) -> str:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("run metadata must contain finite JSON-compatible values") from exc


def ensure_run_schema() -> None:
    with get_connection() as con:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS research_trial_runs (
                run_id TEXT PRIMARY KEY,
                experiment_id TEXT NOT NULL,
                trial_id TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                FOREIGN KEY(experiment_id) REFERENCES research_experiments(experiment_id),
                FOREIGN KEY(trial_id) REFERENCES research_trials(trial_id)
            );
            CREATE INDEX IF NOT EXISTS idx_research_trial_runs_trial
                ON research_trial_runs(trial_id, created_at);
            CREATE TABLE IF NOT EXISTS research_trial_run_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL,
                status TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                metadata_json TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                FOREIGN KEY(run_id) REFERENCES research_trial_runs(run_id)
            );
            CREATE INDEX IF NOT EXISTS idx_research_trial_run_events_latest
                ON research_trial_run_events(run_id, event_id DESC);
            CREATE TRIGGER IF NOT EXISTS research_trial_runs_no_update
                BEFORE UPDATE ON research_trial_runs
                BEGIN SELECT RAISE(ABORT, 'research trial runs are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS research_trial_runs_no_delete
                BEFORE DELETE ON research_trial_runs
                BEGIN SELECT RAISE(ABORT, 'research trial runs are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS research_trial_run_events_no_update
                BEFORE UPDATE ON research_trial_run_events
                BEGIN SELECT RAISE(ABORT, 'research trial run events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS research_trial_run_events_no_delete
                BEFORE DELETE ON research_trial_run_events
                BEGIN SELECT RAISE(ABORT, 'research trial run events are append-only'); END;
            """
        )


def _append_event(con, run_id: str, status: str, note: str, metadata: dict[str, Any]) -> None:
    if status not in _RUN_STATUSES:
        raise ValueError("unsupported research run status")
    con.execute(
        """INSERT INTO research_trial_run_events
           (run_id, status, note, metadata_json, created_at)
           VALUES (?, ?, ?, ?, ?)""",
        (run_id, status, note, _json(metadata), now_ts()),
    )


def start_trial_run(experiment_id: str, trial_id: str, metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    trial = get_trial(trial_id)
    if trial["experiment_id"] != experiment_id:
        raise ValueError("trial_id does not belong to the specified experiment")
    if trial["status"] in {"rejected", "discarded"}:
        raise ValueError("cannot run a rejected or discarded trial")
    ensure_run_schema()
    run_id = str(uuid.uuid4())
    with get_connection() as con:
        _append_event(con, run_id, "registered", "research run registered", metadata or {})
        # The run row must exist before its append-only event rows.
        con.execute(
            "INSERT INTO research_trial_runs (run_id, experiment_id, trial_id, created_at) VALUES (?, ?, ?, ?)",
            (run_id, experiment_id, trial_id, now_ts()),
        )
        # Reorder the initial event after the parent insert for FK enforcement.
        con.execute("DELETE FROM research_trial_run_events WHERE run_id = ?", (run_id,))
        _append_event(con, run_id, "registered", "research run registered", metadata or {})
        _append_event(con, run_id, "running", "research run started", {})
    return get_trial_run(run_id)


def finish_trial_run(run_id: str, status: str, note: str = "", metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    if status not in {"completed", "failed"}:
        raise ValueError("run completion status must be completed or failed")
    ensure_run_schema()
    with get_connection() as con:
        row = con.execute(
            "SELECT status FROM research_trial_run_events WHERE run_id = ? ORDER BY event_id DESC LIMIT 1",
            (run_id,),
        ).fetchone()
        if row is None:
            raise ValueError("run_id does not exist")
        if row["status"] != "running":
            raise ValueError(f"invalid research run transition: {row['status']} -> {status}")
        _append_event(con, run_id, status, note, metadata or {})
    return get_trial_run(run_id)


def get_trial_run(run_id: str) -> dict[str, Any]:
    ensure_run_schema()
    with get_connection() as con:
        row = con.execute("SELECT * FROM research_trial_runs WHERE run_id = ?", (run_id,)).fetchone()
        if row is None:
            raise ValueError("run_id does not exist")
        events = con.execute(
            "SELECT event_id, status, note, metadata_json, created_at FROM research_trial_run_events WHERE run_id = ? ORDER BY event_id",
            (run_id,),
        ).fetchall()
    return {
        **dict(row),
        "status": events[-1]["status"] if events else "unknown",
        "events": [
            {"event_id": e["event_id"], "status": e["status"], "note": e["note"],
             "metadata": json.loads(e["metadata_json"]), "created_at": e["created_at"]}
            for e in events
        ],
        "append_only": True,
    }


def result_digest(result: dict[str, Any]) -> str:
    """Return a deterministic digest of a computed result without persisting its payload."""
    return hashlib.sha256(_json(result).encode("utf-8")).hexdigest()
