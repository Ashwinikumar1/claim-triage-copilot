# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""SQLite claim store. Parameterised queries only."""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from claimsdesk.domain.models import ClaimRecord
from claimsdesk.store.base import ALLOWED_DECISIONS

_SCHEMA = """
CREATE TABLE IF NOT EXISTS claims (
    claim_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    policy_number TEXT NOT NULL,
    claimant_masked TEXT NOT NULL,
    incident_date TEXT NOT NULL,
    incident_type TEXT NOT NULL,
    estimate_total REAL NOT NULL,
    coverage_status TEXT NOT NULL,
    payable REAL NOT NULL,
    fraud_score REAL NOT NULL,
    route TEXT NOT NULL,
    subrogation INTEGER NOT NULL,
    headline TEXT NOT NULL,
    next_actions TEXT NOT NULL,
    adjuster_decision TEXT,
    adjuster_note TEXT
)
"""

_COLUMNS = (
    "claim_id", "created_at", "policy_number", "claimant_masked", "incident_date",
    "incident_type", "estimate_total", "coverage_status", "payable", "fraud_score", "route",
    "subrogation", "headline", "next_actions", "adjuster_decision", "adjuster_note",
)


class SqliteClaimStore:
    def __init__(self, path: Path | str):
        self.path = str(path)
        self._lock = threading.Lock()
        self._memory_conn = sqlite3.connect(":memory:", check_same_thread=False) \
            if self.path == ":memory:" else None
        with self._connect() as conn:
            conn.execute(_SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Yield a connection, commit on success, and close file-backed connections."""
        conn = self._memory_conn or sqlite3.connect(self.path, check_same_thread=False)
        try:
            with conn:
                yield conn
        finally:
            if self._memory_conn is None:
                conn.close()

    def save(self, record: ClaimRecord) -> None:
        row = record.model_dump(mode="json")
        row["subrogation"] = int(record.subrogation)
        row["next_actions"] = json.dumps(record.next_actions)
        placeholders = ", ".join("?" for _ in _COLUMNS)
        update = ", ".join(f"{c}=excluded.{c}" for c in _COLUMNS
                           if c not in {"claim_id", "adjuster_decision", "adjuster_note"})
        sql = (f"INSERT INTO claims ({', '.join(_COLUMNS)}) VALUES ({placeholders}) "  # noqa: S608
               f"ON CONFLICT(claim_id) DO UPDATE SET {update}")
        with self._lock, self._connect() as conn:
            conn.execute(sql, [row[c] for c in _COLUMNS])

    def _row_to_record(self, row: tuple) -> ClaimRecord:
        data = dict(zip(_COLUMNS, row, strict=True))
        data["subrogation"] = bool(data["subrogation"])
        data["next_actions"] = json.loads(data["next_actions"])
        return ClaimRecord.model_validate(data)

    def get(self, claim_id: str) -> ClaimRecord | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                f"SELECT {', '.join(_COLUMNS)} FROM claims WHERE claim_id = ?",  # noqa: S608
                (claim_id,),
            ).fetchone()
        return self._row_to_record(row) if row else None

    def list(self, limit: int = 100) -> list[ClaimRecord]:
        limit = max(1, min(int(limit), 500))
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                f"SELECT {', '.join(_COLUMNS)} FROM claims "  # noqa: S608
                "ORDER BY fraud_score DESC, created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [self._row_to_record(r) for r in rows]

    def record_decision(self, claim_id: str, decision: str, note: str | None) -> bool:
        if decision not in ALLOWED_DECISIONS:
            raise ValueError("decision not allowed")
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "UPDATE claims SET adjuster_decision = ?, adjuster_note = ? WHERE claim_id = ?",
                (decision, (note or "")[:500] or None, claim_id),
            )
        return cur.rowcount > 0
