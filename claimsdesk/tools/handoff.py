# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""Adjuster hand-off tool."""

from __future__ import annotations

from typing import Any

from google.adk.tools import ToolContext
from pydantic import ValidationError

from claimsdesk import state_keys as sk
from claimsdesk.domain.handoff import build_handoff, to_record
from claimsdesk.domain.models import (
    CoverageDecision,
    DamageAssessment,
    Fnol,
    FraudAssessment,
    SubrogationAssessment,
)
from claimsdesk.services import get_services
from claimsdesk.tools._state import claim_id, error, load, load_fnol, ok, save


def finalize_adjuster_handoff(
    tool_context: ToolContext,
    headline: str,
    additional_actions: list[str] | None = None,
) -> dict[str, Any]:
    """Write the adjuster hand-off and save the claim to the adjuster dashboard.

    The scores, amounts and the core next actions are computed from the claim file.
    You supply the one-line headline and, optionally, extra actions you think the
    adjuster should take.

    Args:
        headline: One sentence (10-240 characters) summarising the claim for an
            adjuster: what happened, coverage position and risk.
        additional_actions: Up to three extra next actions, each a short imperative.
    """
    services = get_services()
    draft = load_fnol(tool_context)
    try:
        fnol = Fnol.model_validate(draft.model_dump())
    except ValidationError:
        return error("Intake is not complete.", missing_fields=draft.missing_fields())
    damage = load(tool_context, sk.DAMAGE, DamageAssessment)
    coverage = load(tool_context, sk.COVERAGE, CoverageDecision)
    fraud = load(tool_context, sk.FRAUD, FraudAssessment)
    sub = load(tool_context, sk.SUBROGATION, SubrogationAssessment)
    try:
        handoff = build_handoff(
            claim_id(tool_context, fnol), fnol, damage, coverage, fraud, sub,
            headline=headline, extra_actions=(additional_actions or [])[:3],
        )
    except ValidationError as exc:
        return error(f"Hand-off failed validation: {exc.errors()[0]['msg']}")
    services.store.save(to_record(fnol, damage, handoff))
    save(tool_context, sk.HANDOFF, handoff)
    return ok(handoff, saved_to_dashboard=True)
