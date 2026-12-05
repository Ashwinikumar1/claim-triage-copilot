# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""Deploy, query and delete the claims desk on Vertex AI Agent Engine.

    uv run python deployment/agent_engine.py create [--dry-run]
    uv run python deployment/agent_engine.py query projects/.../reasoningEngines/123 \
        --message "Does policy LMI-TP-200118 cover my own car?"
    uv run python deployment/agent_engine.py delete projects/.../reasoningEngines/123

Configuration comes from the environment (see .env.example):

    GOOGLE_CLOUD_PROJECT, GOOGLE_CLOUD_LOCATION, STAGING_BUCKET   required for create
    AGENT_ENGINE_DISPLAY_NAME, AGENT_ENGINE_SERVICE_ACCOUNT       optional
    CLAIMSDESK_MODEL, CLAIMSDESK_LIVE_VISION, CLAIMSDESK_STORE    passed through
    SECRET_ENV_VARS   comma list NAME=secret-id[:version]; each becomes a Secret Manager
                      reference, so secret values never appear in code or config.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PASSTHROUGH_ENV = (
    "CLAIMSDESK_MODEL",
    "CLAIMSDESK_VISION_MODEL",
    "CLAIMSDESK_LIVE_VISION",
    "CLAIMSDESK_STORE",
    "CLAIMSDESK_FIRESTORE_COLLECTION",
)
REQUIREMENTS = [
    "google-adk>=2.0",
    "google-genai>=1.0",
    "google-cloud-aiplatform[agent_engines,adk]>=1.90",
    "google-cloud-firestore>=2.16",
    "pydantic>=2.7",
]
_ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")
_SECRET_ID = re.compile(r"^[A-Za-z0-9_-]{1,255}$")


def parse_secret_env(spec: str) -> dict[str, dict[str, str]]:
    """'API_KEY=my-secret:3,TOKEN=other' -> Secret Manager references by env name."""
    refs: dict[str, dict[str, str]] = {}
    for item in filter(None, (s.strip() for s in spec.split(","))):
        name, _, ref = item.partition("=")
        secret, _, version = ref.partition(":")
        if not (_ENV_NAME.match(name) and _SECRET_ID.match(secret)):
            raise ValueError(f"bad SECRET_ENV_VARS entry: {item!r}")
        refs[name] = {"secret": secret, "version": version or "latest"}
    return refs


def build_create_config(env: Mapping[str, str]) -> dict[str, Any]:
    """Agent Engine create config from environment variables. Pure, so it is testable."""
    bucket = env.get("STAGING_BUCKET", "")
    if not bucket.startswith("gs://"):
        raise ValueError("STAGING_BUCKET must be set to a gs:// URI")
    env_vars: dict[str, Any] = {k: env[k] for k in PASSTHROUGH_ENV if env.get(k)}
    env_vars.setdefault("CLAIMSDESK_STORE", "firestore")
    env_vars.update(parse_secret_env(env.get("SECRET_ENV_VARS", "")))
    config: dict[str, Any] = {
        "display_name": env.get("AGENT_ENGINE_DISPLAY_NAME") or "larkspur-claims-desk",
        "description": "Motor claims assistant: FNOL, damage, coverage, fraud, subrogation.",
        "staging_bucket": bucket,
        "requirements": REQUIREMENTS,
        "extra_packages": ["claimsdesk", "data"],
        "env_vars": env_vars,
    }
    if env.get("AGENT_ENGINE_SERVICE_ACCOUNT"):
        config["service_account"] = env["AGENT_ENGINE_SERVICE_ACCOUNT"]
    return config


def _client():  # pragma: no cover - live path
    import vertexai

    project = os.environ.get("GOOGLE_CLOUD_PROJECT")
    if not project:
        sys.exit("GOOGLE_CLOUD_PROJECT is not set")
    location = os.environ.get("GOOGLE_CLOUD_LOCATION", "us-central1")
    return vertexai.Client(project=project, location=location)


def cmd_create(args: argparse.Namespace) -> None:
    config = build_create_config(os.environ)
    if args.dry_run:
        print(json.dumps(config, indent=2))
        return
    from vertexai import agent_engines  # pragma: no cover - live path

    from claimsdesk.agent import root_agent

    os.chdir(ROOT)  # extra_packages are resolved relative to the working directory
    app = agent_engines.AdkApp(agent=root_agent, enable_tracing=True)
    remote = _client().agent_engines.create(agent=app, config=config)
    print("Created:", remote.api_resource.name)


def cmd_query(args: argparse.Namespace) -> None:  # pragma: no cover - live path
    remote = _client().agent_engines.get(name=args.resource)
    for event in remote.stream_query(user_id=args.user_id, message=args.message):
        content = event.get("content") or {}
        for part in content.get("parts", []):
            if part.get("text"):
                print(f"[{event.get('author')}] {part['text']}")
            if part.get("function_call"):
                print(f"[{event.get('author')}] tool -> {part['function_call'].get('name')}")


def cmd_delete(args: argparse.Namespace) -> None:  # pragma: no cover - live path
    _client().agent_engines.delete(name=args.resource, force=True)
    print("Deleted:", args.resource)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Agent Engine lifecycle for the claims desk")
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser("create", help="deploy a new Agent Engine")
    c.add_argument("--dry-run", action="store_true", help="print the config and exit")
    c.set_defaults(func=cmd_create)
    q = sub.add_parser("query", help="send one message to a deployed engine")
    q.add_argument("resource")
    q.add_argument("--message", default="Does policy LMI-TP-200118 cover damage to my car?")
    q.add_argument("--user-id", default="smoke-user")
    q.set_defaults(func=cmd_query)
    d = sub.add_parser("delete", help="delete a deployed engine")
    d.add_argument("resource")
    d.set_defaults(func=cmd_delete)
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
