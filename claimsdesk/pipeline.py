# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""Deterministic end-to-end claim processing without an LLM.

The agents call the same engines step by step through tools. This module chains them in
one go for batch seeding, regression tests and the dashboard demo.
"""

from __future__ import annotations

from dataclasses import dataclass

from claimsdesk.domain.coverage import CoverageInputs, evaluate_coverage, materials_from_table
from claimsdesk.domain.damage import AssessmentRequest, PhotoInput
from claimsdesk.domain.fraud import score_claim
from claimsdesk.domain.handoff import build_handoff, make_claim_id, to_record
from claimsdesk.domain.models import (
    AdjusterHandoff,
    CoverageDecision,
    DamageAssessment,
    Fnol,
    FraudAssessment,
    RecoveryNotice,
    SubrogationAssessment,
)
from claimsdesk.domain.subrogation import detect_subrogation, draft_recovery_notice
from claimsdesk.services import Services


@dataclass
class ClaimOutcome:
    claim_id: str
    damage: DamageAssessment
    coverage: CoverageDecision
    fraud: FraudAssessment
    subrogation: SubrogationAssessment
    notice: RecoveryNotice | None
    handoff: AdjusterHandoff


def process_claim(services: Services, fnol: Fnol, persist: bool = True) -> ClaimOutcome:
    claim_id = make_claim_id(fnol)
    policy = services.policies.get(fnol.policy_number or "")
    damage = services.assessor.assess(
        AssessmentRequest(
            narrative=fnol.narrative or "",
            incident_type=str(fnol.incident_type),
            make_model=fnol.vehicle_make_model or (policy.vehicle_make_model if policy else None),
            photos=[PhotoInput(ref=r) for r in fnol.photo_refs],
        )
    )
    coverage = evaluate_coverage(
        services.policies,
        CoverageInputs(fnol=fnol, damage=damage),
        materials_from_table(services.prices.raw["parts"]),
    )
    fraud = score_claim(fnol, policy, damage, services.segment_stats)
    subrogation = detect_subrogation(fnol)
    notice = None
    if subrogation.opportunity:
        notice = draft_recovery_notice(
            claim_id, fnol, subrogation, coverage, damage.estimate.total, services.settings.today
        )
    handoff = build_handoff(claim_id, fnol, damage, coverage, fraud, subrogation)
    if persist:
        services.store.save(to_record(fnol, damage, handoff))
    return ClaimOutcome(claim_id, damage, coverage, fraud, subrogation, notice, handoff)
