# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""Damage assessment from photos.

`FakeDamageAssessor` is the offline default: deterministic, driven by photo file names
and the narrative. `GeminiDamageAssessor` sends the photos to Gemini on Vertex AI and asks
for structured findings, then reuses the same deterministic pricing so the money side
is never left to the model.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal, Protocol

from pydantic import BaseModel, Field

from claimsdesk.domain.models import DamageAssessment, DamagedPart, Severity, Zone
from claimsdesk.domain.pricing import PriceTable, decide_action, estimate

_SEVERITY_ORDER = {"minor": 0, "moderate": 1, "severe": 2}

ZONE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "rear": (
        "rear-ended", "rear ended", "from behind", "rear", "back of my", "boot", "trunk",
        "reversed into", "trasera", "por detrás", "arrière", "par derrière", "hinten", "पीछे",
    ),
    "front": (
        "front", "bonnet", "hood", "head-on", "car in front", "ran into", "delantera",
        "avant", "vorne", "आगे",
    ),
    "left": ("left side", "left door", "driver side", "driver's side"),
    "right": ("right side", "right door", "passenger side"),
    "glass": ("windscreen", "windshield", "stone chip", "cracked glass", "parabrisas"),
}

_ZONE_PARTS: dict[str, tuple[str, ...]] = {
    "rear": ("rear_bumper", "tail_lamp"),
    "front": ("front_bumper", "headlamp", "bonnet"),
    "left": ("front_door_left", "side_mirror"),
    "right": ("front_door_right",),
    "glass": ("windscreen",),
}
_SEVERE_EXTRA = {"rear": ("boot_lid",), "front": ("radiator", "front_fender")}

_SEVERE_WORDS = ("smashed", "crushed", "totaled", "totalled", "written off", "airbag",
                 "destroyed", "burnt", "burned", "caved")
_MINOR_WORDS = ("scratch", "scuff", "chip", "minor", "small dent", "light tap", "rayón")


def severity_from_text(text: str) -> Severity:
    t = text.lower()
    if any(w in t for w in _SEVERE_WORDS):
        return "severe"
    if any(w in t for w in _MINOR_WORDS):
        return "minor"
    return "moderate"


def zones_from_text(text: str) -> list[str]:
    """Impact zones mentioned in free text, in a stable order."""
    t = text.lower()
    return [zone for zone, words in ZONE_KEYWORDS.items() if any(w in t for w in words)]


@dataclass
class PhotoInput:
    ref: str
    data: bytes | None = None
    mime_type: str = "image/jpeg"


@dataclass
class AssessmentRequest:
    narrative: str
    incident_type: str
    make_model: str | None
    photos: list[PhotoInput] = field(default_factory=list)


class DamageAssessor(Protocol):
    def assess(self, req: AssessmentRequest) -> DamageAssessment: ...


def _finalise(
    table: PriceTable,
    req: AssessmentRequest,
    findings: list[tuple[str, Severity, float]],
    source: Literal["fake", "gemini"],
    notes: list[str],
) -> DamageAssessment:
    segment = table.segment_for(req.make_model)
    merged: dict[str, tuple[Severity, float]] = {}
    for part, sev, conf in findings:
        prev = merged.get(part)
        if prev is None or _SEVERITY_ORDER[sev] > _SEVERITY_ORDER[prev[0]]:
            merged[part] = (sev, conf)
    parts: list[DamagedPart] = []
    for name in sorted(merged):
        sev, conf = merged[name]
        spec = table.part(name)
        parts.append(
            DamagedPart(
                part=name,
                zone=spec["zone"],
                severity=sev,
                action=decide_action(table, name, sev, segment),  # type: ignore[arg-type]
                confidence=round(conf, 2),
            )
        )
    zones: list[Zone] = sorted({p.zone for p in parts})  # type: ignore[assignment]
    if parts:
        overall: Severity = max((p.severity for p in parts), key=_SEVERITY_ORDER.__getitem__)
    else:
        overall = "severe" if req.incident_type == "theft" else "minor"
    severe_count = sum(p.severity == "severe" for p in parts)
    total_loss = severe_count >= 4 or {"engine", "airbag_module"} <= {
        p.part for p in parts if p.severity == "severe"
    }
    if req.incident_type == "theft" and not parts:
        notes = [*notes, "Vehicle reported stolen and not recovered; no photo-based estimate."]
        total_loss = True
    return DamageAssessment(
        parts=parts,
        impact_zones=zones,
        overall_severity=overall,
        estimate=estimate(table, parts, segment),
        total_loss_suspected=total_loss,
        source=source,
        notes=notes,
    )


