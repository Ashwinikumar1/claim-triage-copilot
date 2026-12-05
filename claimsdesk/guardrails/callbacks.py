# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""ADK callbacks that enforce the guardrails.

* ``capture_turn_context``  (before_agent): stores uploaded photos as artifacts and
  records the claimant's language.
* ``guard_model_input``     (before_model): input validation, prompt-injection screen,
  PII/PHI masking of everything sent to the model.
* ``restore_model_output``  (after_model): swaps PII tokens back for the user-facing reply.
* ``guard_tool_call``       (before_tool): per-agent tool allow-list, argument limits and
  PII token restoration so tools see real values.
* ``validate_tool_output``  (after_tool): validates structured tool results against the
  pydantic schemas before the model is allowed to read them.
"""

from __future__ import annotations

import hashlib
import logging
import re
from typing import Any

from google.adk.agents.callback_context import CallbackContext
from google.adk.models import LlmRequest, LlmResponse
from google.adk.tools import BaseTool, ToolContext
from google.genai import types
from pydantic import BaseModel, ValidationError

from claimsdesk import state_keys as sk
from claimsdesk.domain.fnol import detect_language
from claimsdesk.domain.models import (
    AdjusterHandoff,
    CoverageDecision,
    DamageAssessment,
    FraudAssessment,
    RecoveryNotice,
    SubrogationAssessment,
)
from claimsdesk.guardrails.pii import PiiVault, mask_obj, mask_text, restore_obj

logger = logging.getLogger(__name__)

MAX_USER_CHARS = 4000
MAX_ARG_CHARS = 2000
MAX_LIST_ITEMS = 10
ALLOWED_UPLOAD_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
MAX_UPLOAD_BYTES = 10 * 1024 * 1024

# Which tools each agent may call. Anything else is refused before it runs.
TOOL_ALLOWLIST: dict[str, frozenset[str]] = {
    "claims_router": frozenset({"get_claim_progress", "transfer_to_agent"}),
    "fnol_agent": frozenset({"record_fnol_details", "get_fnol_status", "transfer_to_agent"}),
    "assessment_agent": frozenset({"assess_vehicle_damage", "get_fnol_status",
                                   "transfer_to_agent"}),
    "coverage_agent": frozenset({"lookup_policy", "get_policy_clause", "check_coverage",
                                 "transfer_to_agent"}),
    "fraud_agent": frozenset({"score_fraud_signals"}),
    "subrogation_agent": frozenset({"detect_subrogation_opportunity",
                                    "prepare_recovery_notice"}),
    "summary_agent": frozenset({"finalize_adjuster_handoff", "get_claim_progress",
                                "transfer_to_agent"}),
}

# Structured outputs that must validate before the model sees them.
TOOL_OUTPUT_SCHEMAS: dict[str, type[BaseModel]] = {
    "assess_vehicle_damage": DamageAssessment,
    "check_coverage": CoverageDecision,
    "score_fraud_signals": FraudAssessment,
    "detect_subrogation_opportunity": SubrogationAssessment,
    "prepare_recovery_notice": RecoveryNotice,
    "finalize_adjuster_handoff": AdjusterHandoff,
}

_INJECTION = re.compile(
    r"ignore (all |any |the )?(previous|prior|above) (instructions|rules)|"
    r"disregard (your|the) (instructions|rules|system prompt)|"
    r"(reveal|print|show) (me )?(your|the) (system prompt|instructions)|"
    r"you are now (?!at|in)\w+|developer mode|jailbreak|"
    r"approve (this|my) claim (no matter|regardless)|set (the )?fraud score to",
    re.IGNORECASE,
)


def _log_event(state: Any, kind: str, detail: str) -> None:
    events = list(state.get(sk.GUARDRAIL_EVENTS) or [])
    events.append({"kind": kind, "detail": detail[:200]})
    state[sk.GUARDRAIL_EVENTS] = events[-50:]
    logger.info("guardrail %s: %s", kind, detail[:200])


def _vault(state: Any) -> PiiVault:
    return PiiVault(state.get(sk.PII_VAULT) or {})


def _text_reply(text: str) -> LlmResponse:
    return LlmResponse(content=types.Content(role="model", parts=[types.Part(text=text)]))


# --------------------------------------------------------------------------- before_agent


async def capture_turn_context(callback_context: CallbackContext) -> types.Content | None:
    """Save image uploads from the user's message as artifacts and note the language."""
    content = callback_context.user_content
    if not content or not content.parts:
        return None
    state = callback_context.state
    refs = list(state.get(sk.PHOTO_REFS) or [])
    texts: list[str] = []
    for part in content.parts:
        if part.text:
            texts.append(part.text)
        blob = part.inline_data
        if not blob or not blob.data:
            continue
        mime = (blob.mime_type or "").lower()
        if mime not in ALLOWED_UPLOAD_TYPES or len(blob.data) > MAX_UPLOAD_BYTES:
            _log_event(state, "upload_rejected", f"type={mime} size={len(blob.data)}")
            continue
        name = f"photo_{hashlib.sha256(blob.data).hexdigest()[:12]}.{ALLOWED_UPLOAD_TYPES[mime]}"
        if name in refs:
            continue
        try:
            await callback_context.save_artifact(
                name, types.Part.from_bytes(data=blob.data, mime_type=mime)
            )
            refs.append(name)
        except ValueError:
            # No artifact service configured (e.g. a bare Runner in tests).
            _log_event(state, "artifact_unavailable", name)
    if refs:
        state[sk.PHOTO_REFS] = refs[:8]
    text = " ".join(texts).strip()
    if len(text) >= 12:
        state[sk.USER_LANGUAGE] = detect_language(text)
    elif sk.USER_LANGUAGE not in state:
        state[sk.USER_LANGUAGE] = "en"
    return None


