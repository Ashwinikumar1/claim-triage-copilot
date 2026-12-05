# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""Pydantic data model shared by tools, engines, the store and the dashboard."""

from __future__ import annotations

import re
from datetime import date
from enum import StrEnum
from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

POLICY_RE = re.compile(r"^LMI-(PV|TP)-\d{6}$")
REGISTRATION_RE = re.compile(r"^[A-Z0-9][A-Z0-9 -]{3,11}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
PHONE_RE = re.compile(r"^\+?[0-9][0-9 ()-]{6,18}$")


class IncidentType(StrEnum):
    COLLISION = "collision"
    THEFT = "theft"
    FIRE = "fire"
    FLOOD = "flood"
    VANDALISM = "vandalism"
    GLASS = "glass"
    MECHANICAL = "mechanical"
    OTHER = "other"


Severity = Literal["minor", "moderate", "severe"]
Zone = Literal["front", "rear", "left", "right", "roof", "underbody", "interior", "glass"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# --------------------------------------------------------------------------- FNOL


class FnolDraft(_Strict):
    """First notice of loss, filled in over several conversational turns.

    Every field is optional so partial updates validate. `FnolDraft.missing_fields()`
    tells the agent what to ask for next.
    """

    policy_number: str | None = None
    claimant_name: str | None = None
    contact_phone: str | None = None
    contact_email: str | None = None
    vehicle_registration: str | None = None
    vehicle_make_model: str | None = None
    vehicle_year: int | None = None
    incident_date: date | None = None
    report_date: date | None = None
    incident_time: str | None = None
    incident_location: str | None = None
    incident_type: IncidentType | None = None
    narrative: str | None = None
    third_party_involved: bool | None = None
    third_party_plate: str | None = None
    injuries_reported: bool | None = None
    police_report_number: str | None = None
    photo_refs: list[str] = Field(default_factory=list)

    @field_validator("policy_number")
    @classmethod
    def _policy(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.upper()
        if not POLICY_RE.match(v):
            raise ValueError("policy number must look like LMI-PV-123456 or LMI-TP-123456")
        return v

    @field_validator("vehicle_registration", "third_party_plate")
    @classmethod
    def _plate(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.upper()
        if not REGISTRATION_RE.match(v):
            raise ValueError("registration must be 4-12 letters, digits, spaces or dashes")
        return v

    @field_validator("contact_email")
    @classmethod
    def _email(cls, v: str | None) -> str | None:
        if v is not None and not EMAIL_RE.match(v):
            raise ValueError("email address is not valid")
        return v

    @field_validator("contact_phone")
    @classmethod
    def _phone(cls, v: str | None) -> str | None:
        if v is not None and not PHONE_RE.match(v):
            raise ValueError("phone number is not valid")
        return v

    @field_validator("vehicle_year")
    @classmethod
    def _year(cls, v: int | None) -> int | None:
        if v is not None and not 1980 <= v <= 2100:
            raise ValueError("vehicle year must be between 1980 and 2100")
        return v

    @field_validator("narrative")
    @classmethod
    def _narrative(cls, v: str | None) -> str | None:
        if v is not None and len(v) < 15:
            raise ValueError("narrative is too short; ask what happened in a sentence or two")
        return v

    @model_validator(mode="after")
    def _dates(self) -> FnolDraft:
        if self.incident_date and self.report_date and self.report_date < self.incident_date:
            raise ValueError("report date cannot be before the incident date")
        if self.incident_date and self.incident_date.year < 1990:
            raise ValueError("incident date looks wrong")
        return self

    REQUIRED: ClassVar[tuple[str, ...]] = (
        "policy_number",
        "claimant_name",
        "contact_phone",
        "vehicle_registration",
        "incident_date",
        "incident_location",
        "incident_type",
        "narrative",
        "third_party_involved",
        "injuries_reported",
    )

    def missing_fields(self) -> list[str]:
        missing = [f for f in self.REQUIRED if getattr(self, f) in (None, "")]
        if self.third_party_involved and not self.third_party_plate:
            missing.append("third_party_plate")
        return missing

    def is_complete(self) -> bool:
        return not self.missing_fields()


class Fnol(FnolDraft):
    """A complete FNOL. Construction fails if any required field is missing."""

    @model_validator(mode="after")
    def _complete(self) -> Fnol:
        missing = self.missing_fields()
        if missing:
            raise ValueError(f"FNOL incomplete, missing: {', '.join(missing)}")
        return self


# --------------------------------------------------------------------------- Damage


class DamagedPart(_Strict):
    part: str
    zone: Zone
    severity: Severity
    action: Literal["repair", "replace"]
    confidence: float = Field(ge=0.0, le=1.0)


class CostLine(_Strict):
    part: str
    action: Literal["repair", "replace"]
    parts_cost: float = Field(ge=0)
    labour_cost: float = Field(ge=0)
    paint_cost: float = Field(ge=0)

    @property
    def total(self) -> float:
        return round(self.parts_cost + self.labour_cost + self.paint_cost, 2)


class CostEstimate(_Strict):
    currency: str = "USD"
    segment: str
    lines: list[CostLine]
    parts_total: float
    labour_total: float
    paint_total: float
    total: float


class DamageAssessment(_Strict):
    parts: list[DamagedPart]
    impact_zones: list[Zone]
    overall_severity: Severity
    estimate: CostEstimate
    total_loss_suspected: bool = False
    source: Literal["fake", "gemini"]
    notes: list[str] = Field(default_factory=list)


# --------------------------------------------------------------------------- Coverage


class Citation(_Strict):
    clause_id: str
    title: str
    excerpt: str


class CoverageFinding(_Strict):
    statement: str
    citations: list[Citation]


class CoverageDecision(_Strict):
    policy_number: str
    status: Literal["covered", "partially_covered", "not_covered", "refer"]
    gross_estimate: float
    depreciation: float
    deductible: float
    payable: float
    add_ons_applied: list[str]
    findings: list[CoverageFinding]


# --------------------------------------------------------------------------- Fraud


class FraudSignal(_Strict):
    code: str
    weight: float
    reason: str


class FraudAssessment(_Strict):
    score: float = Field(ge=0, le=100)
    band: Literal["low", "medium", "high"]
    # Deliberately no "deny" value: the engine can only route, never decide.
    route: Literal["fast_track", "standard_review", "siu_review"]
    signals: list[FraudSignal]
    anomaly_z: float


# --------------------------------------------------------------------------- Subrogation


class SubrogationAssessment(_Strict):
    opportunity: bool
    scenario: Literal["rear_end", "red_light", "parked_vehicle", "none", "claimant_at_fault"]
    liability_share: float = Field(ge=0, le=1)
    confidence: Literal["low", "medium", "high"]
    evidence: list[str]
    third_party_plate: str | None = None


class RecoveryNotice(_Strict):
    claim_id: str
    addressed_to: str
    subject: str
    body: str
    amount_demanded: float


# --------------------------------------------------------------------------- Hand-off


class AdjusterHandoff(_Strict):
    claim_id: str
    headline: str = Field(min_length=10, max_length=240)
    coverage_status: str
    payable: float
    fraud_score: float
    route: str
    subrogation: bool
    next_actions: list[str] = Field(min_length=1, max_length=8)


class ClaimRecord(_Strict):
    claim_id: str
    created_at: str
    policy_number: str
    claimant_masked: str
    incident_date: date
    incident_type: str
    estimate_total: float
    coverage_status: str
    payable: float
    fraud_score: float
    route: str
    subrogation: bool
    headline: str
    next_actions: list[str]
    adjuster_decision: str | None = None
    adjuster_note: str | None = None
