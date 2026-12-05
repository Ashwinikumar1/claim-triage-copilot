# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""FNOL intake tools."""

from __future__ import annotations

from typing import Any

from google.adk.tools import ToolContext

from claimsdesk import state_keys as sk
from claimsdesk.domain.fnol import detect_language, follow_up_questions, merge_fnol
from claimsdesk.domain.models import FnolDraft
from claimsdesk.guardrails.pii import mask_name, mask_phone
from claimsdesk.services import get_services
from claimsdesk.tools._state import claim_id, load_fnol, ok, save


def _status_payload(draft: FnolDraft, language: str, errors: list[str] | None = None
                    ) -> dict[str, Any]:
    missing = draft.missing_fields()
    summary = draft.model_dump(mode="json", exclude_none=True)
    # The model gets a masked view; the real values stay in session state for the tools.
    if "claimant_name" in summary:
        summary["claimant_name"] = mask_name(summary["claimant_name"])
    if "contact_phone" in summary:
        summary["contact_phone"] = mask_phone(summary["contact_phone"])
    if "contact_email" in summary:
        summary["contact_email"] = "on file"
    return {
        "complete": not missing,
        "missing_fields": missing,
        "follow_up_questions": follow_up_questions(missing, language),
        "validation_errors": errors or [],
        "reply_language": language,
        "fnol": summary,
    }


def record_fnol_details(
    tool_context: ToolContext,
    policy_number: str | None = None,
    claimant_name: str | None = None,
    contact_phone: str | None = None,
    contact_email: str | None = None,
    vehicle_registration: str | None = None,
    vehicle_make_model: str | None = None,
    vehicle_year: int | None = None,
    incident_date: str | None = None,
    incident_time: str | None = None,
    incident_location: str | None = None,
    incident_type: str | None = None,
    narrative: str | None = None,
    third_party_involved: bool | None = None,
    third_party_plate: str | None = None,
    injuries_reported: bool | None = None,
    police_report_number: str | None = None,
) -> dict[str, Any]:
    """Save details the claimant has given about the incident into the claim file.

    Call this every time the claimant provides new facts. Pass only the fields you
    learned in this turn; earlier answers are kept. Values that fail validation are
    rejected and listed in `validation_errors` so you can ask again.

    Args:
        policy_number: Policy number in the form LMI-PV-123456 or LMI-TP-123456.
        claimant_name: Full name of the person reporting the claim.
        contact_phone: Phone number to reach the claimant.
        contact_email: Email address of the claimant.
        vehicle_registration: Registration (licence plate) of the insured vehicle.
        vehicle_make_model: Make and model, e.g. "Halden Mira".
        vehicle_year: Model year of the vehicle.
        incident_date: Date of the incident as YYYY-MM-DD. Convert relative dates
            like "yesterday" using today's date from your instructions.
        incident_time: Approximate local time, e.g. "18:30".
        incident_location: Street and city where it happened.
        incident_type: One of collision, theft, fire, flood, vandalism, glass,
            mechanical, other.
        narrative: The claimant's own description of what happened, in their words.
        third_party_involved: True if another vehicle or person was involved.
        third_party_plate: Registration of the other vehicle, if known.
        injuries_reported: True if anyone was hurt. Do not record medical details.
        police_report_number: Police report or incident number, if any.

    Returns:
        A dict with `complete`, `missing_fields`, `follow_up_questions` (already in
        the claimant's language when available), `validation_errors` and a masked
        copy of the FNOL.
    """
    services = get_services()
    updates = {k: v for k, v in locals().items() if k not in {"tool_context", "services"}}
    if isinstance(updates.get("incident_type"), str):
        updates["incident_type"] = updates["incident_type"].strip().lower()
    current = tool_context.state.get(sk.FNOL) or {}
    photo_refs = list(tool_context.state.get(sk.PHOTO_REFS) or [])
    if photo_refs:
        updates["photo_refs"] = photo_refs
    draft, errors = merge_fnol(current, updates, services.settings.today)
    save(tool_context, sk.FNOL, draft)
    language = tool_context.state.get(sk.USER_LANGUAGE) or detect_language(draft.narrative or "")
    payload = _status_payload(draft, language, errors)
    payload["claim_id"] = claim_id(tool_context, draft)
    return ok(payload)


def get_fnol_status(tool_context: ToolContext) -> dict[str, Any]:
    """Return what is already recorded on the claim and which fields are still missing.

    Use this before asking the claimant anything, so you never ask twice.
    """
    draft = load_fnol(tool_context)
    language = tool_context.state.get(sk.USER_LANGUAGE) or "en"
    payload = _status_payload(draft, language)
    payload["claim_id"] = claim_id(tool_context, draft)
    payload["photos_on_file"] = list(tool_context.state.get(sk.PHOTO_REFS) or [])
    return ok(payload)


def get_claim_progress(tool_context: ToolContext) -> dict[str, Any]:
    """Report which stages of the claim are done: intake, damage, coverage, fraud,
    subrogation and hand-off. Use it to decide which specialist should act next."""
    draft = load_fnol(tool_context)
    st = tool_context.state
    stages = {
        "intake_complete": draft.is_complete(),
        "damage_assessed": bool(st.get(sk.DAMAGE)),
        "coverage_checked": bool(st.get(sk.COVERAGE)),
        "fraud_scored": bool(st.get(sk.FRAUD)),
        "subrogation_checked": bool(st.get(sk.SUBROGATION)),
        "handoff_written": bool(st.get(sk.HANDOFF)),
    }
    order = [
        ("intake_complete", "fnol_agent"),
        ("damage_assessed", "assessment_agent"),
        ("coverage_checked", "coverage_agent"),
        ("subrogation_checked", "fraud_and_subrogation"),
        ("handoff_written", "summary_agent"),
    ]
    next_agent = next((agent for key, agent in order if not stages[key]), None)
    return ok({"claim_id": st.get(sk.CLAIM_ID), "stages": stages, "suggested_next": next_agent,
               "photos_on_file": len(st.get(sk.PHOTO_REFS) or [])})
