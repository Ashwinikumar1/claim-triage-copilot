# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""Service container. Tools look dependencies up here so tests can swap in fakes."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property

from claimsdesk.config import Settings, load_settings
from claimsdesk.domain.damage import DamageAssessor, FakeDamageAssessor, GeminiDamageAssessor
from claimsdesk.domain.fraud import SegmentStats, load_segment_stats
from claimsdesk.domain.policy import PolicyRepository, load_policy_repository
from claimsdesk.domain.pricing import PriceTable, load_price_table
from claimsdesk.store.base import ClaimStore


@dataclass
class Services:
    settings: Settings
    _assessor: DamageAssessor | None = None
    _store: ClaimStore | None = None

    @cached_property
    def prices(self) -> PriceTable:
        return load_price_table(self.settings.data_dir)

    @cached_property
    def policies(self) -> PolicyRepository:
        return load_policy_repository(self.settings.data_dir)

    @cached_property
    def segment_stats(self) -> dict[str, SegmentStats]:
        return load_segment_stats(self.settings.data_dir)

    @property
    def assessor(self) -> DamageAssessor:
        if self._assessor is None:
            if self.settings.live_vision:
                self._assessor = GeminiDamageAssessor(self.prices, self.settings.vision_model)
            else:
                self._assessor = FakeDamageAssessor(self.prices)
        return self._assessor

    @property
    def store(self) -> ClaimStore:
        if self._store is None:
            from claimsdesk.store import make_store

            self._store = make_store(self.settings)
        return self._store


_current: Services | None = None


def get_services() -> Services:
    global _current
    if _current is None:
        _current = Services(load_settings())
    return _current


def set_services(services: Services | None) -> None:
    """Replace the process-wide services (tests use this to inject fakes)."""
    global _current
    _current = services
