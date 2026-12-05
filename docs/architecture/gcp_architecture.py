# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""Renders docs/architecture/gcp_architecture.png (needs Graphviz and `pip install diagrams`).

    python docs/architecture/gcp_architecture.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(__file__))

from gcparch import Arch  # noqa: E402

d = Arch(
    "ADK Insurance Claims Agent — Google Cloud Architecture",
    "us-central1  ·  ADK agent graph on Vertex AI Agent Engine  ·  Gemini 2.5 Flash for chat and photos",
)


def edge(a, b, label="", kind="deploy", **attrs):
    """Arch.edge plus raw Graphviz attributes (weight, minlen, ...)."""
    d.edge(a, b, label, kind=kind)
    if attrs:
        extra = "".join(f", {k}={v}" for k, v in attrs.items())
        d.edges[-1] = d.edges[-1].replace("];", f"{extra}];")


with d.group("ext", "Users", "external"):
    d.card("claimant", "user", "Claimant", "chat + damage photos\nmultilingual")
    d.card("adjuster", "users", "Claims adjusters", "review queue, decisions")

with d.group("gcp", "Google Cloud Project", "outer"):
    with d.group("engine", "Vertex AI Agent Engine", "blue"):
        d.card("agent", "vertex", "ADK agent graph", "claims_router + 6 specialists\nPII guardrail callbacks")
    with d.group("run", "Cloud Run (private)", "blue"):
        d.card("api", "run", "API server + dashboard", "get_fast_api_app\nFastAPI /dashboard")
    with d.group("data", "Claim data", "orange"):
        d.card("firestore", "firestore", "Firestore", "claim records\nadjuster decisions")

with d.group("ai", "Vertex AI", "green"):
    d.card("gemini", "gemini", "Gemini 2.5 Flash", "reasoning + vision\nJSON response schema", border="#34A853")

# main path: claimant -> agent graph -> Gemini
edge("claimant", "agent", "chat + photos", minlen=2, weight=10)
edge("agent", "gemini", "masked prompts", kind="gemini", minlen=2, weight=10)
edge("agent", "firestore", "hand-off", weight=0)
# adjuster path
edge("adjuster", "api", "HTTPS", minlen=2, weight=10)
edge("api", "firestore", "decisions", weight=10)

d.stack("claimant", "adjuster")
d.stack("agent", "api")

print(d.render(os.path.join(os.path.dirname(os.path.abspath(__file__)), "gcp_architecture")))
