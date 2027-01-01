"""x402dash parity (2027-01-01): GET and HEAD on a priced route must
answer with the same 402 challenge an unpaid POST returns.

x402dash checks terms with GET/HEAD; the routes are POST-only, so it
got a bare 405 with no PAYMENT-REQUIRED header and rejected the
listing. The middleware shim replays GET/HEAD through the payment
middleware as an unpaid POST and returns that challenge. This test
pins the fixture: identical terms across methods, no HEAD body, POST
behaviour unchanged, free routes untouched, and the shim fail-closed
against funding headers (a GET carrying a Fleet Pass id must still
get the 402, never a debit or a delivery).
"""

import pytest
from fastapi.testclient import TestClient

from app import main

CASES = {
    "/v1/grade": {"resource_url": "https://target.example.com/v1/thing"},
    "/v1/fix": {"resource_url": "https://target.example.com/v1/thing"},
}


@pytest.fixture(scope="module")
def client():
    return TestClient(main.app, raise_server_exceptions=False)


@pytest.mark.parametrize("path", sorted(CASES))
def test_get_and_head_match_post_challenge(client, path):
    post = client.post(path, json=CASES[path])
    assert post.status_code == 402, (path, post.text)
    post_header = post.headers.get("payment-required")
    assert post_header, f"{path}: POST challenge header missing"

    get = client.get(path)
    assert get.status_code == 402, (path, get.status_code, get.text)
    assert get.headers.get("payment-required") == post_header, (
        f"{path}: GET challenge differs from POST"
    )
    assert get.content == post.content, f"{path}: GET body differs from POST"

    head = client.head(path)
    assert head.status_code == 402, (path, head.status_code)
    assert head.headers.get("payment-required") == post_header, (
        f"{path}: HEAD challenge differs from POST"
    )
    assert head.content == b"", f"{path}: HEAD returned a body"
    assert head.headers.get("content-length") == str(len(get.content)), (
        f"{path}: HEAD content-length is not the GET body length"
    )


def test_free_route_untouched(client):
    r = client.get("/health")
    assert r.status_code == 200, (r.status_code, r.text)


def test_get_with_funding_header_still_gets_challenge(client):
    r = client.get(
        "/v1/grade",
        headers={"x-fleet-pass": "fpass_00000000000000000000000000000000"},
    )
    assert r.status_code == 402, (r.status_code, r.text)
    assert r.headers.get("payment-required"), "challenge header missing"
