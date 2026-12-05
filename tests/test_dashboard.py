# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from claimsdesk.dashboard.app import create_app
from claimsdesk.pipeline import process_claim
from claimsdesk.store.firestore_store import FirestoreClaimStore


@pytest.fixture
def client(services, sample_fnols):
    for fnol in sample_fnols.values():
        process_claim(services, fnol)
    return TestClient(create_app())


def test_index_lists_claims_sorted_by_fraud_score(client):
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.text
    assert html.count("/claims/CLM-") == 6
    assert "Devika" not in html and "D***** R*****" in html
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert "script-src 'none'" in resp.headers["Content-Security-Policy"]
    data = client.get("/api/claims").json()
    assert data[0]["route"] == "siu_review"
    assert [d["fraud_score"] for d in data] == sorted((d["fraud_score"] for d in data),
                                                      reverse=True)


def test_claim_page_and_unknown_ids(client):
    claim_id = client.get("/api/claims").json()[0]["claim_id"]
    assert client.get(f"/claims/{claim_id}").status_code == 200
    assert client.get("/claims/CLM-20260101-ABCDEF").status_code == 404
    assert client.get("/claims/..%2F..%2Fetc").status_code == 404


def test_template_output_is_escaped(services, sample_fnols, client):
    rec = services.store.list(1)[0]
    services.store.save(rec.model_copy(update={"headline": "<script>alert(1)</script> test"}))
    html = client.get(f"/claims/{rec.claim_id}").text
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_decision_requires_token(client, monkeypatch):
    claim_id = client.get("/api/claims").json()[0]["claim_id"]
    body = {"decision": "refer_siu", "note": "Photos do not match narrative"}
    monkeypatch.delenv("DASHBOARD_TOKEN", raising=False)
    assert client.post(f"/api/claims/{claim_id}/decision", json=body).status_code == 503
    monkeypatch.setenv("DASHBOARD_TOKEN", "test-token-value")
    assert client.post(f"/api/claims/{claim_id}/decision", json=body).status_code == 401
    ok = client.post(f"/api/claims/{claim_id}/decision", json=body,
                     headers={"Authorization": "Bearer test-token-value"})
    assert ok.status_code == 200
    assert client.get(f"/api/claims/{claim_id}").json()["adjuster_decision"] == "refer_siu"
    bad = client.post(f"/api/claims/{claim_id}/decision", json={"decision": "deny"},
                      headers={"Authorization": "Bearer test-token-value"})
    assert bad.status_code == 422


def test_unused_methods_are_rejected(client):
    assert client.delete("/api/claims").status_code == 405
    assert client.put("/").status_code == 405


class _FakeSnap:
    def __init__(self, data):
        self._d = data

    @property
    def exists(self):
        return self._d is not None

    def to_dict(self):
        return dict(self._d)


class _FakeDoc:
    def __init__(self, db, key):
        self.db, self.key = db, key

    def set(self, data, merge=False):
        self.db[self.key] = {**self.db.get(self.key, {}), **data} if merge else data

    def get(self):
        return _FakeSnap(self.db.get(self.key))

    def update(self, data):
        self.db[self.key].update(data)


class _FakeQuery:
    def __init__(self, db, n=None):
        self.db, self.n = db, n

    def limit(self, n):
        return _FakeQuery(self.db, n)

    def stream(self):
        rows = sorted(self.db.values(), key=lambda r: r["fraud_score"], reverse=True)
        return [_FakeSnap(r) for r in rows[: self.n]]


class _FakeCollection:
    def __init__(self):
        self.db = {}

    def document(self, key):
        return _FakeDoc(self.db, key)

    def order_by(self, field, direction):
        return _FakeQuery(self.db)


class _FakeFirestore:
    def __init__(self):
        self.col = _FakeCollection()

    def collection(self, name):
        return self.col


def test_firestore_adapter_matches_the_store_interface(services, sample_fnols):
    store = FirestoreClaimStore(client=_FakeFirestore())
    services._store = store
    for fnol in sample_fnols.values():
        process_claim(services, fnol)
    claims = store.list(10)
    assert len(claims) == 6 and claims[0].route == "siu_review"
    assert store.record_decision(claims[0].claim_id, "refer_siu", None)
    assert store.get(claims[0].claim_id).adjuster_decision == "refer_siu"
    assert not store.record_decision("CLM-20000101-000000", "approve_repair", None)
