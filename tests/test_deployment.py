# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import pytest

from deployment.agent_engine import build_create_config, main, parse_secret_env


def test_secret_refs_are_parsed_without_values():
    refs = parse_secret_env("DASHBOARD_TOKEN=claims-token, PARTNER_KEY=partner-key:4")
    assert refs == {
        "DASHBOARD_TOKEN": {"secret": "claims-token", "version": "latest"},
        "PARTNER_KEY": {"secret": "partner-key", "version": "4"},
    }
    with pytest.raises(ValueError):
        parse_secret_env("lower=bad")


def test_create_config_is_env_driven():
    cfg = build_create_config({
        "STAGING_BUCKET": "gs://bucket",
        "CLAIMSDESK_MODEL": "gemini-2.5-pro",
        "AGENT_ENGINE_SERVICE_ACCOUNT": "claims-agent@demo.iam.gserviceaccount.com",
        "SECRET_ENV_VARS": "DASHBOARD_TOKEN=claims-token",
        "UNRELATED": "ignored",
    })
    assert cfg["env_vars"]["CLAIMSDESK_MODEL"] == "gemini-2.5-pro"
    assert cfg["env_vars"]["CLAIMSDESK_STORE"] == "firestore"
    assert cfg["env_vars"]["DASHBOARD_TOKEN"] == {"secret": "claims-token", "version": "latest"}
    assert "UNRELATED" not in cfg["env_vars"]
    assert cfg["service_account"].startswith("claims-agent@")
    assert cfg["extra_packages"] == ["claimsdesk", "data"]


def test_create_requires_bucket():
    with pytest.raises(ValueError):
        build_create_config({})


def test_cli_dry_run(monkeypatch, capsys):
    monkeypatch.setenv("STAGING_BUCKET", "gs://bucket")
    main(["create", "--dry-run"])
    assert '"staging_bucket": "gs://bucket"' in capsys.readouterr().out
