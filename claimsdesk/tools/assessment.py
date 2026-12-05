# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""Damage assessment tool."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from google.adk.tools import ToolContext

from claimsdesk import state_keys as sk
from claimsdesk.domain.damage import AssessmentRequest, PhotoInput
from claimsdesk.services import get_services
from claimsdesk.tools._state import error, load_fnol, ok, save

ALLOWED_IMAGE_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
                       ".webp": "image/webp"}
MAX_PHOTO_BYTES = 10 * 1024 * 1024
MAX_PHOTOS = 8


def _local_photo(ref: str, photos_dir: Path) -> PhotoInput | None:
    """Load a sample photo from data/photos without allowing path traversal."""
    name = Path(ref).name
    suffix = Path(name).suffix.lower()
    if suffix not in ALLOWED_IMAGE_TYPES:
        return None
    base = photos_dir.resolve()
    path = (base / name).resolve()
    if path.parent != base or not path.is_file() or path.stat().st_size > MAX_PHOTO_BYTES:
        return None
    return PhotoInput(ref=name, data=path.read_bytes(), mime_type=ALLOWED_IMAGE_TYPES[suffix])


async def _resolve_photo(ref: str, tool_context: ToolContext, photos_dir: Path) -> PhotoInput:
    try:
        part = await tool_context.load_artifact(ref)
    except Exception:  # noqa: BLE001 - no artifact service configured
        part = None
    if part is not None and part.inline_data and part.inline_data.data:
        blob = part.inline_data
        if (blob.mime_type or "").startswith("image/") and len(blob.data) <= MAX_PHOTO_BYTES:
            return PhotoInput(ref=ref, data=blob.data, mime_type=blob.mime_type)
    return _local_photo(ref, photos_dir) or PhotoInput(ref=ref)


async def assess_vehicle_damage(
    tool_context: ToolContext, photo_refs: list[str] | None = None
) -> dict[str, Any]:
    """Assess vehicle damage from the claim photos and price the repair.

    Uses the photos the claimant uploaded in this conversation plus any photo
    references you pass. Returns the damaged parts, a severity grade, a
    repair-or-replace decision for each part and a cost estimate from the Larkspur
    parts and labour price table. If there are no photos it falls back to the
    narrative and says so in `notes`.

    Args:
        photo_refs: Optional extra photo file names or artifact names to include.
    """
    services = get_services()
    fnol = load_fnol(tool_context)
    if not fnol.narrative and not fnol.incident_type:
        return error("Record the incident first: narrative and incident type are missing.")
    refs = list(dict.fromkeys([*(tool_context.state.get(sk.PHOTO_REFS) or []),
                               *fnol.photo_refs, *(photo_refs or [])]))[:MAX_PHOTOS]
    photos_dir = services.settings.data_dir / "photos"
    photos = [await _resolve_photo(r, tool_context, photos_dir) for r in refs]
    policy = services.policies.get(fnol.policy_number or "")
    make_model = fnol.vehicle_make_model or (policy.vehicle_make_model if policy else None)
    assessment = services.assessor.assess(
        AssessmentRequest(
            narrative=fnol.narrative or "",
            incident_type=str(fnol.incident_type or "other"),
            make_model=make_model,
            photos=photos,
        )
    )
    save(tool_context, sk.DAMAGE, assessment)
    return ok(assessment)
