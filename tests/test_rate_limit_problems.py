"""Rate limit (item 12) + RFC 9457 problems (item 10) — deploy-all2.

RateLimit unit tests drive the ASGI wrapper with synthetic scopes (no
shared app state, so the burst test cannot poison other tests).
Integration tests assert the limiter's headers ride along on real
responses and that the 402 challenge is untouched, and that validation
errors carry the problem+json shape with legacy fields preserved.
"""

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.rate_limit import RateLimit


async def _ok_app(scope, receive, send):
    await send({"type": "http.response.start", "status": 402, "headers": []})
    await send({"type": "http.response.body", "body": b"{}"})


def call_asgi(app, ip="1.2.3.4", path="/v1/grade"):
    scope = {
        "type": "http",
        "method": "POST",
        "path": path,
        "headers": [],
        "client": (ip, 12345),
        "server": ("test", 80),
        "scheme": "http",
    }
    sent = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    start = next(m for m in sent if m["type"] == "http.response.start")
    headers = {k.decode(): v.decode() for k, v in start["headers"]}
    body = b"".join(m.get("body", b"") for m in sent
                    if m["type"] == "http.response.body")
    return start["status"], headers, body


def test_burst_gets_429_with_retry_after_then_refills():
    now = [1000.0]
    rl = RateLimit(_ok_app, capacity=2, refill_per_s=1.0, clock=lambda: now[0])
    assert call_asgi(rl)[0] == 402
    assert call_asgi(rl)[0] == 402
    status, headers, body = call_asgi(rl)
    assert status == 429
    assert "retry-after" in headers
    parsed = json.loads(body)
    assert parsed["error"] == "rate_limited"
    assert parsed["code"] == "rate_limited"
    assert parsed["settled"] is False
    now[0] += 2.0
    assert call_asgi(rl)[0] == 402


def test_buckets_are_per_client():
    rl = RateLimit(_ok_app, capacity=1, refill_per_s=0.0)
    assert call_asgi(rl, ip="1.1.1.1")[0] == 402
    assert call_asgi(rl, ip="1.1.1.1")[0] == 429
    assert call_asgi(rl, ip="2.2.2.2")[0] == 402


def test_allowed_responses_carry_ratelimit_headers():
    rl = RateLimit(_ok_app, capacity=120, refill_per_s=2.0)
    status, headers, _ = call_asgi(rl)
    assert status == 402
    assert headers["ratelimit-limit"] == "120"
    assert headers["ratelimit-remaining"] == "119"


@pytest.fixture()
def client():
    return TestClient(main.app, raise_server_exceptions=False)


def test_health_carries_ratelimit_headers(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.headers.get("ratelimit-limit") == "120"


def test_unpaid_402_challenge_untouched_but_headered(client):
    r = client.post("/v1/grade", json={"resource_url": "https://x.example/v1/y"})
    assert r.status_code == 402
    assert r.headers.get("payment-required")
    assert r.headers.get("ratelimit-limit") == "120"


def test_validation_error_is_problem_json_with_legacy_fields(client, monkeypatch):
    async def passthrough(request, call_next):
        return await call_next(request)

    monkeypatch.setattr(main, "_payment_middleware", passthrough)
    r = client.post("/v1/grade", json={})
    assert r.status_code == 422
    assert r.headers["content-type"].startswith("application/problem+json")
    body = r.json()
    # Legacy fields, exact values as before the extension.
    assert body["code"] == "validation_error"
    assert "'resource_url' is required" in body["error"]
    # RFC 9457 members.
    assert body["type"] == "https://verdictrow.com/errors/validation_error"
    assert body["title"] == "Invalid input"
    assert body["status"] == 422
    assert body["detail"] == body["error"]
    assert body["instance"] == "/v1/grade"
    assert body["retryable"] is False
    assert body["settled"] is False
