"""Next-20 items 13 + 16 for list-smith.

Item 13, trimmed 2026-12-12 for the default-aiohttp header budget:
both priced routes' 402 challenges carry the compact Fleet Pass
extension (product/buy/price/header only); full terms remain on
StallRow's fleet-pass and discovery surfaces.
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


def test_grade_challenge_carries_compact_fleet_pass():
    ch = _challenge("/v1/grade", {"resource_url": "https://x.example/v1/y"})
    info = ch["extensions"]["fleet-pass"]["info"]
    assert info == {
        "product": "Fleet Pass",
        "buy": "POST https://stall-row-production.up.railway.app/v1/fleet-pass",
        "pass_price_usd": "5.00",
        "header": "x-fleet-pass",
    }
    assert ch["accepts"][0]["amount"] == "30000"
    assert len(ch["resource"]["description"]) <= 500


def test_fix_challenge_carries_compact_fleet_pass():
    ch = _challenge(
        "/v1/fix",
        {"resource_url": "https://x.example/v1/y", "sample": {"ok": True}},
    )
    info = ch["extensions"]["fleet-pass"]["info"]
    assert set(info) == {"product", "buy", "pass_price_usd", "header"}
    assert info["header"] == "x-fleet-pass"
    assert ch["accepts"][0]["amount"] == "100000"
    assert len(ch["resource"]["description"]) <= 500


def test_agent_card_declares_a2a_x402():
    card = agent_card(load_settings(), "https://stall.example")
    exts = card["capabilities"]["extensions"]
    assert [e["uri"] for e in exts] == [A2A_X402_URI]
    assert exts[0]["required"] is True
