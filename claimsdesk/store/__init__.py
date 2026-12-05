# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""Claim store factory."""

from __future__ import annotations

from claimsdesk.config import Settings
from claimsdesk.store.base import ALLOWED_DECISIONS, ClaimStore
from claimsdesk.store.sqlite_store import SqliteClaimStore


def make_store(settings: Settings) -> ClaimStore:
    if settings.store_backend == "firestore":
        from claimsdesk.store.firestore_store import FirestoreClaimStore

        return FirestoreClaimStore(settings.firestore_collection)
    return SqliteClaimStore(settings.sqlite_path)


__all__ = ["ALLOWED_DECISIONS", "ClaimStore", "SqliteClaimStore", "make_store"]
