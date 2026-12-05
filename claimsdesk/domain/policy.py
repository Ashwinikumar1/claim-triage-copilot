# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""Policy schedules and clause-addressable policy wordings."""

from __future__ import annotations

import json
import re
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from claimsdesk.domain.models import Citation

_CLAUSE_RE = re.compile(r"^###\s+(\d+\.\d+)\s+(.+)$")


class PriorClaim(BaseModel):
    date: date
    type: str
    amount: float
    insurer: str


class Policy(BaseModel):
    policy_number: str
    holder_name: str
    product: Literal["PV", "TP"]
    wording: str
    vehicle_registration: str
    vehicle_make_model: str
    vehicle_year: int
    inception_date: date
    expiry_date: date
    deductible: float
    sum_insured: float
    commercial_use: bool
    add_ons: list[str]
    prior_claims: list[PriorClaim]

    def in_force_on(self, day: date) -> bool:
        return self.inception_date <= day <= self.expiry_date


class Clause(BaseModel):
    clause_id: str
    title: str
    text: str

    def cite(self, max_len: int = 180) -> Citation:
        excerpt = self.text if len(self.text) <= max_len else self.text[: max_len - 1] + "…"
        return Citation(clause_id=self.clause_id, title=self.title, excerpt=excerpt)


def parse_wording(markdown: str) -> dict[str, Clause]:
    """Split a policy wording into clauses keyed by their number (e.g. "5.2")."""
    clauses: dict[str, Clause] = {}
    current: tuple[str, str] | None = None
    buf: list[str] = []

    def flush() -> None:
        if current:
            clauses[current[0]] = Clause(
                clause_id=current[0], title=current[1], text=" ".join(buf).strip()
            )

    for line in markdown.splitlines():
        m = _CLAUSE_RE.match(line.strip())
        if m:
            flush()
            current, buf = (m.group(1), m.group(2).strip()), []
        elif line.startswith("## "):
            flush()
            current, buf = None, []
        elif current and line.strip():
            buf.append(line.strip())
    flush()
    return clauses


class PolicyRepository:
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        raw = json.loads((data_dir / "policies.json").read_text(encoding="utf-8"))
        self._policies = {p["policy_number"]: Policy.model_validate(p) for p in raw["policies"]}
        self._wordings: dict[str, dict[str, Clause]] = {}

    def get(self, policy_number: str) -> Policy | None:
        return self._policies.get(policy_number.strip().upper())

    def all(self) -> list[Policy]:
        return list(self._policies.values())

    def wording(self, code: str) -> dict[str, Clause]:
        if code not in self._wordings:
            if not re.fullmatch(r"[A-Z]{2}-\d+", code):
                raise ValueError("invalid wording code")
            path = self.data_dir / "policy_wordings" / f"{code}.md"
            self._wordings[code] = parse_wording(path.read_text(encoding="utf-8"))
        return self._wordings[code]

    def clause(self, policy: Policy, clause_id: str) -> Clause:
        return self.wording(policy.wording)[clause_id]


@lru_cache(maxsize=4)
def load_policy_repository(data_dir: Path) -> PolicyRepository:
    return PolicyRepository(data_dir)
