"""Persistence and comparable-snapshot diagnostics for option-chain observations.

Snapshots are append-only. This module never updates candles or fabricates a
baseline: OI/price changes are emitted only when a prior verified observation
of the exact same contract is available within the caller's comparison window.
"""
from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any

from .derivatives import classify_price_oi_change
from ..db import get_connection


def _ensure_schema(con) -> None:
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS option_chain_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            underlying TEXT NOT NULL,
            expiry TEXT NOT NULL,
            spot REAL NOT NULL,
            provider TEXT NOT NULL,
            source TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            received_at TEXT NOT NULL,
            data_status TEXT NOT NULL,
            verified INTEGER NOT NULL,
            warnings_json TEXT NOT NULL,
            window_pcr REAL,
            pcr_scope TEXT,
            inserted_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_option_chain_snapshots_lookup
        ON option_chain_snapshots(underlying, expiry, received_at DESC, id DESC);

        CREATE TABLE IF NOT EXISTS option_contract_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            snapshot_id INTEGER NOT NULL,
            instrument_key TEXT NOT NULL,
            strike REAL NOT NULL,
            option_type TEXT NOT NULL CHECK(option_type IN ('CE', 'PE')),
            oi INTEGER NOT NULL,
            volume INTEGER NOT NULL,
            ltp REAL NOT NULL,
            bid REAL,
            ask REAL,
            FOREIGN KEY(snapshot_id) REFERENCES option_chain_snapshots(id),
            UNIQUE(snapshot_id, instrument_key)
        );
        CREATE INDEX IF NOT EXISTS idx_option_contract_snapshots_history
        ON option_contract_snapshots(instrument_key, snapshot_id DESC);
        """
    )


def persist_option_chain_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Append a normalized adapter response and return its database identity."""
    chain = snapshot.get("chain") or {}
    provenance = chain.get("provenance") or {}
    contracts = chain.get("contracts") or []
    required = ("underlying", "expiry", "spot")
    if any(chain.get(key) is None for key in required) or not contracts:
        raise ValueError("normalized option chain is incomplete")
    if not provenance.get("provider") or not provenance.get("source"):
        raise ValueError("option chain provenance is incomplete")

    with get_connection() as con:
        _ensure_schema(con)
        cursor = con.execute(
            """INSERT INTO option_chain_snapshots
            (underlying, expiry, spot, provider, source, observed_at, received_at,
             data_status, verified, warnings_json, window_pcr, pcr_scope, inserted_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                chain["underlying"], chain["expiry"], float(chain["spot"]),
                provenance["provider"], provenance["source"],
                provenance["observed_at"], provenance["received_at"],
                provenance.get("data_status", "unknown"),
                int(bool(provenance.get("verified"))),
                json.dumps(provenance.get("warnings") or []),
                snapshot.get("window_pcr"), snapshot.get("pcr_scope"),
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        snapshot_id = int(cursor.lastrowid)
        for contract in contracts:
            cp = contract.get("provenance") or {}
            if cp.get("instrument_key") != contract.get("instrument_key"):
                raise ValueError("contract provenance does not match instrument identity")
            con.execute(
                """INSERT INTO option_contract_snapshots
                (snapshot_id, instrument_key, strike, option_type, oi, volume, ltp, bid, ask)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    snapshot_id, contract["instrument_key"], float(contract["strike"]),
                    contract["option_type"], int(contract["oi"]), int(contract["volume"]),
                    float(contract["ltp"]), contract.get("bid"), contract.get("ask"),
                ),
            )
    return {
        "snapshot_id": snapshot_id,
        "underlying": chain["underlying"],
        "expiry": chain["expiry"],
        "contracts_saved": len(contracts),
        "received_at": provenance["received_at"],
        "paper_trading": True,
        "live_execution_enabled": False,
    }


