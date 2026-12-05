# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import typing
from datetime import date, timedelta

import pytest

from claimsdesk.domain.models import FnolDraft, FraudAssessment
from claimsdesk.domain.subrogation import detect_subrogation, draft_recovery_notice
from claimsdesk.pipeline import process_claim


def test_fraud_route_can_never_be_a_denial():
    routes = typing.get_args(FraudAssessment.model_fields["route"].annotation)
    assert set(routes) == {"fast_track", "standard_review", "siu_review"}


def test_clean_claim_is_fast_tracked(services, sample_fnols):
    out = process_claim(services, sample_fnols["LMI-PV-100231"], persist=False)
    assert out.fraud.score == 0 and out.fraud.route == "fast_track"


def test_suspicious_claim_goes_to_siu_with_reasons(services, sample_fnols):
    out = process_claim(services, sample_fnols["LMI-PV-100457"], persist=False)
    codes = {s.code for s in out.fraud.signals}
    assert codes == {"late_reporting", "recent_inception", "prior_claims_frequency",
                     "narrative_photo_mismatch", "severity_mismatch"}
    assert out.fraud.score == 75 and out.fraud.route == "siu_review"
    assert all(s.reason for s in out.fraud.signals)
    assert out.handoff.next_actions[0].startswith("Refer to SIU")
    assert "Do not decline" in out.handoff.next_actions[0]


def test_estimate_outlier_uses_segment_z_score(services, sample_fnols):
    big = sample_fnols["LMI-PV-100231"].model_copy(update={
        "photo_refs": ["bonnet_crushed.jpg", "front_bumper_crushed.jpg", "headlamp_smashed.jpg",
                       "radiator_crushed.jpg", "front_fender_crushed.jpg",
                       "airbag_module_deployed.jpg"]})
    out = process_claim(services, big, persist=False)
    assert out.fraud.anomaly_z > 2
    assert "estimate_outlier" in {s.code for s in out.fraud.signals}


def test_late_reporting_tiers(services, sample_fnols):
    base = sample_fnols["LMI-PV-100231"]
    for days, weight in ((3, None), (10, 10), (40, 20)):
        f = base.model_copy(update={"report_date": date(2026, 11, 28) + timedelta(days=days)})
        out = process_claim(services, f, persist=False)
        late = [s for s in out.fraud.signals if s.code == "late_reporting"]
        assert (late[0].weight if late else None) == weight


@pytest.mark.parametrize("narrative,scenario,opportunity", [
    ("A delivery van rear-ended me at the lights.", "rear_end", True),
    ("The other car hit me from behind while I waited to turn.", "rear_end", True),
    ("A taxi ran the red light at Fenwick Junction and hit my door.", "red_light", True),
    ("My car was parked outside the library when someone scraped it.", "parked_vehicle", True),
    ("I rear-ended a van when it braked suddenly.", "claimant_at_fault", False),
    ("I ran a red light and hit a bus.", "claimant_at_fault", False),
    ("A tree branch fell on the roof during the storm.", "none", False),
    ("Un coche me golpeó por detrás en el semáforo.", "rear_end", True),
])
def test_subrogation_scenarios(narrative, scenario, opportunity):
    fnol = FnolDraft(narrative=narrative, third_party_plate="ABC-1234")
    result = detect_subrogation(fnol)
    assert result.scenario == scenario and result.opportunity is opportunity


def test_subrogation_confidence_and_untraced_party():
    with_all = detect_subrogation(FnolDraft(narrative="A van rear-ended me at the lights.",
                                            third_party_plate="VXN-3381",
                                            police_report_number="PR-1"))
    assert with_all.confidence == "high"
    untraced = detect_subrogation(FnolDraft(narrative="A van rear-ended me and drove off."))
    assert untraced.scenario == "rear_end" and not untraced.opportunity
    assert untraced.confidence == "low"


def test_recovery_notice_amount_and_content(services, sample_fnols):
    out = process_claim(services, sample_fnols["LMI-PV-100231"], persist=False)
    n = out.notice
    assert n is not None and n.amount_demanded == 517.0 + 250.0
    assert "VXN-3381" in n.addressed_to and "clause 7.1" in n.body
    assert "Mira" not in n.body and "555" not in n.body


def test_no_notice_without_opportunity(services, sample_fnols):
    out = process_claim(services, sample_fnols["LMI-PV-100845"], persist=False)
    assert out.notice is None
    with pytest.raises(ValueError):
        draft_recovery_notice("X", sample_fnols["LMI-PV-100845"], out.subrogation, None, 0,
                              date(2026, 12, 5))


def test_pipeline_persists_every_sample(services, sample_fnols):
    for fnol in sample_fnols.values():
        process_claim(services, fnol)
    records = services.store.list()
    assert len(records) == 6
    by_policy = {r.policy_number: r for r in records}
    assert by_policy["LMI-TP-200118"].coverage_status == "not_covered"
    assert by_policy["LMI-PV-100799"].subrogation is True
    assert by_policy["LMI-PV-100457"].route == "siu_review"
