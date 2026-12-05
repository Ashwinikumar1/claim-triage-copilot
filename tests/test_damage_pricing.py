# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

from claimsdesk.domain.damage import AssessmentRequest, FakeDamageAssessor, PhotoInput
from claimsdesk.domain.models import DamagedPart
from claimsdesk.domain.pricing import decide_action, estimate


def test_segment_lookup(services):
    t = services.prices
    assert t.segment_for("Orvik Terra X") == "suv"
    assert t.segment_for("Corvana Lite") == "hatchback"
    assert t.segment_for("Unknown Wagon") == "sedan"


def test_repair_vs_replace_rules(services):
    t = services.prices
    assert decide_action(t, "bonnet", "severe", "sedan") == "replace"
    assert decide_action(t, "windscreen", "minor", "sedan") == "repair"
    assert decide_action(t, "windscreen", "moderate", "sedan") == "replace"
    assert decide_action(t, "airbag_module", "minor", "sedan") == "replace"
    # A moderate dent in a metal door is cheaper to repair than replace.
    assert decide_action(t, "front_door_left", "moderate", "sedan") == "repair"
    # A small plastic bumper is not worth repairing once paint is added.
    assert decide_action(t, "rear_bumper", "moderate", "hatchback") == "replace"


def test_estimate_arithmetic(services):
    t = services.prices
    parts = [
        DamagedPart(part="rear_bumper", zone="rear", severity="moderate", action="replace",
                    confidence=0.9),
        DamagedPart(part="front_door_left", zone="left", severity="minor", action="repair",
                    confidence=0.9),
    ]
    est = estimate(t, parts, "sedan")
    bumper, door = est.lines
    assert bumper.parts_cost == 360 and bumper.labour_cost == 49.5 and bumper.paint_cost == 140
    assert door.parts_cost == 0 and door.labour_cost == 110.0 and door.paint_cost == 70.0
    assert est.total == 729.5 == round(sum(line.total for line in est.lines), 2)


def test_fake_assessor_reads_photo_names(services):
    a = FakeDamageAssessor(services.prices).assess(AssessmentRequest(
        narrative="Rear-ended at the lights.", incident_type="collision",
        make_model="Halden Mira",
        photos=[PhotoInput("rear_bumper_dent.jpg"), PhotoInput("tail_lamp_cracked.jpg"),
                PhotoInput("selfie.png")],
    ))
    assert [p.part for p in a.parts] == ["rear_bumper", "tail_lamp"]
    assert a.impact_zones == ["rear"] and a.source == "fake"
    assert a.estimate.total == 767.0
    assert any("selfie.png" in n for n in a.notes)


def test_fake_assessor_prefers_longest_part_match(services):
    a = FakeDamageAssessor(services.prices).assess(AssessmentRequest(
        narrative="x" * 20, incident_type="glass", make_model=None,
        photos=[PhotoInput("rear_windscreen_cracked.jpg")]))
    assert [p.part for p in a.parts] == ["rear_windscreen"]


def test_fake_assessor_falls_back_to_narrative(services):
    a = FakeDamageAssessor(services.prices).assess(AssessmentRequest(
        narrative="A truck smashed into the front of my car", incident_type="collision",
        make_model="Orvik Terra"))
    assert {"front_bumper", "headlamp", "bonnet", "radiator"} <= {p.part for p in a.parts}
    assert a.overall_severity == "severe"
    assert "narrative only" in a.notes[0]


def test_theft_without_parts_is_flagged_total_loss(services):
    a = FakeDamageAssessor(services.prices).assess(AssessmentRequest(
        narrative="My car was stolen from outside my house overnight.", incident_type="theft",
        make_model="Halden Mira"))
    assert a.parts == [] and a.total_loss_suspected and a.estimate.total == 0


def test_gemini_assessor_uses_schema_and_drops_unknown_parts(services):
    from claimsdesk.domain.damage import GeminiDamageAssessor

    class _Resp:
        text = ('{"findings": [{"part": "bonnet", "severity": "severe", "confidence": 0.8},'
                '{"part": "spoiler", "severity": "minor", "confidence": 0.4}],'
                '"observations": "Front-end impact."}')

    class _Models:
        def __init__(self):
            self.kwargs = None

        def generate_content(self, **kwargs):
            self.kwargs = kwargs
            return _Resp()

    class _Client:
        models = _Models()

    client = _Client()
    a = GeminiDamageAssessor(services.prices, "gemini-2.5-flash", client=client).assess(
        AssessmentRequest(narrative="hit a wall", incident_type="collision",
                          make_model="Halden Mira",
                          photos=[PhotoInput("p1.jpg", data=b"\xff\xd8fake")]))
    assert [p.part for p in a.parts] == ["bonnet"] and a.source == "gemini"
    assert any("spoiler" in n for n in a.notes)
    cfg = client.models.kwargs["config"]
    assert cfg.response_mime_type == "application/json" and cfg.temperature == 0.0
