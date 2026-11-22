"""W2 response upgrades: next_check + evidence on paid deliveries.

Shape mirrors the fleet reference (token-verdict
app/response_upgrades.py): handlers emit neither block; the delivery
layer (_attach_loop_offer) attaches both, filling settlement_tx from
the settlement receipt header when one is present. The fleet-internal
unpaid path calls the handler directly and never carries the blocks.
"""

import asyncio
import base64
import json
from types import SimpleNamespace

from fastapi.responses import JSONResponse

import app.main as main
from app.response_upgrades import NEXT_CHECKS, attach_upgrades, canonical_input_hash

TARGET = "https://target.example.com/v1/thing"
GRADE_INPUT = {"resource_url": TARGET}
FIX_INPUT = {"resource_url": TARGET, "sample_output": {"a": 1}}


def test_next_check_map():
    assert NEXT_CHECKS["/v1/grade"] == {
        "name": "fix",
        "path": "/v1/fix",
        "price_usd": 0.10,
    }
    assert NEXT_CHECKS["/v1/fix"] == {
        "name": "grade",
        "path": "/v1/grade",
        "price_usd": 0.03,
    }


def test_attach_upgrades_shape_and_hash():
    result = attach_upgrades({"grade": 91}, "/v1/grade", GRADE_INPUT)
    assert result["next_check"]["path"] == "/v1/fix"
    ev = result["evidence"]
    assert ev["settlement_tx"] is None
    assert ev["input_hash"] == canonical_input_hash(GRADE_INPUT)
    assert ev["timestamp"].endswith("Z")
    assert canonical_input_hash({"b": 1, "a": 2}) == canonical_input_hash({"a": 2, "b": 1})


def test_attach_upgrades_passes_errors_through():
    resp = JSONResponse({"error": "nope"}, status_code=422)
    assert attach_upgrades(resp, "/v1/grade", {}) is resp


def _request(path, paid_input):
    return SimpleNamespace(
        method="POST",
        url=SimpleNamespace(path=path),
        headers={},
        state=SimpleNamespace(paid_input=paid_input),
    )


def test_delivery_layer_grade_attaches_upgrades_and_fills_settlement_tx():
    receipt = base64.b64encode(
        json.dumps({"transaction": "0xdeadbeef", "payer": "0xpayer", "network": "eip155:8453"}).encode()
    ).decode()
    response = JSONResponse({"grade": 91}, headers={"payment-response": receipt})
    out = asyncio.run(main._attach_loop_offer(_request("/v1/grade", GRADE_INPUT), response))
    data = json.loads(out.body)
    assert data["grade"] == 91
    assert "verdict_row_loop" in data
    assert data["next_check"] == {"name": "fix", "path": "/v1/fix", "price_usd": 0.10}
    assert data["evidence"]["settlement_tx"] == "0xdeadbeef"
    assert data["evidence"]["input_hash"] == canonical_input_hash(GRADE_INPUT)
    assert data["evidence"]["timestamp"].endswith("Z")


def test_delivery_layer_fix_chains_back_to_grade_no_receipt():
    response = JSONResponse({"package": {"description": "repaired"}})
    out = asyncio.run(main._attach_loop_offer(_request("/v1/fix", FIX_INPUT), response))
    data = json.loads(out.body)
    assert data["next_check"] == {"name": "grade", "path": "/v1/grade", "price_usd": 0.03}
    assert data["evidence"]["settlement_tx"] is None
    assert data["evidence"]["input_hash"] == canonical_input_hash(FIX_INPUT)


def test_delivery_layer_error_body_carries_no_upgrades():
    response = JSONResponse({"error": "no route", "code": "no_route"})
    out = asyncio.run(main._attach_loop_offer(_request("/v1/grade", GRADE_INPUT), response))
    data = json.loads(out.body)
    assert "next_check" not in data and "evidence" not in data
