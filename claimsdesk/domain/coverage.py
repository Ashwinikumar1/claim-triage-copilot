# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""Coverage evaluation against a policy schedule and its wording, with clause citations.

Hard facts (policy period, product type, mechanical breakdown) produce a firm status.
Exclusions inferred from the narrative only ever produce "refer", because keyword
evidence is not good enough to take cover away from a customer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from claimsdesk.domain.models import (
    CoverageDecision,
    CoverageFinding,
    DamageAssessment,
    FnolDraft,
)
from claimsdesk.domain.policy import PolicyRepository

SECTION_BY_TYPE = {
    "collision": "3.1",
    "theft": "3.2",
    "fire": "3.3",
    "flood": "3.4",
    "vandalism": "3.5",
    "glass": "3.6",
}

EXCLUSION_PATTERNS: dict[str, tuple[str, ...]] = {
    "5.1": (r"\bracing\b", r"\bdrag race\b", r"\btrack day\b", r"\bspeed test"),
    "5.2": (r"\bdrunk\b", r"\bintoxicated\b", r"\bfew drinks\b", r"\bbeers?\b",
            r"\bover the limit\b", r"\balcohol\b"),
    "5.3": (r"\bno (driving )?licen[cs]e\b", r"\bunlicen[cs]ed\b",
            r"\bwithout a (driving )?licen[cs]e\b"),
    "5.4": (r"\bride-?hailing (?:trip|job|shift|fare)\b", r"\bdoing (?:paid )?deliveries\b",
            r"\bon (?:a|my) (?:paid )?delivery (?:shift|run)\b",
            r"\bcarrying a paying passenger\b", r"\bi was driving for (?:a )?ride-?hailing\b"),
}
_NEGATION = re.compile(r"\b(not|never|no|wasn't|weren't|didn't|hadn't)\b[\w\s']{0,28}$")


def detect_exclusions(narrative: str) -> list[str]:
    """Clause ids whose exclusion keywords appear un-negated in the narrative."""
    text = narrative.lower()
    hits: list[str] = []
    for clause_id, patterns in EXCLUSION_PATTERNS.items():
        for pat in patterns:
            for m in re.finditer(pat, text):
                prefix = text[max(0, m.start() - 40) : m.start()]
                if clause_id != "5.3" and _NEGATION.search(prefix):
                    continue
                hits.append(clause_id)
                break
            if clause_id in hits:
                break
    return hits


def metal_depreciation_rate(vehicle_age_years: int) -> float:
    for limit, rate in ((1, 0.05), (2, 0.10), (3, 0.15), (5, 0.25), (10, 0.35)):
        if vehicle_age_years < limit:
            return rate
    return 0.40


@dataclass
class CoverageInputs:
    fnol: FnolDraft
    damage: DamageAssessment | None


