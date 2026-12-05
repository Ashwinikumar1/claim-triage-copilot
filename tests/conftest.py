# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import dataclasses
import json
from datetime import date
from pathlib import Path

import pytest

from claimsdesk.config import load_settings
from claimsdesk.domain.models import Fnol
from claimsdesk.services import Services, set_services
from claimsdesk.store.sqlite_store import SqliteClaimStore

DATA = Path(__file__).resolve().parent.parent / "data"
TODAY = date(2026, 12, 5)


@pytest.fixture
def services() -> Services:
    settings = dataclasses.replace(
        load_settings(), data_dir=DATA, today_override=TODAY, live_vision=False,
        store_backend="sqlite",
    )
    svc = Services(settings, _store=SqliteClaimStore(":memory:"))
    set_services(svc)
    yield svc
    set_services(None)


@pytest.fixture
def sample_claims() -> list[dict]:
    return json.loads((DATA / "sample_claims.json").read_text())["claims"]


@pytest.fixture
def sample_fnols(sample_claims) -> dict[str, Fnol]:
    return {c["policy_number"]: Fnol.model_validate(c) for c in sample_claims}
