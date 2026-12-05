# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""Firestore adapter implementing the same ClaimStore interface (live path only)."""

from __future__ import annotations

from typing import Any

from claimsdesk.domain.models import ClaimRecord
from claimsdesk.store.base import ALLOWED_DECISIONS


class FirestoreClaimStore:
    def __init__(self, collection: str = "claims", client: Any | None = None):
        if client is None:  # pragma: no cover - needs GCP credentials
            from google.cloud import firestore

            client = firestore.Client()
        self._col = client.collection(collection)

    def save(self, record: ClaimRecord) -> None:
        data = record.model_dump(mode="json", exclude={"adjuster_decision", "adjuster_note"})
        self._col.document(record.claim_id).set(data, merge=True)

    def get(self, claim_id: str) -> ClaimRecord | None:
        snap = self._col.document(claim_id).get()
        return ClaimRecord.model_validate(snap.to_dict()) if snap.exists else None

    def list(self, limit: int = 100) -> list[ClaimRecord]:
        limit = max(1, min(int(limit), 500))
        docs = self._col.order_by("fraud_score", direction="DESCENDING").limit(limit).stream()
        return [ClaimRecord.model_validate(d.to_dict()) for d in docs]

    def record_decision(self, claim_id: str, decision: str, note: str | None) -> bool:
        if decision not in ALLOWED_DECISIONS:
            raise ValueError("decision not allowed")
        ref = self._col.document(claim_id)
        if not ref.get().exists:
            return False
        ref.update({"adjuster_decision": decision, "adjuster_note": (note or "")[:500] or None})
        return True
