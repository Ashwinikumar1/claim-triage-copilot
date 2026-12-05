# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""Fraud-signal and subrogation tools."""

from __future__ import annotations

from typing import Any

from google.adk.tools import ToolContext

from claimsdesk import state_keys as sk
from claimsdesk.domain.fraud import score_claim
from claimsdesk.domain.models import CoverageDecision, DamageAssessment, SubrogationAssessment
from claimsdesk.domain.subrogation import detect_subrogation, draft_recovery_notice
from claimsdesk.services import get_services
from claimsdesk.tools._state import claim_id, error, load, load_fnol, ok, save


def score_fraud_signals(tool_context: ToolContext) -> dict[str, Any]:
    """Score the claim for fraud indicators and recommend a route.

    Checks late reporting, a recently started policy, prior claim frequency,
    narrative-versus-photo inconsistencies, theft without a police report and an
    unusually high estimate for the vehicle segment. Returns a 0-100 score, the
    reasons, and a route of fast_track, standard_review or siu_review. It never
    declines a claim.
    """
    services = get_services()
    fnol = load_fnol(tool_context)
    if not fnol.incident_date:
        return error("Incident date is needed before scoring.")
    policy = services.policies.get(fnol.policy_number or "")
    damage = load(tool_context, sk.DAMAGE, DamageAssessment)
    result = score_claim(fnol, policy, damage, services.segment_stats)
    save(tool_context, sk.FRAUD, result)
    return ok(result)


def detect_subrogation_opportunity(tool_context: ToolContext) -> dict[str, Any]:
    """Check the narrative for third-party liability we could recover from.

    Recognises being rear-ended, another driver running a red light, and damage
    to a parked vehicle, and spots admissions of fault by the claimant. Returns the
    scenario, liability share, confidence and evidence.
    """
    fnol = load_fnol(tool_context)
    if not fnol.narrative:
        return error("No narrative on the claim yet.")
    result = detect_subrogation(fnol)
    save(tool_context, sk.SUBROGATION, result)
    return ok(result)


def prepare_recovery_notice(tool_context: ToolContext) -> dict[str, Any]:
    """Draft a recovery (subrogation) demand letter to the at-fault party's insurer.

    Only works after `detect_subrogation_opportunity` found an opportunity with an
    identified third-party vehicle. The amount is our payable plus the
    policyholder's deductible, or the gross estimate if coverage is not settled.
    """
    services = get_services()
    fnol = load_fnol(tool_context)
    sub = load(tool_context, sk.SUBROGATION, SubrogationAssessment)
    if sub is None:
        return error("Run detect_subrogation_opportunity first.")
    if not sub.opportunity:
        return error("No recoverable third party on this claim.", scenario=sub.scenario)
    coverage = load(tool_context, sk.COVERAGE, CoverageDecision)
    damage = load(tool_context, sk.DAMAGE, DamageAssessment)
    notice = draft_recovery_notice(
        claim_id(tool_context, fnol), fnol, sub, coverage,
        damage.estimate.total if damage else 0.0, services.settings.today,
    )
    save(tool_context, sk.RECOVERY_NOTICE, notice)
    return ok(notice)
