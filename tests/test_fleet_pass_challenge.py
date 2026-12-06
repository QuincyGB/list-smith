"""Next-20 items 13 + 16 for list-smith.

Item 13: both priced routes' 402 challenges carry the Fleet Pass
value line in the challenge's `fleet-pass` extension — $5 prepaid
credit (StallRow POST /v1/fleet-pass, 90-day expiry) spends at list
price fleet-wide; per-route call math at each route's list price.
Item 16: the app-served agent card declares the a2a-x402 extension
in capabilities.extensions, like route-verdict's card.
"""

import base64
import json

from fastapi.testclient import TestClient

from app import main
from app.config import load_settings
from app.discovery import agent_card

A2A_X402_URI = "https://github.com/google-a2a/a2a-x402/v0.1"


def _challenge(path, payload):
    client = TestClient(main.app, raise_server_exceptions=False)
    r = client.post(path, json=payload)
    assert r.status_code == 402, (path, r.text)
    header = r.headers.get("payment-required")
    assert header, f"{path}: payment-required header missing"
    challenge = json.loads(base64.b64decode(header))
    assert r.json() == challenge, "body must mirror header challenge"
    return challenge


def test_grade_challenge_carries_fleet_pass_math():
    ch = _challenge("/v1/grade", {"resource_url": "https://x.example/v1/y"})
    info = ch["extensions"]["fleet-pass"]["info"]
    # grade is $0.03: $5 -> 166 calls, $20 -> 666.
    assert "166 calls" in info["description"] and "666" in info["description"]
    assert "90-day" in info["description"] and "x-fleet-pass" in info["description"]
    assert ch["accepts"][0]["amount"] == "30000"
    assert len(ch["resource"]["description"]) <= 500


def test_fix_challenge_carries_fleet_pass_math():
    ch = _challenge(
        "/v1/fix",
        {"resource_url": "https://x.example/v1/y", "sample": {"ok": True}},
    )
    info = ch["extensions"]["fleet-pass"]["info"]
    # fix is $0.10: $5 -> 50 calls, $20 -> 200.
    assert "50 calls" in info["description"] and "200" in info["description"]
    assert ch["accepts"][0]["amount"] == "100000"
    assert len(ch["resource"]["description"]) <= 500


def test_agent_card_declares_a2a_x402():
    card = agent_card(load_settings(), "https://stall.example")
    exts = card["capabilities"]["extensions"]
    assert [e["uri"] for e in exts] == [A2A_X402_URI]
    assert exts[0]["required"] is True
