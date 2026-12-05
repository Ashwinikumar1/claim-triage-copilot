# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""Adjuster dashboard: a small FastAPI app over the claim store.

Read-only HTML pages list claims with scores and decisions. Recording a decision is a
JSON API call that needs a bearer token (DASHBOARD_TOKEN, sourced from Secret Manager
in the cloud). With no token configured, the write endpoint fails closed.
"""

from __future__ import annotations

import logging
import os
import re
import secrets
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from claimsdesk.domain.models import ClaimRecord
from claimsdesk.services import get_services
from claimsdesk.store.base import AdjusterDecision, ClaimStore

logger = logging.getLogger(__name__)
HERE = Path(__file__).resolve().parent
CLAIM_ID_RE = re.compile(r"^CLM-\d{8}-[0-9A-F]{6}$")

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'none'; style-src 'self'; img-src 'self'; "
        "object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cache-Control": "no-store",
}


class DecisionIn(BaseModel):
    decision: AdjusterDecision
    note: str | None = Field(default=None, max_length=500)


def get_store() -> ClaimStore:
    return get_services().store


def require_token(authorization: Annotated[str | None, Header()] = None) -> None:
    expected = os.getenv("DASHBOARD_TOKEN", "")
    if not expected:
        # Fail closed: no configured secret means no writes.
        raise HTTPException(status_code=503, detail="Decisions are disabled on this instance.")
    supplied = (authorization or "").removeprefix("Bearer ").strip()
    if not secrets.compare_digest(supplied.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Unauthorised")


def _valid_id(claim_id: str) -> str:
    if not CLAIM_ID_RE.match(claim_id):
        raise HTTPException(status_code=404, detail="Claim not found")
    return claim_id


def _base(request: Request) -> str:
    """Mount prefix (e.g. /dashboard when served inside the ADK API server)."""
    return str(request.scope.get("root_path", "")).rstrip("/")


def create_app() -> FastAPI:
    # TODO(security): put the dashboard behind Identity-Aware Proxy (Cloud Run + IAP) so
    # only adjusters can read it, and add rate limiting via Cloud Armor in front of it.
    app = FastAPI(title="Larkspur Claims Desk", docs_url=None, redoc_url=None,
                  openapi_url=None)
    templates = Jinja2Templates(directory=str(HERE / "templates"))  # autoescape on for .html
    app.mount("/static", StaticFiles(directory=str(HERE / "static")), name="static")

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        for k, v in SECURITY_HEADERS.items():
            response.headers.setdefault(k, v)
        return response

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request, store: Annotated[ClaimStore, Depends(get_store)]):
        claims = store.list(200)
        counts = {
            "total": len(claims),
            "siu": sum(c.route == "siu_review" for c in claims),
            "recoveries": sum(c.subrogation for c in claims),
            "payable": sum(c.payable for c in claims),
        }
        return templates.TemplateResponse(request, "index.html",
                                          {"claims": claims, "counts": counts,
                                           "base": _base(request)})

    @app.get("/claims/{claim_id}", response_class=HTMLResponse)
    def claim_page(claim_id: str, request: Request,
                   store: Annotated[ClaimStore, Depends(get_store)]):
        record = store.get(_valid_id(claim_id))
        if record is None:
            raise HTTPException(status_code=404, detail="Claim not found")
        return templates.TemplateResponse(request, "claim.html",
                                          {"c": record, "base": _base(request)})

    @app.get("/api/claims", response_model=list[ClaimRecord])
    def api_claims(store: Annotated[ClaimStore, Depends(get_store)], limit: int = 100):
        return store.list(limit)

    @app.get("/api/claims/{claim_id}", response_model=ClaimRecord)
    def api_claim(claim_id: str, store: Annotated[ClaimStore, Depends(get_store)]):
        record = store.get(_valid_id(claim_id))
        if record is None:
            raise HTTPException(status_code=404, detail="Claim not found")
        return record

    @app.post("/api/claims/{claim_id}/decision", dependencies=[Depends(require_token)])
    def api_decide(claim_id: str, body: DecisionIn,
                   store: Annotated[ClaimStore, Depends(get_store)]):
        if not store.record_decision(_valid_id(claim_id), body.decision, body.note):
            raise HTTPException(status_code=404, detail="Claim not found")
        logger.info("decision recorded for %s: %s", claim_id, body.decision)
        return {"claim_id": claim_id, "decision": body.decision}

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    return app


app = create_app()
