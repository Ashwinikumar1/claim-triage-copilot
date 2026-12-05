# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""Storage interface for claim records. SQLite locally, Firestore in the cloud."""

from __future__ import annotations

from typing import Literal, Protocol, runtime_checkable

from claimsdesk.domain.models import ClaimRecord

AdjusterDecision = Literal["approve_repair", "request_info", "refer_siu", "pursue_recovery"]
ALLOWED_DECISIONS: tuple[str, ...] = (
    "approve_repair",
    "request_info",
    "refer_siu",
    "pursue_recovery",
)


@runtime_checkable
class ClaimStore(Protocol):
    def save(self, record: ClaimRecord) -> None: ...

    def get(self, claim_id: str) -> ClaimRecord | None: ...

    def list(self, limit: int = 100) -> list[ClaimRecord]: ...

    def record_decision(self, claim_id: str, decision: str, note: str | None) -> bool: ...
