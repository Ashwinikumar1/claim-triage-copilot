# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from claimsdesk.domain.fnol import detect_language, follow_up_questions, merge_fnol
from claimsdesk.domain.models import Fnol, FnolDraft

TODAY = date(2026, 12, 5)


def test_missing_fields_drive_follow_up_questions():
    draft = FnolDraft(policy_number="LMI-PV-100231", claimant_name="Mira Castellane")
    missing = draft.missing_fields()
    assert missing[:2] == ["contact_phone", "vehicle_registration"]
    qs = follow_up_questions(missing, "en", limit=2)
    assert len(qs) == 2 and "phone" in qs[0]


def test_third_party_plate_required_only_when_third_party_involved():
    base = dict(policy_number="LMI-PV-100231", claimant_name="A B", contact_phone="+1 555 0100 200",
                vehicle_registration="LKM-4821", incident_date="2026-11-28",
                incident_location="Harbour Road", incident_type="collision",
                narrative="A van hit me from behind at the lights.", injuries_reported=False)
    assert FnolDraft(**base, third_party_involved=False).is_complete()
    draft = FnolDraft(**base, third_party_involved=True)
    assert draft.missing_fields() == ["third_party_plate"]
    with pytest.raises(ValidationError):
        Fnol(**base, third_party_involved=True)


@pytest.mark.parametrize("field,value", [
    ("policy_number", "12345"),
    ("contact_email", "not-an-email"),
    ("vehicle_year", 1950),
    ("narrative", "crash"),
    ("vehicle_registration", "!!"),
])
def test_field_validation(field, value):
    with pytest.raises(ValidationError):
        FnolDraft(**{field: value})


def test_merge_keeps_good_fields_and_reports_bad_ones():
    draft, errors = merge_fnol({}, {"policy_number": "LMI-PV-100231",
                                    "contact_email": "broken"}, TODAY)
    assert draft.policy_number == "LMI-PV-100231"
    assert draft.contact_email is None
    assert errors and errors[0].startswith("contact_email")


def test_merge_is_incremental_and_normalises():
    first, _ = merge_fnol({}, {"policy_number": "lmi-pv-100231"}, TODAY)
    second, _ = merge_fnol(first.model_dump(mode="json"), {"vehicle_registration": "lkm-4821"},
                           TODAY)
    assert second.policy_number == "LMI-PV-100231"
    assert second.vehicle_registration == "LKM-4821"
    assert second.report_date == TODAY


def test_merge_rejects_future_and_inconsistent_dates():
    draft, errors = merge_fnol({}, {"incident_date": "2027-01-10"}, TODAY)
    assert draft.incident_date is None
    assert any("future" in e for e in errors)
    draft, errors = merge_fnol({"report_date": "2026-11-01"}, {"incident_date": "2026-11-20"},
                               TODAY)
    assert draft.incident_date is None and errors


@pytest.mark.parametrize("text,lang", [
    ("A van hit my car at the lights and the bumper is dented", "en"),
    ("Un coche chocó con mi coche por detrás y la puerta estaba rota", "es"),
    ("Une voiture a heurté ma voiture et le pare-choc est cassé, je suis à la maison", "fr"),
    ("Ein Auto ist in mein Auto gefahren und die Tür ist kaputt", "de"),
    ("मेरी गाड़ी को पीछे से एक ट्रक ने टक्कर मारी", "hi"),
    ("", "en"),
])
def test_language_detection(text, lang):
    assert detect_language(text) == lang


def test_follow_ups_are_localised_with_english_fallback():
    assert follow_up_questions(["incident_date"], "es") == ["¿En qué fecha ocurrió?"]
    assert follow_up_questions(["incident_date"], "pt") == ["On what date did this happen?"]
