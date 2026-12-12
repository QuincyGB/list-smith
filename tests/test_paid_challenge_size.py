"""Regression pin for the 2026-11-22 token-verdict /v1/pre-trade outage.

Root cause (fleet-wide lesson): the unpaid 402 challenge travels
base64-encoded in the PAYMENT-REQUIRED response header, and the
Bazaar extension embeds the route's output schema in that challenge.
Adding the W2 next_check/evidence properties to an output schema
pushed token-verdict pre-trade's live header past the Railway
edge's ~16 KB response-header limit — the edge dropped the response
and every unpaid probe got an empty reply.

The W2 upgrades therefore attach in the delivery path only, never
in discovery output schemas. This test pins the budget so no future
schema growth re-crosses it silently: every paid route's
PAYMENT-REQUIRED header must stay at most 7,500 chars in the test
environment. 2026-12-12: default aiohttp rejects header lines over
8,190 bytes, so 7,500 is now the binding budget with margin.
"""

from fastapi.testclient import TestClient

from app import main

CASES = (
    ("/v1/grade", {"resource_url": "https://target.example.com/v1/thing"}),
    (
        "/v1/fix",
        {
            "resource_url": "https://target.example.com/v1/thing",
            "sample_output": {"a": 1},
        },
    ),
)

HEADER_BUDGET = 7_500


def test_402_challenge_headers_stay_under_edge_limit():
    client = TestClient(main.app, raise_server_exceptions=False)
    for path, payload in CASES:
        r = client.post(path, json=payload)
        assert r.status_code == 402, (path, r.text)
        header = r.headers.get("payment-required")
        assert header, f"{path}: payment-required header missing"
        assert len(header) <= HEADER_BUDGET, (
            f"{path}: payment-required header is {len(header)} chars "
            f"(budget {HEADER_BUDGET}); an oversized challenge header "
            "breaks default aiohttp buyers and risks the Railway edge"
        )