class FakeDamageAssessor:
    """Deterministic stand-in for the vision model.

    Photo file names are treated as the "pixels": `rear_bumper_dent.jpg` yields a
    moderate rear bumper finding. With no photos, the narrative is parsed instead.
    """

    def __init__(self, table: PriceTable):
        self.table = table

    def assess(self, req: AssessmentRequest) -> DamageAssessment:
        findings: list[tuple[str, Severity, float]] = []
        notes: list[str] = []
        known = self.table.known_parts()
        for photo in req.photos:
            stem = re.sub(r"\.[a-z0-9]+$", "", photo.ref.lower())
            sev = severity_from_text(stem.replace("_", " "))
            hits = [p for p in known if p in stem]
            # Prefer the longest match so "rear_windscreen" does not also add "windscreen".
            hits = [p for p in hits if not any(p != o and p in o for o in hits)]
            for p in hits:
                findings.append((p, sev, 0.9))
            if not hits:
                notes.append(f"Photo '{photo.ref}' did not show an identifiable damaged part.")
        if not req.photos:
            notes.append("No photos supplied; estimate derived from the narrative only.")
            sev = severity_from_text(req.narrative)
            zones = zones_from_text(req.narrative)
            if req.incident_type == "glass" and "glass" not in zones:
                zones.append("glass")
            for zone in zones:
                for p in _ZONE_PARTS.get(zone, ()):
                    findings.append((p, sev, 0.6))
                if sev == "severe":
                    for p in _SEVERE_EXTRA.get(zone, ()):
                        findings.append((p, sev, 0.5))
            if req.incident_type == "flood":
                findings.append(("engine", "moderate", 0.5))
        return _finalise(self.table, req, findings, "fake", notes)


class _PhotoFinding(BaseModel):
    part: str = Field(description="One of the allowed part names")
    severity: Literal["minor", "moderate", "severe"]
    confidence: float = Field(ge=0, le=1)


class _PhotoFindings(BaseModel):
    findings: list[_PhotoFinding]
    observations: str = Field(description="One or two sentences on what the photos show")


class GeminiDamageAssessor:
    """Live assessor: Gemini multimodal on Vertex AI with a JSON response schema."""

    def __init__(self, table: PriceTable, model: str, client: object | None = None):
        self.table = table
        self.model = model
        self._client = client

    def _get_client(self):  # pragma: no cover - live path
        if self._client is None:
            from google import genai

            self._client = genai.Client(vertexai=True)
        return self._client

    def assess(self, req: AssessmentRequest) -> DamageAssessment:
        from google.genai import types

        photos = [p for p in req.photos if p.data]
        if not photos:
            return FakeDamageAssessor(self.table).assess(req)
        allowed = ", ".join(self.table.known_parts())
        prompt = (
            "You are a motor damage assessor. Look only at the photos. List every visibly "
            f"damaged exterior or mechanical part using only these names: {allowed}. "
            "Grade severity as minor (cosmetic), moderate (dented or cracked, still "
            "attached) or severe (crushed, detached or structurally compromised). "
            "Do not guess parts you cannot see."
        )
        contents = [types.Part.from_bytes(data=p.data, mime_type=p.mime_type) for p in photos]
        contents.append(types.Part.from_text(text=prompt))
        resp = self._get_client().models.generate_content(
            model=self.model,
            contents=contents,
            config=types.GenerateContentConfig(
                temperature=0.0,
                response_mime_type="application/json",
                response_schema=_PhotoFindings,
            ),
        )
        parsed = _PhotoFindings.model_validate_json(resp.text or "{}")
        known = set(self.table.known_parts())
        findings = [(f.part, f.severity, f.confidence) for f in parsed.findings if f.part in known]
        dropped = [f.part for f in parsed.findings if f.part not in known]
        notes = [parsed.observations] + ([f"Ignored unknown parts: {dropped}"] if dropped else [])
        return _finalise(self.table, req, findings, "gemini", notes)
