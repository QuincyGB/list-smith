"""Fleet-internal grade-wallet gate (2026-12-25): /v1/internal/
grade-wallet serves only the fleet (StallRow's morning-digest),
only with the shared secret, and does not exist when the secret is
unset — the same discipline as /v1/internal/grade."""

import pytest
from fastapi.testclient import TestClient

import app.main as main

BODY = {"address": "0xb33552AD6a8Db13Da464674C40b90A82f80C79D5"}


@pytest.fixture()
def client():
    return TestClient(main.app, raise_server_exceptions=False)


def _set_secret(value):
    object.__setattr__(main.settings, "fleet_internal_secret", value)


def test_grade_wallet_internal_404s_when_secret_unset(client):
    _set_secret(None)
    r = client.post("/v1/internal/grade-wallet", json=BODY)
    assert r.status_code == 404


def test_grade_wallet_internal_403s_on_wrong_secret(client):
    _set_secret("test-secret")
    r = client.post(
        "/v1/internal/grade-wallet",
        json=BODY,
        headers={"x-fleet-internal-secret": "nope"},
    )
    assert r.status_code == 403


def test_grade_wallet_internal_absent_from_manifest(client):
    _set_secret("test-secret")
    body = client.get("/.well-known/x402").json()
    urls = [r["resource"] for r in body["resources"]]
    assert not any("internal" in u for u in urls)
