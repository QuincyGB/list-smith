"""The grade family (2026-12-25): /v1/grade-wallet, /v1/grade-repo,
/v1/grade-contract — /v1/grade's scoring shape at the same $0.03,
fed only by sources the fleet already reads (Blockscout Base v2,
GitHub REST). Pure scoring is tested on fixture documents; the
paywall terms are tested unpaid; handler behaviour is tested with
the runners monkeypatched (no network)."""

import base64
import json
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

import app.main as main
from app import grade_family as gf

USDC = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
OWNER = "0xb33552AD6a8Db13Da464674C40b90A82f80C79D5"
WALLET = "0xb33552AD6a8Db13Da464674C40b90A82f80C79D5"
CONTRACT = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"


@pytest.fixture(scope="module")
def client():
    return TestClient(main.app, raise_server_exceptions=False)


def _challenge(response):
    raw = response.headers.get("payment-required")
    assert raw, "402 response must carry a payment-required header"
    return json.loads(base64.b64decode(raw))


@pytest.mark.parametrize(
    "path,body",
    [
        ("/v1/grade-wallet", {"address": WALLET}),
        ("/v1/grade-repo", {"repo": "QuincyGB/list-smith"}),
        ("/v1/grade-contract", {"address": CONTRACT}),
    ],
)
def test_unpaid_family_routes_paywall_at_grade_price(client, path, body):
    r = client.post(path, json=body)
    assert r.status_code == 402
    challenge = _challenge(r)
    assert challenge["x402Version"] == 2
    accepts = challenge["accepts"]
    assert len(accepts) == 1
    a = accepts[0]
    assert a["scheme"] == "exact"
    assert a["network"] == "eip155:8453"
    assert a["asset"] == USDC
    assert a["amount"] == "30000"  # $0.03 — the /v1/grade price point
    assert a["payTo"] == main.settings.pay_to == OWNER
    bazaar = challenge["extensions"]["bazaar"]
    assert bazaar["info"]["input"]["body"] == body


# --- wallet scoring ----------------------------------------------------------


def test_wallet_grade_clean_active_wallet():
    report = gf.grade_wallet_report(
        WALLET,
        {
            "is_contract": False,
            "coin_balance": "4200000000000000",
            "has_token_transfers": True,
            "has_tokens": True,
            "block_number_balance_updated_at": 22104511,
        },
        {
            "transactions_count": "137",
            "token_transfers_count": "96",
            "gas_usage_count": "8123456",
        },
    )
    assert report["found"] is True
    assert report["score"] == 100
    assert report["defects"] == []
    assert report["signals"]["transactions_count"] == 137


def test_wallet_grade_not_found_scores_zero():
    report = gf.grade_wallet_report(WALLET, None, None)
    assert report["found"] is False
    assert report["score"] == 0
    assert report["defects"][0]["severity"] == "critical"


def test_wallet_grade_empty_wallet_defects():
    report = gf.grade_wallet_report(
        WALLET,
        {"is_contract": False, "coin_balance": "0"},
        {"transactions_count": "0", "token_transfers_count": "0"},
    )
    names = {d["name"] for d in report["defects"]}
    assert "no transactions" in names
    assert "zero native balance" in names
    assert report["score"] == 100 - 12 - 4


def test_wallet_grade_rejects_bad_address():
    import asyncio

    with pytest.raises(ValueError):
        asyncio.run(gf.run_grade_wallet("not-an-address"))


# --- contract scoring --------------------------------------------------------


def test_contract_grade_verified_clean():
    report = gf.grade_contract_report(
        CONTRACT,
        {"is_contract": True, "creator_address_hash": "0xabc"},
        {
            "is_verified": True,
            "is_partially_verified": False,
            "compiler_version": "v0.8.20",
            "optimization_enabled": True,
            "source_code": "contract C {}",
            "abi": [],
            "proxy_type": None,
            "is_changed_bytecode": False,
            "verified_at": "2023-06-14T00:00:00.000000Z",
        },
    )
    assert report["score"] == 100
    assert report["is_contract"] is True


def test_contract_grade_unverified_is_critical():
    report = gf.grade_contract_report(
        CONTRACT,
        {"is_contract": True},
        {"is_verified": False, "abi": None, "source_code": None},
    )
    names = {d["name"]: d["severity"] for d in report["defects"]}
    assert names["source not verified"] == "critical"
    assert report["score"] == 70


def test_contract_grade_eoa_is_not_a_contract():
    report = gf.grade_contract_report(CONTRACT, {"is_contract": False}, None)
    assert report["is_contract"] is False
    assert report["score"] == 10


# --- repo scoring ------------------------------------------------------------


def _repo_doc(**overrides):
    doc = {
        "full_name": "QuincyGB/list-smith",
        "stargazers_count": 3,
        "forks_count": 1,
        "watchers_count": 3,
        "open_issues_count": 2,
        "created_at": "2026-10-20T00:00:00Z",
        "pushed_at": "2026-12-24T00:00:00Z",
        "archived": False,
        "disabled": False,
        "fork": False,
        "license": {"spdx_id": "MIT"},
        "default_branch": "master",
        "size": 512,
        "description": "Listing grades for x402 services",
        "topics": [],
    }
    doc.update(overrides)
    return doc


def test_repo_grade_healthy():
    now = datetime(2026, 12, 25, tzinfo=timezone.utc)
    report = gf.grade_repo_report("QuincyGB/list-smith", _repo_doc(), now=now)
    assert report["found"] is True
    assert report["score"] == 100
    assert report["signals"]["last_push_days_ago"] == 1


def test_repo_grade_archived_unlicensed_stale():
    now = datetime(2026, 12, 25, tzinfo=timezone.utc)
    report = gf.grade_repo_report(
        "some/dead",
        _repo_doc(
            archived=True,
            license=None,
            pushed_at="2024-01-01T00:00:00Z",
            stargazers_count=0,
            forks_count=0,
        ),
        now=now,
    )
    names = {d["name"] for d in report["defects"]}
    assert "repository archived" in names
    assert "no detectable license" in names
    assert "no push in over a year" in names
    assert report["score"] == 100 - 12 - 12 - 12 - 4


def test_repo_grade_not_found():
    report = gf.grade_repo_report("no/such", None)
    assert report["found"] is False
    assert report["score"] == 0


# --- discovery examples validate against their schemas -----------------------


def test_family_examples_validate():
    import jsonschema

    from app import discovery

    pairs = [
        (discovery.GRADE_WALLET_OUTPUT_SCHEMA, discovery.GRADE_WALLET_OUTPUT_EXAMPLE),
        (discovery.GRADE_REPO_OUTPUT_SCHEMA, discovery.GRADE_REPO_OUTPUT_EXAMPLE),
        (discovery.GRADE_CONTRACT_OUTPUT_SCHEMA, discovery.GRADE_CONTRACT_OUTPUT_EXAMPLE),
    ]
    for schema, example in pairs:
        jsonschema.validate(instance=example, schema=schema)


def test_family_routes_in_manifest_and_quote(client):
    manifest = client.get("/.well-known/x402").json()
    resources = {r["resource"] for r in manifest["resources"]}
    for path in ("/v1/grade-wallet", "/v1/grade-repo", "/v1/grade-contract"):
        assert any(path in r for r in resources)
    quote = client.get("/quote").json()
    for path in ("/v1/grade-wallet", "/v1/grade-repo", "/v1/grade-contract"):
        assert quote["endpoints"][path]["price"] == "$0.03"
