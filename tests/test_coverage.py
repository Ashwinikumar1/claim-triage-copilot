# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

from datetime import date

from claimsdesk.domain.coverage import (
    CoverageInputs,
    detect_exclusions,
    evaluate_coverage,
    materials_from_table,
    metal_depreciation_rate,
)
from claimsdesk.domain.damage import AssessmentRequest, PhotoInput
from claimsdesk.domain.models import FnolDraft
from claimsdesk.domain.policy import parse_wording


def _decide(services, fnol: FnolDraft):
    damage = services.assessor.assess(AssessmentRequest(
        narrative=fnol.narrative or "", incident_type=str(fnol.incident_type),
        make_model=fnol.vehicle_make_model, photos=[PhotoInput(r) for r in fnol.photo_refs]))
    return evaluate_coverage(services.policies, CoverageInputs(fnol, damage),
                             materials_from_table(services.prices.raw["parts"]))


def _clauses(decision):
    return {c.clause_id for f in decision.findings for c in f.citations}


def test_wording_parser_finds_every_clause(services):
    clauses = services.policies.wording("PC-3")
    assert {"1.3", "2.1", "3.6", "5.5", "6.1", "7.1", "7.2"} <= set(clauses)
    assert clauses["5.2"].title == "Alcohol and drugs"
    assert "legal limit" in clauses["5.2"].text


def test_parse_wording_ignores_section_text():
    md = "## 1 Intro\nignored\n### 1.1 First\nline one\nline two\n## 2 Next\n### 2.1 B\nb"
    parsed = parse_wording(md)
    assert parsed["1.1"].text == "line one line two" and parsed["2.1"].text == "b"


def test_clean_rear_end_with_zero_dep(services, sample_fnols):
    d = _decide(services, sample_fnols["LMI-PV-100231"])
    assert d.status == "covered"
    assert (d.gross_estimate, d.depreciation, d.deductible, d.payable) == (767.0, 0, 250, 517.0)
    assert "zero_depreciation" in d.add_ons_applied
    assert {"2.1", "3.1", "6.1", "1.2"} <= _clauses(d)


def test_depreciation_by_material_and_age(services, sample_fnols):
    d = _decide(services, sample_fnols["LMI-PV-100799"])
    # side mirror (plastic, replaced, 210) at 50%; the metal door is repaired so no deduction.
    assert d.depreciation == 105.0 and d.payable == 382.5
    assert metal_depreciation_rate(0) == 0.05 and metal_depreciation_rate(12) == 0.40


def test_third_party_only_policy_has_no_own_damage_cover(services, sample_fnols):
    d = _decide(services, sample_fnols["LMI-TP-200118"])
    assert d.status == "not_covered" and d.payable == 0
    assert "4.2" in _clauses(d)


def test_engine_water_ingress_depends_on_add_on(services, sample_fnols):
    covered = _decide(services, sample_fnols["LMI-PV-100612"])
    assert covered.status == "covered" and "engine_protect" in covered.add_ons_applied
    # Same flood on a policy without Engine Protect: engine line is carved out.
    no_addon = sample_fnols["LMI-PV-100612"].model_copy(update={
        "policy_number": "LMI-PV-100845", "vehicle_registration": "LKN-2290",
        "vehicle_make_model": "Halden Mira Hybrid"})
    partial = _decide(services, no_addon)
    assert partial.status == "partially_covered"
    assert "5.5" in _clauses(partial) and partial.payable == 0


def test_narrative_exclusions_refer_and_respect_negation(services, sample_fnols):
    d = _decide(services, sample_fnols["LMI-PV-100845"])
    assert d.status == "refer" and "5.2" in _clauses(d)
    assert detect_exclusions("I had not been drinking any alcohol at all") == []
    assert detect_exclusions("My nephew drove it without a licence") == ["5.3"]
    assert detect_exclusions("I was on a ride-hailing trip with a passenger") == ["5.4"]
    assert detect_exclusions("A taxi ran the red light") == []


def test_outside_policy_period(services, sample_fnols):
    late = sample_fnols["LMI-PV-100845"].model_copy(update={"incident_date": date(2026, 12, 21),
                                                            "report_date": date(2026, 12, 22)})
    d = _decide(services, late)
    assert d.status == "not_covered" and _clauses(d) == {"2.1"}


def test_vehicle_mismatch_and_unknown_policy_refer(services, sample_fnols):
    wrong_car = sample_fnols["LMI-PV-100231"].model_copy(
        update={"vehicle_registration": "ZZZ-0001"})
    assert _decide(services, wrong_car).status == "refer"
    unknown = sample_fnols["LMI-PV-100231"].model_copy(update={"policy_number": "LMI-PV-999999"})
    assert _decide(services, unknown).status == "refer"


def test_glass_claim_uses_reduced_deductible(services, sample_fnols):
    glass = sample_fnols["LMI-PV-100799"].model_copy(update={
        "incident_type": "glass", "narrative": "A stone chip cracked the windscreen badly.",
        "photo_refs": ["windscreen_cracked.jpg"]})
    d = _decide(services, glass)
    assert d.deductible == 62.5 and "3.6" in _clauses(d)
    assert d.depreciation == 0  # glass is never depreciated


def test_theft_needs_police_report(services, sample_fnols):
    theft = sample_fnols["LMI-PV-100231"].model_copy(update={
        "incident_type": "theft", "narrative": "My car was stolen from the station car park.",
        "photo_refs": [], "police_report_number": None, "third_party_involved": False})
    d = _decide(services, theft)
    assert d.status == "refer" and "3.2" in _clauses(d)
    with_report = theft.model_copy(update={"police_report_number": "PR-1"})
    d2 = _decide(services, with_report)
    assert d2.status == "covered" and d2.payable == 21000 - 250
