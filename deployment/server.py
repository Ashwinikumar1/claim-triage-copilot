# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""Cloud Run entrypoint: the ADK API server with the adjuster dashboard mounted.

    uvicorn deployment.server:app --host 127.0.0.1 --port 8080   # local
"""

from __future__ import annotations

import os
from pathlib import Path

from google.adk.cli.fast_api import get_fast_api_app

from claimsdesk.dashboard.app import create_app as create_dashboard

AGENTS_DIR = Path(__file__).resolve().parent.parent

_origins = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "").split(",") if o.strip()]

app = get_fast_api_app(
    agents_dir=str(AGENTS_DIR),
    session_service_uri=os.getenv("SESSION_SERVICE_URI") or None,
    allow_origins=_origins or None,
    web=os.getenv("SERVE_WEB_UI", "").lower() in {"1", "true", "yes"},
    trace_to_cloud=os.getenv("TRACE_TO_CLOUD", "").lower() in {"1", "true", "yes"},
)
app.mount("/dashboard", create_dashboard())