def latest_option_chain_with_oi_changes(
    underlying: str,
    expiry: str | None = None,
    *,
    max_gap_seconds: int = 900,
    min_abs_change_pct: float = 0.0,
) -> dict[str, Any] | None:
    """Return latest persisted chain and per-contract deltas against prior snapshots.

    Comparison is exact-contract, same-underlying/expiry/provider/source, and
    requires both snapshots verified with a positive time gap no larger than
    max_gap_seconds. Percent changes use the previous snapshot as denominator.
    """
    if max_gap_seconds < 1 or max_gap_seconds > 86400:
        raise ValueError("max_gap_seconds must be between 1 and 86400")
    if min_abs_change_pct < 0 or min_abs_change_pct > 100:
        raise ValueError("min_abs_change_pct must be between 0 and 100")
    normalized = underlying.strip().upper()
    if not normalized:
        raise ValueError("underlying is required")

    with get_connection() as con:
        _ensure_schema(con)
        query = "SELECT * FROM option_chain_snapshots WHERE underlying=?"
        params: list[Any] = [normalized]
        if expiry:
            query += " AND expiry=?"
            params.append(expiry)
        query += " ORDER BY received_at DESC, id DESC LIMIT 1"
        header = con.execute(query, params).fetchone()
        if header is None:
            return None
        contracts = con.execute(
            "SELECT * FROM option_contract_snapshots WHERE snapshot_id=? ORDER BY strike, option_type",
            (header["id"],),
        ).fetchall()

        output_contracts = []
        for current in contracts:
            previous = con.execute(
                """SELECT c.oi, c.ltp, s.received_at, s.verified, s.data_status
                FROM option_contract_snapshots c
                JOIN option_chain_snapshots s ON s.id=c.snapshot_id
                WHERE c.instrument_key=? AND s.id<>? AND s.underlying=? AND s.expiry=?
                  AND s.provider=? AND s.source=? AND s.verified=1
                  AND s.data_status IN ('live', 'delayed')
                  AND s.received_at < ?
                ORDER BY s.received_at DESC, s.id DESC LIMIT 1""",
                (
                    current["instrument_key"], header["id"], header["underlying"],
                    header["expiry"], header["provider"], header["source"],
                    header["received_at"],
                ),
            ).fetchone()

            oi_change = oi_change_pct = price_change_pct = interval_seconds = None
            baseline_at = None
            comparable = False
            classification = "unclassified"
            if header["verified"] and header["data_status"] in {"live", "delayed"} and previous:
                current_at = datetime.fromisoformat(header["received_at"])
                previous_at = datetime.fromisoformat(previous["received_at"])
                interval_seconds = (current_at - previous_at).total_seconds()
                if 0 < interval_seconds <= max_gap_seconds:
                    comparable = True
                    baseline_at = previous["received_at"]
                    oi_change = int(current["oi"]) - int(previous["oi"])
                    if int(previous["oi"]) > 0:
                        oi_change_pct = oi_change / int(previous["oi"]) * 100.0
                    if float(previous["ltp"]) > 0:
                        price_change_pct = (
                            (float(current["ltp"]) - float(previous["ltp"]))
                            / float(previous["ltp"]) * 100.0
                        )
                    classification = classify_price_oi_change(
                        price_change_pct, oi_change_pct,
                        min_abs_change_pct=min_abs_change_pct,
                    )

            output_contracts.append({
                "instrument_key": current["instrument_key"],
                "strike": current["strike"],
                "option_type": current["option_type"],
                "oi": current["oi"],
                "volume": current["volume"],
                "ltp": current["ltp"],
                "bid": current["bid"],
                "ask": current["ask"],
                "oi_change": oi_change,
                "oi_change_pct": oi_change_pct,
                "price_change_pct": price_change_pct,
                "buildup_classification": classification,
                "comparison": {
                    "comparable": comparable,
                    "baseline_received_at": baseline_at,
                    "interval_seconds": interval_seconds,
                    "max_gap_seconds": max_gap_seconds,
                },
            })

    return {
        "snapshot_id": header["id"],
        "underlying": header["underlying"],
        "expiry": header["expiry"],
        "spot": header["spot"],
        "provider": header["provider"],
        "source": header["source"],
        "observed_at": header["observed_at"],
        "received_at": header["received_at"],
        "data_status": header["data_status"],
        "verified": bool(header["verified"]),
        "warnings": json.loads(header["warnings_json"]),
        "window_pcr": header["window_pcr"],
        "pcr_scope": header["pcr_scope"],
        "contracts": output_contracts,
        "comparison_policy": {
            "same_instrument_underlying_expiry_provider_source": True,
            "requires_verified_prior_snapshot": True,
            "max_gap_seconds": max_gap_seconds,
            "min_abs_change_pct": min_abs_change_pct,
        },
        "paper_trading": True,
        "live_execution_enabled": False,
    }


def list_stored_option_expiries(underlying: str, *, limit: int = 12) -> list[str]:
    """List distinct expiries with verified live/delayed stored observations."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 24:
        raise ValueError("limit must be between 1 and 24")
    normalized = underlying.strip().upper()
    if not normalized:
        raise ValueError("underlying is required")
    from zoneinfo import ZoneInfo

    today_ist = datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()
    with get_connection() as con:
        _ensure_schema(con)
        rows = con.execute(
            """SELECT expiry, MAX(received_at) AS latest_received
               FROM option_chain_snapshots
               WHERE underlying=? AND expiry>=? AND verified=1
                 AND data_status IN ('live', 'delayed')
               GROUP BY expiry
               ORDER BY expiry ASC
               LIMIT ?""",
            (normalized, today_ist, limit),
        ).fetchall()
    return [str(row["expiry"]) for row in rows]
