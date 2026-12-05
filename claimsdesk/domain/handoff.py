# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""Adjuster hand-off: claim ids, next actions and the record persisted for the dashboard."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from claimsdesk.domain.models import (
    AdjusterHandoff,
    ClaimRecord,
    CoverageDecision,
    DamageAssessment,
    FnolDraft,
    FraudAssessment,
    SubrogationAssessment,
)
from claimsdesk.guardrails.pii import mask_name


def make_claim_id(fnol: FnolDraft) -> str:
    seed = f"{fnol.policy_number}|{fnol.incident_date}|{fnol.vehicle_registration}|{fnol.narrative}"
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:6].upper()
    day = (fnol.incident_date.isoformat() if fnol.incident_date else "00000000").replace("-", "")
    return f"CLM-{day}-{digest}"


def next_actions(
    fnol: FnolDraft,
    damage: DamageAssessment | None,
    coverage: CoverageDecision | None,
    fraud: FraudAssessment | None,
    subrogation: SubrogationAssessment | None,
) -> list[str]:
    actions: list[str] = []
    if fraud and fraud.route == "siu_review":
        codes = ", ".join(s.code for s in fraud.signals)
        actions.append(f"Refer to SIU for review (signals: {codes}). Do not decline on score.")
    if coverage:
        if coverage.status == "not_covered":
            refs = sorted({c.clause_id for f in coverage.findings for c in f.citations})
            actions.append(f"Send coverage position letter citing clauses {', '.join(refs)}.")
        elif coverage.status == "refer":
            actions.append("Confirm the facts behind the referral before authorising payment.")
        elif fraud and fraud.route == "fast_track":
            actions.append(
                f"Authorise repair at an approved garage up to {coverage.payable:,.2f} USD."
            )
        elif fraud and fraud.route == "standard_review":
            actions.append("Desk-review the estimate and photos before authorising repair.")
    if str(fnol.incident_type) == "theft" and not fnol.police_report_number:
        actions.append("Request the police report number from the claimant.")
    if fnol.injuries_reported:
        actions.append("Open a bodily-injury reserve and call the claimant within 24 hours.")
    if damage and damage.total_loss_suspected:
        actions.append("Arrange a salvage valuation for a possible total loss.")
    if subrogation and subrogation.opportunity:
        actions.append(
            f"Issue the recovery notice to the insurer of {subrogation.third_party_plate}."
        )
    elif subrogation and subrogation.scenario in {"rear_end", "red_light", "parked_vehicle"}:
        actions.append("Ask the claimant for the other vehicle's plate or witness details.")
    if not actions:
        actions.append("Review the file and contact the claimant with an update.")
    return actions[:8]


def default_headline(
    fnol: FnolDraft,
    coverage: CoverageDecision | None,
    fraud: FraudAssessment | None,
) -> str:
    status = coverage.status.replace("_", " ") if coverage else "coverage pending"
    payable = f"payable {coverage.payable:,.2f} USD" if coverage else "no estimate"
    risk = f"fraud score {fraud.score:.0f} ({fraud.route.replace('_', ' ')})" if fraud else ""
    kind = str(fnol.incident_type or "incident").capitalize()
    return f"{kind} on {fnol.incident_date}: {status}, {payable}, {risk}".rstrip(", ")


def build_handoff(
    claim_id: str,
    fnol: FnolDraft,
    damage: DamageAssessment | None,
    coverage: CoverageDecision | None,
    fraud: FraudAssessment | None,
    subrogation: SubrogationAssessment | None,
    headline: str | None = None,
    extra_actions: list[str] | None = None,
) -> AdjusterHandoff:
    actions = next_actions(fnol, damage, coverage, fraud, subrogation)
    for a in extra_actions or []:
        if a and a not in actions and len(actions) < 8:
            actions.append(a)
    return AdjusterHandoff(
        claim_id=claim_id,
        headline=(headline or default_headline(fnol, coverage, fraud))[:240],
        coverage_status=coverage.status if coverage else "pending",
        payable=coverage.payable if coverage else 0.0,
        fraud_score=fraud.score if fraud else 0.0,
        route=fraud.route if fraud else "standard_review",
        subrogation=bool(subrogation and subrogation.opportunity),
        next_actions=actions,
    )


def to_record(fnol: FnolDraft, damage: DamageAssessment | None, handoff: AdjusterHandoff
              ) -> ClaimRecord:
    return ClaimRecord(
        claim_id=handoff.claim_id,
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
        policy_number=fnol.policy_number or "unknown",
        claimant_masked=mask_name(fnol.claimant_name or ""),
        incident_date=fnol.incident_date,  # type: ignore[arg-type]
        incident_type=str(fnol.incident_type or "other"),
        estimate_total=damage.estimate.total if damage else 0.0,
        coverage_status=handoff.coverage_status,
        payable=handoff.payable,
        fraud_score=handoff.fraud_score,
        route=handoff.route,
        subrogation=handoff.subrogation,
        headline=handoff.headline,
        next_actions=handoff.next_actions,
    )
