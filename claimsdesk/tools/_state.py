# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""Helpers for reading and writing typed objects in ADK session state."""

from __future__ import annotations

from typing import Any

from google.adk.tools import ToolContext
from pydantic import BaseModel

from claimsdesk import state_keys as sk
from claimsdesk.domain.handoff import make_claim_id
from claimsdesk.domain.models import FnolDraft


def ok(result: Any, **extra: Any) -> dict[str, Any]:
    if isinstance(result, BaseModel):
        result = result.model_dump(mode="json")
    return {"status": "ok", "result": result, **extra}


def error(message: str, **extra: Any) -> dict[str, Any]:
    return {"status": "error", "error": message, **extra}


def load[M: BaseModel](ctx: ToolContext, key: str, model: type[M]) -> M | None:
    raw = ctx.state.get(key)
    return model.model_validate(raw) if raw else None


def save(ctx: ToolContext, key: str, value: BaseModel | None) -> None:
    ctx.state[key] = value.model_dump(mode="json") if value is not None else None


def load_fnol(ctx: ToolContext) -> FnolDraft:
    return load(ctx, sk.FNOL, FnolDraft) or FnolDraft()


def claim_id(ctx: ToolContext, fnol: FnolDraft) -> str:
    cid = ctx.state.get(sk.CLAIM_ID)
    if not cid and fnol.is_complete():
        cid = make_claim_id(fnol)
        ctx.state[sk.CLAIM_ID] = cid
    return cid or "DRAFT"