def evaluate_coverage(
    repo: PolicyRepository, inputs: CoverageInputs, price_materials: dict[str, str]
) -> CoverageDecision:
    """Decide cover for one claim.

    Args:
        repo: policy schedules and wordings.
        inputs: the FNOL and (optionally) the damage assessment.
        price_materials: part name -> material, from the price table, for depreciation.
    """
    fnol = inputs.fnol
    policy = repo.get(fnol.policy_number or "")
    if policy is None:
        return CoverageDecision(
            policy_number=fnol.policy_number or "unknown",
            status="refer",
            gross_estimate=0,
            depreciation=0,
            deductible=0,
            payable=0,
            add_ons_applied=[],
            findings=[CoverageFinding(statement="Policy not found in our records.", citations=[])],
        )

    def cite(*ids: str):
        return [repo.clause(policy, i).cite() for i in ids]

    findings: list[CoverageFinding] = []
    gross = inputs.damage.estimate.total if inputs.damage else 0.0
    incident_type = str(fnol.incident_type or "other")

    def decision(status, depreciation=0.0, deductible=0.0, payable=0.0, add_ons=None):
        return CoverageDecision(
            policy_number=policy.policy_number,
            status=status,
            gross_estimate=round(gross, 2),
            depreciation=round(depreciation, 2),
            deductible=round(deductible, 2),
            payable=round(payable, 2),
            add_ons_applied=add_ons or [],
            findings=findings,
        )

    # 1. Period of insurance.
    if fnol.incident_date and not policy.in_force_on(fnol.incident_date):
        findings.append(CoverageFinding(
            statement=(f"The incident on {fnol.incident_date} falls outside the policy period "
                       f"{policy.inception_date} to {policy.expiry_date}."),
            citations=cite("2.1"),
        ))
        return decision("not_covered")
    findings.append(CoverageFinding(
        statement=f"Policy was in force on the incident date ({fnol.incident_date}).",
        citations=cite("2.1"),
    ))

    # 2. Vehicle match.
    if fnol.vehicle_registration and (
        fnol.vehicle_registration.replace(" ", "") != policy.vehicle_registration.replace(" ", "")
    ):
        findings.append(CoverageFinding(
            statement="The reported vehicle does not match the vehicle on the schedule.",
            citations=cite("1.1"),
        ))
        return decision("refer")

    # 3. Product type.
    if policy.product == "TP":
        findings.append(CoverageFinding(
            statement=("This is a third-party only policy: damage to the insured vehicle is not "
                       "covered, but liability to other people is."),
            citations=cite("4.2", "4.1"),
        ))
        return decision("not_covered")

    # 4. Mechanical breakdown.
    if incident_type == "mechanical":
        findings.append(CoverageFinding(
            statement="Mechanical or electrical breakdown is excluded.", citations=cite("5.6")
        ))
        return decision("not_covered")

    section = SECTION_BY_TYPE.get(incident_type)
    if section is None:
        findings.append(CoverageFinding(
            statement="The incident type needs an adjuster to map it to a policy section.",
            citations=[],
        ))
        return decision("refer")
    findings.append(CoverageFinding(
        statement=f"{incident_type.capitalize()} damage is an insured event.",
        citations=cite(section),
    ))

    status = "covered"
    excluded_amount = 0.0
    add_ons_applied: list[str] = []

    # 5. Narrative-based exclusions: refer, never decline.
    narrative_excl = detect_exclusions(fnol.narrative or "")
    if policy.commercial_use and "5.4" in narrative_excl:
        narrative_excl.remove("5.4")
    if narrative_excl:
        status = "refer"
        findings.append(CoverageFinding(
            statement=("The description mentions circumstances that may fall under a general "
                       "exclusion. An adjuster must confirm the facts before any decision."),
            citations=cite(*narrative_excl),
        ))

    # 6. Engine water ingress.
    if inputs.damage and incident_type == "flood":
        engine_lines = [line for line in inputs.damage.estimate.lines if line.part == "engine"]
        if engine_lines:
            if "engine_protect" in policy.add_ons:
                add_ons_applied.append("engine_protect")
                findings.append(CoverageFinding(
                    statement="Engine damage from water ingress is covered by Engine Protect.",
                    citations=cite("6.3"),
                ))
            else:
                excluded_amount += sum(line.total for line in engine_lines)
                if status == "covered":
                    status = "partially_covered"
                findings.append(CoverageFinding(
                    statement=("Engine damage from water ingress is excluded without the Engine "
                               "Protect add-on; the rest of the flood damage is covered."),
                    citations=cite("5.5"),
                ))

    # 7. Theft needs a police report.
    if incident_type == "theft":
        if not fnol.police_report_number:
            findings.append(CoverageFinding(
                statement="A police report number is required before a theft claim is paid.",
                citations=cite("3.2"),
            ))
            status = "refer"
        gross = policy.sum_insured if not (inputs.damage and inputs.damage.parts) else gross

    # 8. Depreciation.
    depreciation = 0.0
    if inputs.damage and incident_type != "theft":
        policy_year_claims = sum(
            1 for c in policy.prior_claims
            if c.insurer == "larkspur" and policy.in_force_on(c.date)
        )
        if "zero_depreciation" in policy.add_ons and policy_year_claims < 2:
            add_ons_applied.append("zero_depreciation")
            findings.append(CoverageFinding(
                statement="Zero Depreciation applies, so replaced parts are paid in full.",
                citations=cite("6.1"),
            ))
        else:
            age = max(0, (fnol.incident_date.year if fnol.incident_date else 0)
                      - policy.vehicle_year)
            for line in inputs.damage.estimate.lines:
                if line.action != "replace" or line.parts_cost == 0:
                    continue
                if line.part == "engine" and excluded_amount:
                    continue
                material = price_materials.get(line.part, "metal")
                rate = {"plastic": 0.5, "glass": 0.0}.get(material, metal_depreciation_rate(age))
                depreciation += line.parts_cost * rate
            if depreciation:
                findings.append(CoverageFinding(
                    statement=(f"Depreciation of {depreciation:,.2f} is deducted from replaced "
                               f"parts for a {age}-year-old vehicle."),
                    citations=cite("1.3"),
                ))

    # 9. Deductible.
    deductible = policy.deductible
    if incident_type == "glass":
        deductible = round(policy.deductible * 0.25, 2)
        findings.append(CoverageFinding(
            statement=f"Glass-only claim: reduced deductible of {deductible:,.2f}.",
            citations=cite("3.6"),
        ))
    else:
        findings.append(CoverageFinding(
            statement=f"A deductible of {deductible:,.2f} applies to this incident.",
            citations=cite("1.2"),
        ))

    # 10. Late notification is a note, not a penalty.
    if fnol.incident_date and fnol.report_date:
        delay = (fnol.report_date - fnol.incident_date).days
        if delay > 7:
            findings.append(CoverageFinding(
                statement=(f"Reported {delay} days after the incident. This does not void cover "
                           "but may slow down the assessment."),
                citations=cite("2.2"),
            ))

    payable = max(0.0, gross - excluded_amount - depreciation - deductible)
    if policy.sum_insured and payable > policy.sum_insured:
        payable = policy.sum_insured
    if policy.sum_insured and gross > 0.75 * policy.sum_insured and incident_type != "theft":
        status = "refer"
        findings.append(CoverageFinding(
            statement="Estimate exceeds 75% of the sum insured: review as a possible total loss.",
            citations=cite("3.1"),
        ))
    return decision(status, depreciation, deductible, payable, add_ons_applied)


def materials_from_table(parts_spec: dict[str, dict]) -> dict[str, str]:
    return {name: spec["material"] for name, spec in parts_spec.items()}


def explain(decision: CoverageDecision) -> str:
    """Plain-text rendering with inline clause references, used by tools and the dashboard."""
    lines = [f"Coverage status: {decision.status.replace('_', ' ')}"]
    for f in decision.findings:
        refs = ", ".join(f"cl. {c.clause_id}" for c in f.citations)
        lines.append(f"- {f.statement}" + (f" [{refs}]" if refs else ""))
    lines.append(
        f"Gross {decision.gross_estimate:,.2f} | depreciation {decision.depreciation:,.2f} | "
        f"deductible {decision.deductible:,.2f} | payable {decision.payable:,.2f}"
    )
    return "\n".join(lines)
