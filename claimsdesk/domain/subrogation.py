# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""Subrogation detector and recovery-notice drafting.

The detector reads the claimant's narrative and looks for the three scenarios where
liability usually sits clearly with the other party: being rear-ended, a third party
running a red light, and damage to a parked vehicle. Admissions by the claimant are
checked first so "I rear-ended a van" is not mistaken for a recovery.
"""

from __future__ import annotations

import re
from datetime import date

from claimsdesk.domain.models import (
    CoverageDecision,
    FnolDraft,
    RecoveryNotice,
    SubrogationAssessment,
)

_VEHICLE = r"(?:car|vehicle|van|truck|lorry|bus|suv|taxi|motorbike)"

AT_FAULT_PATTERNS = (
    rf"\bi (?:rear[- ]ended|hit|ran into|crashed into|bumped into|reversed into) "
    rf"(?:the|a|an|another) (?:parked )?{_VEHICLE}",
    r"\bi (?:ran|jumped|went through|ignored) (?:a|the) red",
    r"\bmy fault\b",
)

SCENARIO_PATTERNS: dict[str, tuple[str, ...]] = {
    "rear_end": (
        r"\brear[- ]ended\b",
        r"\b(?:hit|struck|crashed into|ran into|slammed into|bumped) (?:me|us|my car|my vehicle)"
        r" from behind\b",
        r"\b(?:hit|struck|ran into|crashed into|went into) the (?:back|rear) of my\b",
        r"\bpor detr[aá]s\b",
        r"\bpar derri[eè]re\b",
        r"पीछे से",
    ),
    "red_light": (
        r"\b(?:ran|jumped|went through|ignored|drove through) (?:a|the) red(?: light| signal)?\b",
        r"\bjumped the signal\b",
        r"\bsalt[oó] el sem[aá]foro\b",
        r"\bbr[uû]l[eé] (?:le|un) feu rouge\b",
    ),
    "parked_vehicle": (
        r"\b(?:while|when) (?:it was |my car was |the car was )?parked\b",
        r"\bwas parked\b",
        r"\bhit my parked\b",
        r"\bparked (?:car|vehicle) was (?:hit|struck|damaged|scraped)\b",
        r"\bestaba (?:aparcado|estacionado)\b",
        r"\b[eé]tait (?:gar[eé]e?|stationn[eé]e?)\b",
    ),
}


def detect_subrogation(fnol: FnolDraft) -> SubrogationAssessment:
    text = (fnol.narrative or "").lower()
    plate = fnol.third_party_plate
    for pat in AT_FAULT_PATTERNS:
        m = re.search(pat, text)
        if m:
            return SubrogationAssessment(
                opportunity=False,
                scenario="claimant_at_fault",
                liability_share=0.0,
                confidence="medium",
                evidence=[f'Claimant statement: "{m.group(0)}"'],
                third_party_plate=plate,
            )

    for scenario, patterns in SCENARIO_PATTERNS.items():
        evidence = [f'Narrative: "{m.group(0)}"' for p in patterns if (m := re.search(p, text))]
        if not evidence:
            continue
        if plate:
            evidence.append(f"Third-party vehicle identified ({plate}).")
        if fnol.police_report_number:
            evidence.append("Police report on file.")
        if plate and fnol.police_report_number:
            confidence = "high"
        elif plate:
            confidence = "medium"
        else:
            confidence = "low"
            evidence.append("Other party not identified; recovery depends on tracing them.")
        return SubrogationAssessment(
            opportunity=bool(plate),
            scenario=scenario,  # type: ignore[arg-type]
            liability_share=1.0,
            confidence=confidence,  # type: ignore[arg-type]
            evidence=evidence,
            third_party_plate=plate,
        )

    return SubrogationAssessment(
        opportunity=False,
        scenario="none",
        liability_share=0.0,
        confidence="low",
        evidence=["No third-party liability pattern found in the narrative."],
        third_party_plate=plate,
    )


_SCENARIO_TEXT = {
    "rear_end": "your insured's vehicle struck the rear of our policyholder's stationary or "
    "slowing vehicle",
    "red_light": "your insured's vehicle entered the junction against a red signal and collided "
    "with our policyholder's vehicle",
    "parked_vehicle": "your insured's vehicle struck our policyholder's lawfully parked and "
    "unattended vehicle",
}


def draft_recovery_notice(
    claim_id: str,
    fnol: FnolDraft,
    subrogation: SubrogationAssessment,
    coverage: CoverageDecision | None,
    gross_estimate: float,
    today: date,
) -> RecoveryNotice:
    """Draft a recovery demand. Raises ValueError when there is nothing to recover."""
    if not subrogation.opportunity or subrogation.scenario not in _SCENARIO_TEXT:
        raise ValueError("no subrogation opportunity on this claim")
    if coverage and coverage.status in {"covered", "partially_covered"}:
        amount = round(coverage.payable + coverage.deductible, 2)
    else:
        amount = round(gross_estimate, 2)
    plate = subrogation.third_party_plate or "unknown"
    what = _SCENARIO_TEXT[subrogation.scenario]
    scenario_label = subrogation.scenario.replace("_", " ")
    body = "\n".join([
        f"Date: {today.isoformat()}",
        f"Our reference: {claim_id}",
        f"Your insured vehicle: {plate}",
        "",
        "Dear Claims Team,",
        "",
        f"On {fnol.incident_date} at {fnol.incident_location}, {what}."
        " On the information available, we hold your insured fully responsible for this loss.",
        "",
        f"Larkspur Mutual has indemnified, or will indemnify, its policyholder and is exercising "
        f"its subrogation rights (Policy Wording PC-3, clause 7.1). We demand {amount:,.2f} USD, "
        "made up of our outlay and our policyholder's uninsured deductible.",
        "",
        "Supporting evidence: " + "; ".join(subrogation.evidence),
        "",
        "Please confirm within 30 days whether you accept liability. Repair invoices and photos "
        "are available on request.",
        "",
        "Recoveries Team, Larkspur Mutual (fictional)",
    ])
    return RecoveryNotice(
        claim_id=claim_id,
        addressed_to=f"Insurer of vehicle {plate}",
        subject=f"Subrogation demand - our ref {claim_id} - {scenario_label}",
        body=body,
        amount_demanded=amount,
    )