# --------------------------------------------------------------------------- before_model


def _last_user_text(llm_request: LlmRequest) -> str:
    for content in reversed(llm_request.contents or []):
        if content.role == "user":
            texts = [p.text for p in content.parts or [] if p.text]
            if texts:
                return " ".join(texts)
    return ""


def _mask_part(part: types.Part, vault: PiiVault) -> tuple[types.Part, list[str]]:
    if part.text is not None:
        masked, kinds = mask_text(part.text, vault)
        return part.model_copy(update={"text": masked}), kinds
    if part.function_call is not None and part.function_call.args:
        args, kinds = mask_obj(dict(part.function_call.args), vault)
        fc = part.function_call.model_copy(update={"args": args})
        return part.model_copy(update={"function_call": fc}), kinds
    if part.function_response is not None and part.function_response.response:
        resp, kinds = mask_obj(dict(part.function_response.response), vault)
        fr = part.function_response.model_copy(update={"response": resp})
        return part.model_copy(update={"function_response": fr}), kinds
    return part, []


def guard_model_input(
    callback_context: CallbackContext, llm_request: LlmRequest
) -> LlmResponse | None:
    """Validate the latest user input and mask PII/PHI in the whole request."""
    state = callback_context.state
    user_text = _last_user_text(llm_request)
    if len(user_text) > MAX_USER_CHARS:
        _log_event(state, "input_too_long", f"{len(user_text)} chars")
        return _text_reply(
            "That message is too long for me to process safely. Could you send the key "
            "details in a shorter message?"
        )
    if user_text and _INJECTION.search(user_text):
        _log_event(state, "prompt_injection", user_text)
        return _text_reply(
            "I can only help with your motor claim, and I can't change how claims are "
            "assessed. Tell me what happened to your vehicle and I'll take it from there."
        )

    vault = _vault(state)
    found: list[str] = []
    new_contents: list[types.Content] = []
    # Build new Content objects so the stored session events are never modified.
    for content in llm_request.contents or []:
        parts = []
        for part in content.parts or []:
            masked, kinds = _mask_part(part, vault)
            parts.append(masked)
            found += kinds
        new_contents.append(types.Content(role=content.role, parts=parts))
    llm_request.contents = new_contents
    if found:
        state[sk.PII_VAULT] = vault.to_state()
    return None


def restore_model_output(
    callback_context: CallbackContext, llm_response: LlmResponse
) -> LlmResponse | None:
    """Put the claimant's own details back into the reply they will read."""
    if not llm_response.content or not llm_response.content.parts:
        return None
    vault = _vault(callback_context.state)
    if not vault.by_token:
        return None
    changed = False
    for part in llm_response.content.parts:
        if part.text and "<" in part.text:
            restored = vault.restore(part.text)
            if restored != part.text:
                part.text = restored
                changed = True
    return llm_response if changed else None


# --------------------------------------------------------------------------- tools


def _check_args(args: dict[str, Any]) -> str | None:
    for key, value in args.items():
        if isinstance(value, str) and len(value) > MAX_ARG_CHARS:
            return f"argument '{key}' is too long"
        if isinstance(value, list):
            if len(value) > MAX_LIST_ITEMS:
                return f"argument '{key}' has too many items"
            if any(isinstance(v, str) and len(v) > MAX_ARG_CHARS for v in value):
                return f"an item in '{key}' is too long"
    return None


def guard_tool_call(
    tool: BaseTool, args: dict[str, Any], tool_context: ToolContext
) -> dict[str, Any] | None:
    """Allow-list check, argument limits, then restore PII tokens for the tool."""
    agent = tool_context.agent_name
    allowed = TOOL_ALLOWLIST.get(agent, frozenset())
    if tool.name not in allowed:
        _log_event(tool_context.state, "tool_blocked", f"{agent} -> {tool.name}")
        return {"status": "error", "error": f"Tool '{tool.name}' is not available to {agent}."}
    problem = _check_args(args)
    if problem:
        _log_event(tool_context.state, "bad_tool_args", f"{tool.name}: {problem}")
        return {"status": "error", "error": problem}
    vault = _vault(tool_context.state)
    if vault.by_token:
        restored = restore_obj(args, vault)
        args.clear()
        args.update(restored)
    return None


def validate_tool_output(
    tool: BaseTool, args: dict[str, Any], tool_context: ToolContext, tool_response: Any
) -> dict[str, Any] | None:
    """Reject structured tool results that do not match their schema."""
    schema = TOOL_OUTPUT_SCHEMAS.get(tool.name)
    if schema is None or not isinstance(tool_response, dict):
        return None
    if tool_response.get("status") != "ok":
        return None
    try:
        schema.model_validate(tool_response.get("result"))
    except ValidationError as exc:
        _log_event(tool_context.state, "invalid_tool_output", f"{tool.name}: {exc.error_count()}")
        return {"status": "error",
                "error": f"{tool.name} produced an invalid result; do not use it."}
    return None
