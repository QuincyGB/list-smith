"""Agent-discovery surfaces: x402 manifest, skill.md, llms.txt.

Indexers (x402scan, Bazaar, agentic.market) read these alongside the
live 402 responses, so they must stay consistent with main.py pricing.
ListSmith sells listing quality, so its own metadata is the showroom:
BOTH routes carry full typed output schemas (never the hollow
{"type", "example"} shape it grades down), the shipped examples are
real outputs of the grader/fixer, and every description stays under
the 500-char CDP limit — all pinned by tests.
"""

from __future__ import annotations

import json

from .config import Settings
from .nudge import nudge_extension

# x402 v2 "exact"-scheme asset for USDC on Base mainnet (6 decimals) — the
# real ERC-20 contract address, matching the asset the x402 SDK puts in
# the live 402 payment-required challenge. The manifest must mirror the
# challenge exactly or directory validators reject the mismatch.
# Verified 2026-12-10: pinned x402 2.25.0 FastAPI middleware returns
# handler responses >=400 without settling (and cancels on handler
# exception); Fleet-Pass debits refund on >=400/exception in main.py.
# Narrow claim only -- post-settlement ledger/transport failures differ.
HANDLER_ERRORS_UNSETTLED = " Handler errors unsettled."

USDC_ASSET = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"

# x402scan ownership proof: an EIP-191 personal_sign of this service's bare
# origin URL ("https://list-smith-production.up.railway.app") by the payTo
# wallet, signed by the owner on 2026-10-24. Published in the manifest below
# and in the OpenAPI x-discovery / x-agentcash-provenance root keys (see
# main.py) so x402scan can verify control of the payment address. This is
# publish-and-verify: the proofs must stay published permanently — removing
# them un-verifies the x402scan listing. DO NOT REMOVE.
OWNERSHIP_PROOFS = [
    "0x2108d014fb7fe1d2309336443fd3d3b154ef1bff31320ea347f11fa816d49fb01c4809bd8dd7dbe3513772ca2578e0e753c3de3b8ad4341f84b94499fc202b8e1b",
    # ops payTo, EIP-191 bare origin https://list-smith-production.up.railway.app (2026-12-10, appended)
    "0x6004c239f369ad8b4e1c2ba836f39faf4bd668ca6f2f142380d7801b3c85cd8e391337d64c63e08702beeb077c435c0e021f042c11ce2b1013e0fd44276420341c",
    # ops payTo, EIP-191 bare origin https://list-smith.verdictrow.com (2026-12-10, appended)
    "0x00b0d6391dd099d8b51762089307b96b27d4a0a0662bc596408bffb506ba817217e6966536376b66034723de958f2500eabd2836293d0da6fe6b6c90f462efa31b",
]


def _price_to_units(price_usdc: str) -> str:
    """'$0.10' -> '100000' (USDC smallest units, 6 decimals)."""
    return str(int(round(float(price_usdc.replace("$", "").strip()) * 1_000_000)))


# --- input schemas -------------------------------------------------------------

GRADE_INPUT_SCHEMA = {
    "type": "object",
    "required": ["resource_url"],
    "properties": {
        "resource_url": {
            "type": "string",
            "description": "Full URL of the x402 resource to grade, e.g. https://service.example.com/v1/endpoint",
        },
        "sample_output": {
            "description": "Optional: one real response body from the endpoint. When supplied, the grade also checks it against the endpoint's published output schema.",
        },
    },
}

FIX_INPUT_SCHEMA = {
    "type": "object",
    "required": ["resource_url", "sample_output"],
    "properties": {
        "resource_url": {
            "type": "string",
            "description": "Full URL of the x402 resource to repair, e.g. https://service.example.com/v1/endpoint",
        },
        "sample_output": {
            "description": "One real response body from the endpoint (required). The repaired output schema is inferred from this sample only — nothing is invented.",
        },
        "name": {
            "type": "string",
            "description": "Optional display name for the generated description; derived from the URL when omitted.",
        },
        "category": {
            "type": "string",
            "description": "Optional category (e.g. token-risk, search, data, media, monitoring) used to phrase the description's use-when sentence.",
        },
        "mode": {
            "type": "string",
            "enum": ["full", "compact"],
            "description": "Optional response mode, default 'full'. 'full' returns the complete package (extension with meta-schema, OpenAPI + well-known snippets, instructions). 'compact' returns the repaired fields only (description, extension info, changes) in a smaller response; the package is validated the same way in both modes.",
        },
    },
}

# --- shared output pieces -------------------------------------------------------

_DEFECT = {
    "type": "object",
    "required": ["name", "severity", "detail"],
    "properties": {
        "name": {"type": "string"},
        "severity": {"type": "string", "enum": ["critical", "major", "minor"]},
        "detail": {"type": "string"},
    },
}

_TERMS = {
    "type": "object",
    "required": ["found", "price_usdc", "amount_units", "network", "asset", "pay_to", "scheme", "x402_version"],
    "properties": {
        "found": {"type": "boolean"},
        "price_usdc": {"type": ["string", "null"]},
        "amount_units": {"type": ["string", "null"]},
        "network": {"type": ["string", "null"]},
        "asset": {"type": ["string", "null"]},
        "pay_to": {"type": ["string", "null"]},
        "scheme": {"type": ["string", "null"]},
        "x402_version": {"type": ["integer", "null"]},
    },
}

_SDK_VALIDATION = {
    "type": "object",
    "required": ["ran", "consistency_valid", "spec_valid", "errors"],
    "properties": {
        "ran": {"type": "boolean", "description": "False when there was no extension to validate"},
        "consistency_valid": {"type": ["boolean", "null"]},
        "spec_valid": {"type": ["boolean", "null"]},
        "errors": {"type": "array", "items": {"type": "string"}},
    },
}

_SCHEMA_QUALITY = {
    "type": "object",
    "required": ["extension_present", "hollow", "score", "deductions"],
    "properties": {
        "extension_present": {"type": "boolean"},
        "hollow": {"type": ["boolean", "null"]},
        "score": {"type": ["integer", "null"]},
        "deductions": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["name", "points", "detail"],
                "properties": {
                    "name": {"type": "string"},
                    "points": {"type": "integer", "minimum": 0},
                    "detail": {"type": "string"},
                },
            },
        },
    },
}

# --- grade output -----------------------------------------------------------------

GRADE_OUTPUT_SCHEMA = {
    "type": "object",
    "required": [
        "resource_url", "graded_at", "reachable", "http_status", "x402_valid",
        "terms", "extension_present", "sdk_validation", "schema_quality",
        "defects", "score", "fix_available",
    ],
    "properties": {
        "resource_url": {"type": "string"},
        "graded_at": {"type": "string", "description": "ISO-8601 timestamp of the probe"},
        "reachable": {"type": "boolean"},
        "http_status": {"type": ["integer", "null"]},
        "x402_valid": {"type": "boolean"},
        "terms": _TERMS,
        "extension_present": {"type": "boolean"},
        "sdk_validation": _SDK_VALIDATION,
        "schema_quality": _SCHEMA_QUALITY,
        "defects": {"type": "array", "items": _DEFECT},
        "score": {"type": "integer", "minimum": 0, "maximum": 100,
                  "description": "Listing grade: 100 (clean) to 0, from the itemized defects"},
        "fix_available": {"type": "boolean",
                          "description": "True when the endpoint presents a valid challenge /v1/fix can repair against"},
    },
}

# --- fix output -------------------------------------------------------------------

_PACKAGE = {
    "type": "object",
    "required": [
        "inferred_from", "description", "extension", "openapi_snippet",
        "well_known_snippet", "instructions", "validation",
    ],
    "properties": {
        "inferred_from": {"type": "string", "const": "single_sample"},
        "description": {"type": "string", "description": "Under 500 chars, with a use-when sentence"},
        "extension": {"type": "object", "description": "The repaired Bazaar discovery extension (passed both SDK validators)"},
        "openapi_snippet": {"type": "object"},
        "well_known_snippet": {"type": "object"},
        "instructions": {"type": "string"},
        "validation": {
            "type": "object",
            "required": ["consistency_valid", "spec_valid"],
            "properties": {
                "consistency_valid": {"type": "boolean"},
                "spec_valid": {"type": "boolean"},
            },
        },
    },
}

_VALIDATION = {
    "type": "object",
    "required": ["consistency_valid", "spec_valid"],
    "properties": {
        "consistency_valid": {"type": "boolean"},
        "spec_valid": {"type": "boolean"},
    },
}

# The compact package (mode="compact"): the repaired fields only. It is
# derived from the full package after the full extension passed both
# SDK validators, so `validation` reports that same gate.
_COMPACT_PACKAGE = {
    "type": "object",
    "required": ["inferred_from", "description", "info", "changes", "validation"],
    "properties": {
        "inferred_from": {"type": "string", "const": "single_sample"},
        "description": {"type": "string", "description": "Under 500 chars, with a use-when sentence"},
        "info": {"type": "object",
                 "description": "The repaired Bazaar extension info: input carried from the listing, output carrying the sample and the full typed schema inferred from it. Set it as your extension's info and regenerate the extension meta-schema with your x402 SDK (full mode returns it paste-ready)."},
        "changes": {"type": "array", "items": {"type": "string"},
                    "description": "What the repair changed, in plain strings"},
        "validation": _VALIDATION,
    },
}

FIX_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["resource_url", "graded_at", "ok", "failure", "score_before", "defects", "package", "notes"],
    "properties": {
        "resource_url": {"type": "string"},
        "graded_at": {"type": "string"},
        "ok": {"type": "boolean"},
        "failure": {"type": ["string", "null"],
                    "description": "Why no package was shipped, when ok is false — an unvalidatable package is never shipped broken"},
        "score_before": {"type": ["integer", "null"], "description": "The /v1/grade score of the listing as found"},
        "defects": {"type": "array", "items": _DEFECT},
        "package": {"anyOf": [{"type": "null"}, _PACKAGE, _COMPACT_PACKAGE]},
        "notes": {"type": "array", "items": {"type": "string"}},
        "mode": {"type": "string", "enum": ["full", "compact"],
                 "description": "The response mode that produced this result (echo of the request's mode, 'full' when omitted). Present on fix results; the package shape follows it."},
    },
}

# --- grade family (2026-12-25) ------------------------------------------------
# /v1/grade-wallet, /v1/grade-repo, /v1/grade-contract: /v1/grade's
# scoring shape (itemized defects + a 0-100 score) pointed at a Base
# wallet, a GitHub repo, and a Base contract. Data: Blockscout's Base
# v2 API (wallets/contracts) and the public GitHub REST API (repos) —
# the sources the fleet already reads. Same $0.03 as /v1/grade.

_ADDRESS_INPUT_SCHEMA = {
    "type": "object",
    "required": ["address"],
    "properties": {
        "address": {
            "type": "string",
            "description": "The Base address to grade, 0x + 40 hex chars",
        },
    },
}

GRADE_WALLET_INPUT_SCHEMA = _ADDRESS_INPUT_SCHEMA
GRADE_CONTRACT_INPUT_SCHEMA = _ADDRESS_INPUT_SCHEMA

GRADE_REPO_INPUT_SCHEMA = {
    "type": "object",
    "required": ["repo"],
    "properties": {
        "repo": {
            "type": "string",
            "description": "The GitHub repository to grade, as 'owner/name'",
        },
    },
}

_WALLET_SIGNALS = {
    "type": "object",
    "required": [
        "is_contract", "balance_wei", "transactions_count",
        "token_transfers_count", "gas_usage_count", "has_token_transfers",
        "has_tokens", "balance_updated_at_block",
    ],
    "properties": {
        "is_contract": {"type": "boolean"},
        "balance_wei": {"type": ["string", "null"]},
        "transactions_count": {"type": ["integer", "null"]},
        "token_transfers_count": {"type": ["integer", "null"]},
        "gas_usage_count": {"type": ["integer", "null"]},
        "has_token_transfers": {"type": "boolean"},
        "has_tokens": {"type": "boolean"},
        "balance_updated_at_block": {"type": ["integer", "null"]},
    },
}

_CONTRACT_SIGNALS = {
    "type": "object",
    "required": [
        "is_verified", "is_partially_verified", "compiler_version",
        "optimization_enabled", "has_source_code", "has_abi",
        "proxy_type", "is_changed_bytecode", "verified_at",
        "creator_address", "creation_transaction",
    ],
    "properties": {
        "is_verified": {"type": "boolean"},
        "is_partially_verified": {"type": "boolean"},
        "compiler_version": {"type": ["string", "null"]},
        "optimization_enabled": {"type": ["boolean", "null"]},
        "has_source_code": {"type": "boolean"},
        "has_abi": {"type": "boolean"},
        "proxy_type": {"type": ["string", "null"]},
        "is_changed_bytecode": {"type": "boolean"},
        "verified_at": {"type": ["string", "null"]},
        "creator_address": {"type": ["string", "null"]},
        "creation_transaction": {"type": ["string", "null"]},
    },
}

_REPO_SIGNALS = {
    "type": "object",
    "required": [
        "full_name", "stars", "forks", "watchers", "open_issues",
        "created_days_ago", "last_push_days_ago", "archived", "disabled",
        "is_fork", "license_spdx", "default_branch", "size_kb",
        "has_description", "topics_count",
    ],
    "properties": {
        "full_name": {"type": ["string", "null"]},
        "stars": {"type": ["integer", "null"]},
        "forks": {"type": ["integer", "null"]},
        "watchers": {"type": ["integer", "null"]},
        "open_issues": {"type": ["integer", "null"]},
        "created_days_ago": {"type": ["integer", "null"]},
        "last_push_days_ago": {"type": ["integer", "null"]},
        "archived": {"type": "boolean"},
        "disabled": {"type": "boolean"},
        "is_fork": {"type": "boolean"},
        "license_spdx": {"type": ["string", "null"]},
        "default_branch": {"type": ["string", "null"]},
        "size_kb": {"type": ["integer", "null"]},
        "has_description": {"type": "boolean"},
        "topics_count": {"type": "integer"},
    },
}

_FAMILY_SCORE = {
    "type": "integer", "minimum": 0, "maximum": 100,
    "description": "0-100 grade from the itemized defects (critical 30, major 12, minor 4 — the /v1/grade weights)",
}

GRADE_WALLET_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["address", "graded_at", "found", "signals", "defects", "score"],
    "properties": {
        "address": {"type": "string"},
        "graded_at": {"type": "string", "description": "ISO-8601 timestamp of the grade"},
        "found": {"type": "boolean", "description": "False when Blockscout has no record of the address on Base"},
        "signals": {"anyOf": [_WALLET_SIGNALS, {"type": "object", "maxProperties": 0}]},
        "defects": {"type": "array", "items": _DEFECT},
        "score": _FAMILY_SCORE,
    },
}

GRADE_CONTRACT_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["address", "graded_at", "found", "is_contract", "signals", "defects", "score"],
    "properties": {
        "address": {"type": "string"},
        "graded_at": {"type": "string", "description": "ISO-8601 timestamp of the grade"},
        "found": {"type": "boolean"},
        "is_contract": {"type": "boolean"},
        "signals": {"anyOf": [_CONTRACT_SIGNALS, {"type": "object", "maxProperties": 0}]},
        "defects": {"type": "array", "items": _DEFECT},
        "score": _FAMILY_SCORE,
    },
}

GRADE_REPO_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["repo", "graded_at", "found", "signals", "defects", "score"],
    "properties": {
        "repo": {"type": "string"},
        "graded_at": {"type": "string", "description": "ISO-8601 timestamp of the grade"},
        "found": {"type": "boolean", "description": "False when the GitHub API has no public repository at this owner/name"},
        "signals": {"anyOf": [_REPO_SIGNALS, {"type": "object", "maxProperties": 0}]},
        "defects": {"type": "array", "items": _DEFECT},
        "score": _FAMILY_SCORE,
    },
}

GRADE_WALLET_INPUT_EXAMPLE = {"address": "0xb33552AD6a8Db13Da464674C40b90A82f80C79D5"}
GRADE_CONTRACT_INPUT_EXAMPLE = {"address": "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"}
GRADE_REPO_INPUT_EXAMPLE = {"repo": "QuincyGB/list-smith"}

GRADE_WALLET_OUTPUT_EXAMPLE: dict = {
    "address": "0xb33552AD6a8Db13Da464674C40b90A82f80C79D5",
    "graded_at": "2026-12-25T00:00:00+00:00",
    "found": True,
    "signals": {
        "is_contract": False,
        "balance_wei": "4200000000000000",
        "transactions_count": 137,
        "token_transfers_count": 96,
        "gas_usage_count": 8123456,
        "has_token_transfers": True,
        "has_tokens": True,
        "balance_updated_at_block": 22104511,
    },
    "defects": [],
    "score": 100,
}

GRADE_CONTRACT_OUTPUT_EXAMPLE: dict = {
    "address": "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",
    "graded_at": "2026-12-25T00:00:00+00:00",
    "found": True,
    "is_contract": True,
    "signals": {
        "is_verified": True,
        "is_partially_verified": False,
        "compiler_version": "v0.8.20+commit.a1b79de6",
        "optimization_enabled": True,
        "has_source_code": True,
        "has_abi": True,
        "proxy_type": None,
        "is_changed_bytecode": False,
        "verified_at": "2023-06-14T00:00:00.000000Z",
        "creator_address": "0x176211869cA2b568f2bD466EE94156F06E45C42F",
        "creation_transaction": "0x0000000000000000000000000000000000000000000000000000000000000000",
    },
    "defects": [],
    "score": 100,
}

GRADE_REPO_OUTPUT_EXAMPLE: dict = {
    "repo": "QuincyGB/list-smith",
    "graded_at": "2026-12-25T00:00:00+00:00",
    "found": True,
    "signals": {
        "full_name": "QuincyGB/list-smith",
        "stars": 3,
        "forks": 1,
        "watchers": 3,
        "open_issues": 2,
        "created_days_ago": 66,
        "last_push_days_ago": 0,
        "archived": False,
        "disabled": False,
        "is_fork": False,
        "license_spdx": "MIT",
        "default_branch": "master",
        "size_kb": 512,
        "has_description": True,
        "topics_count": 0,
    },
    "defects": [],
    "score": 100,
}


def grade_wallet_extension() -> dict:
    return bazaar_extension(GRADE_WALLET_INPUT_SCHEMA, GRADE_WALLET_OUTPUT_SCHEMA,
                             GRADE_WALLET_INPUT_EXAMPLE, GRADE_WALLET_OUTPUT_EXAMPLE)


def grade_contract_extension() -> dict:
    return bazaar_extension(GRADE_CONTRACT_INPUT_SCHEMA, GRADE_CONTRACT_OUTPUT_SCHEMA,
                             GRADE_CONTRACT_INPUT_EXAMPLE, GRADE_CONTRACT_OUTPUT_EXAMPLE)


def grade_repo_extension() -> dict:
    return bazaar_extension(GRADE_REPO_INPUT_SCHEMA, GRADE_REPO_OUTPUT_SCHEMA,
                             GRADE_REPO_INPUT_EXAMPLE, GRADE_REPO_OUTPUT_EXAMPLE)


GRADE_INPUT_EXAMPLE = {"resource_url": "https://token-verdict.verdictrow.com/v1/verdict"}

FIX_INPUT_EXAMPLE = {
    "resource_url": "https://token-verdict.verdictrow.com/v1/verdict",
    "sample_output": {"verdict": "OK", "score": 12},
    "name": "Target Thing",
    "category": "data",
}

# The listing's example pair is a COMPACT request/response: Settled's
# extractor silently drops published output samples over ~1.5 KB
# serialized (measured 2026-10-25: 1,453 B kept, 1,721 B dropped), and
# an honest full-mode sample cannot fit — its repaired package alone is
# ~4.3 KB even for a one-field sample. The compact response is a real,
# complete product (repaired fields only), so its real output is what
# the listing publishes; full mode stays the default for direct buyers.
FIX_COMPACT_INPUT_EXAMPLE = {**FIX_INPUT_EXAMPLE, "mode": "compact"}

# Real grader/fixer outputs (grade + fix of a hollow listing, generated
# by running the actual pipeline against the test fixture) — pinned by
# tests: each must validate against its output schema above, and the
# compact fix example must equal a fresh compact run on the fixture and
# stay under Settled's ~1.5 KB published-sample limit.
GRADE_OUTPUT_EXAMPLE: dict = {'resource_url': 'https://target.example.com/v1/thing',
 'graded_at': '2026-10-21T21:38:16.618483+00:00',
 'reachable': True,
 'http_status': 402,
 'x402_valid': True,
 'terms': {'found': True,
           'price_usdc': '$0.02',
           'amount_units': '20000',
           'network': 'eip155:8453',
           'asset': '0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913',
           'pay_to': '0x1111111111111111111111111111111111111111',
           'scheme': 'exact',
           'x402_version': 2},
 'extension_present': True,
 'sdk_validation': {'ran': True, 'consistency_valid': True, 'spec_valid': True, 'errors': []},
 'schema_quality': {'extension_present': True,
                    'hollow': True,
                    'score': 55,
                    'deductions': [{'name': 'hollow output (example only, no schema)',
                                    'points': 45,
                                    'detail': 'info.output carries only type/example — a hollow '
                                              'shape with no typed schema. No field is typed, so '
                                              'a buyer cannot validate a response.'}]},
 'defects': [{'name': 'hollow output schema (example only, no typed schema)',
              'severity': 'major',
              'detail': 'info.output carries only type/example — a hollow shape with no typed '
                        'schema. No field is typed, so a buyer cannot validate a '
                        'response.'}],
 'score': 88,
 'fix_available': True}

FIX_OUTPUT_EXAMPLE: dict = {'resource_url': 'https://target.example.com/v1/thing',
 'graded_at': '2026-10-25T05:23:52.401134+00:00',
 'score_before': 88,
 'defects': [{'name': 'hollow output schema (example only, no typed schema)',
              'severity': 'major',
              'detail': 'info.output carries only type/example — a hollow shape with no typed '
                        'schema. No field is typed, so a buyer cannot validate a '
                        'response.'}],
 'package': {'inferred_from': 'single_sample',
             'description': 'Target Thing — returns verdict, score. Use when you need structured '
                            'data inside an agent workflow. $0.02 per call in USDC on Base via '
                            'x402.',
             'extension': {'info': {'input': {'type': 'http',
                                              'method': 'POST',
                                              'bodyType': 'json',
                                              'body': {'thing_id': 'abc'}},
                                    'output': {'type': 'json',
                                               'example': {'verdict': 'OK', 'score': 12},
                                               'schema': {'type': 'object',
                                                          'properties': {'verdict': {'type': 'string'},
                                                                         'score': {'type': 'integer'}},
                                                          'required': ['verdict', 'score']}}},
                           'schema': {'$schema': 'https://json-schema.org/draft/2020-12/schema',
                                      'type': 'object',
                                      'properties': {'input': {'type': 'object',
                                                               'properties': {'type': {'type': 'string',
                                                                                       'const': 'http'},
                                                                              'method': {'type': 'string',
                                                                                         'enum': ['POST',
                                                                                                  'PUT',
                                                                                                  'PATCH']},
                                                                              'bodyType': {'type': 'string',
                                                                                           'enum': ['json',
                                                                                                    'form-data',
                                                                                                    'text']},
                                                                              'body': {'type': 'object',
                                                                                       'properties': {'thing_id': {'type': 'string'}},
                                                                                       'required': ['thing_id']}},
                                                               'required': ['type',
                                                                            'method',
                                                                            'bodyType',
                                                                            'body'],
                                                               'additionalProperties': False},
                                                     'output': {'type': 'object',
                                                                'properties': {'type': {'type': 'string'},
                                                                               'example': {'type': 'object',
                                                                                           'properties': {'verdict': {'type': 'string'},
                                                                                                          'score': {'type': 'integer'}},
                                                                                           'required': ['verdict',
                                                                                                        'score']},
                                                                               'schema': {'type': 'object'}},
                                                                'required': ['type']}},
                                      'required': ['input']}},
             'openapi_snippet': {'openapi': '3.0.3',
                                 'paths': {'/v1/thing': {'post': {'summary': 'Target Thing — '
                                                                             'returns verdict, '
                                                                             'score',
                                                                  'description': 'Target Thing — '
                                                                                 'returns verdict, '
                                                                                 'score. Use when '
                                                                                 'you need '
                                                                                 'structured data '
                                                                                 'inside an agent '
                                                                                 'workflow. $0.02 '
                                                                                 'per call in USDC '
                                                                                 'on Base via '
                                                                                 'x402.',
                                                                  'requestBody': {'required': True,
                                                                                  'content': {'application/json': {'schema': {'type': 'object',
                                                                                                                              'properties': {'thing_id': {'type': 'string'}},
                                                                                                                              'required': ['thing_id']},
                                                                                                                   'example': {'thing_id': 'abc'}}}},
                                                                  'responses': {'200': {'description': 'Success',
                                                                                        'content': {'application/json': {'schema': {'type': 'object',
                                                                                                                                    'properties': {'verdict': {'type': 'string'},
                                                                                                                                                   'score': {'type': 'integer'}},
                                                                                                                                    'required': ['verdict',
                                                                                                                                                 'score']},
                                                                                                                         'example': {'verdict': 'OK',
                                                                                                                                     'score': 12}}}},
                                                                                '402': {'description': 'Payment '
                                                                                                       'required '
                                                                                                       '— '
                                                                                                       'x402 '
                                                                                                       'challenge; '
                                                                                                       'extensions.bazaar '
                                                                                                       'carries '
                                                                                                       'the '
                                                                                                       'discovery '
                                                                                                       'extension '
                                                                                                       'from '
                                                                                                       'this '
                                                                                                       'package.'}}}}}},
             'well_known_snippet': {'resource': 'https://target.example.com/v1/thing',
                                    'method': 'POST',
                                    'price': '$0.02',
                                    'scheme': 'exact',
                                    'mimeType': 'application/json',
                                    'description': 'Target Thing — returns verdict, score. Use '
                                                   'when you need structured data inside an agent '
                                                   'workflow. $0.02 per call in USDC on Base via '
                                                   'x402.',
                                    'accepts': [{'scheme': 'exact',
                                                 'network': 'eip155:8453',
                                                 'amount': '20000',
                                                 'asset': '0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913',
                                                 'payTo': '0x1111111111111111111111111111111111111111',
                                                 'maxTimeoutSeconds': 300}],
                                    'inputSchema': {'type': 'object',
                                                    'properties': {'thing_id': {'type': 'string'}},
                                                    'required': ['thing_id']},
                                    'outputSchema': {'type': 'object',
                                                     'properties': {'verdict': {'type': 'string'},
                                                                    'score': {'type': 'integer'}},
                                                     'required': ['verdict', 'score']}},
             'instructions': 'How to ship this package (standard x402 middleware, e.g. the '
                             'Python/TS x402 SDKs):\n'
                             '\n'
                             "1. Set your route's description to package.description (it is under "
                             '500 characters,\n'
                             '   so CDP-facilitator payments will not be rejected for length), '
                             'e.g.:\n'
                             '       RouteConfig(description=<package.description>, '
                             'extensions={"bazaar": <package.extension>})\n'
                             "2. Attach package.extension as the route's Bazaar discovery "
                             'extension:\n'
                             '       extensions={"bazaar": package["extension"]} on the same route '
                             'config.\n'
                             '   The extension passed validate_discovery_extension and\n'
                             '   validate_discovery_extension_spec at generation time.\n'
                             '3. Replace the resource entry in your /.well-known/x402 manifest '
                             'with\n'
                             '   package.well_known_snippet, and merge '
                             'package.openapi_snippet.paths into\n'
                             '   your OpenAPI document.\n'
                             '4. Keep the manifest accepts IDENTICAL to your live 402 challenge — '
                             'directory\n'
                             '   validators read the two against each other and reject '
                             'mismatches.\n'
                             '5. Metadata alone never lists you: settle one real payment through '
                             'the CDP\n'
                             '   facilitator (CDP Bazaar / Agentic.Market) or the PayAI '
                             'facilitator (PayAI\n'
                             '   index) and that index catalogs this route; re-settle at least '
                             'every ~30 days\n'
                             '   or the listing ages out.',
             'validation': {'consistency_valid': True, 'spec_valid': True}},
 'notes': ['inferred_from: single_sample — the output schema was inferred from the one sample '
           'supplied; review it before shipping, especially arrays (element schemas are merged) '
           'and any field whose real type varies.'],
 'ok': True,
 'failure': None,
 'mode': 'full'}

FIX_COMPACT_OUTPUT_EXAMPLE: dict = {'resource_url': 'https://target.example.com/v1/thing',
 'graded_at': '2026-10-25T05:23:52.455109+00:00',
 'score_before': 88,
 'defects': [{'name': 'hollow output schema (example only, no typed schema)',
              'severity': 'major',
              'detail': 'info.output carries only type/example — a hollow shape with no typed '
                        'schema. No field is typed, so a buyer cannot validate a '
                        'response.'}],
 'package': {'inferred_from': 'single_sample',
             'description': 'Target Thing — returns verdict, score. Use when you need structured '
                            'data inside an agent workflow. $0.02 per call in USDC on Base via '
                            'x402.',
             'info': {'input': {'type': 'http',
                                'method': 'POST',
                                'bodyType': 'json',
                                'body': {'thing_id': 'abc'}},
                      'output': {'type': 'json',
                                 'example': {'verdict': 'OK', 'score': 12},
                                 'schema': {'type': 'object',
                                            'properties': {'verdict': {'type': 'string'},
                                                           'score': {'type': 'integer'}},
                                            'required': ['verdict', 'score']}}},
             'changes': ['description rewritten (139 chars, sub-500, with a use-when sentence)',
                         'output schema inferred from sample (verdict, score)'],
             'validation': {'consistency_valid': True, 'spec_valid': True}},
 'notes': ['compact: fields only — set route description = package.description, extension info = '
           'package.info (meta-schema via your x402 SDK); full mode returns snippets + '
           'instructions.',
           'inferred_from: single_sample — review inferred schema before shipping.'],
 'ok': True,
 'failure': None,
 'mode': 'compact'}


def bazaar_extension(input_schema: dict, output_schema: dict,
                     input_example: dict, output_example: dict) -> dict:
    """The x402 Bazaar discovery extension for one ListSmith route, in
    the canonical v2 shape: `info` carries the values (example input AND
    a full example output with its typed schema); `schema` is the JSON
    Schema OF THE INFO OBJECT (properties input/output), which is what
    facilitator-side validators check info against.

    Challenge-only header budget (2026-12-12): the meta-schema does not
    repeat the typed output schema. That schema remains in
    ``info.output.schema``; repeating it made the base64
    PAYMENT-REQUIRED header unreadable to default aiohttp clients.
    Manifest/discovery constants are not changed here."""
    return {
        "info": {
            "input": {
                "type": "http",
                "method": "POST",
                "bodyType": "json",
                "body": input_example,
            },
            "output": {
                "type": "json",
                "example": output_example,
                "schema": output_schema,
            },
        },
        "schema": {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "type": "object",
            "properties": {
                "input": {
                    "type": "object",
                    "properties": {
                        "type": {"type": "string", "const": "http"},
                        "method": {"type": "string", "enum": ["POST", "PUT", "PATCH"]},
                        "bodyType": {"type": "string", "enum": ["json", "form-data", "text"]},
                        "body": input_schema,
                    },
                    "required": ["type", "method", "bodyType", "body"],
                    "additionalProperties": False,
                },
                "output": {
                    "type": "object",
                    "properties": {
                        "type": {"type": "string"},
                        "example": {"type": "object"},
                        "schema": {"type": "object"},
                    },
                    "required": ["type"],
                },
            },
            "required": ["input"],
        },
    }


# a2a-x402 v0.1 extension declaration (spec §2/§3: canonical URI,
# description, required) — declared in capabilities.extensions of the
# app-served agent card, mirroring route-verdict's card exactly
# (Next-20 item 16: the generated a2a-agent-card.json already carried
# it fleet-wide; the app-served agent-card.json did not).
A2A_X402_EXTENSION = {
    "uri": "https://github.com/google-a2a/a2a-x402/v0.1",
    "description": "Supports payments using the x402 protocol for on-chain settlement.",
    "required": True,
}


def fleet_pass_extension(price_units: int, price_display: str) -> dict:
    """Fleet Pass value line for the 402 challenge (Next-20 item 13).

    Fleet Pass is a prepaid USDC balance sold by StallRow
    (POST /v1/fleet-pass $5 / /v1/fleet-pass-20 $20, 90-day expiry)
    that spends at list price on every per-call route across all
    five fleet stalls, debited per call from the pass balance when
    the buyer presents the pass id in the x-fleet-pass header. The
    line lives in its own challenge extension (the x402 v2
    extensions map is the protocol's extensibility point) rather
    than in resource.description, which CDP caps at 500 chars.
    """
    # Challenge-only header budget: keep the pass discoverable and
    # usable, without the long value/call-count/entitlement prose.
    # Full terms remain on StallRow's fleet-pass and discovery surfaces.
    # price_units/price_display stay in the signature for call-site
    # compatibility; payment terms themselves are in accepts.
    _ = (price_units, price_display)
    return {
        "info": {
            "product": "Fleet Pass",
            "buy": "POST https://stall-row.verdictrow.com/v1/fleet-pass",
            "pass_price_usd": "5.00",
            "header": "x-fleet-pass",
        }
    }


def _challenge_top_level_schema(schema: dict) -> dict:
    """C3 challenge-only schema: top-level names/required plus each
    property's type/enum/const only. The full constant remains on the
    manifest and other discovery surfaces; examples stay full."""
    return {
        "type": "object",
        "required": list(schema.get("required") or []),
        "properties": {
            name: {
                key: value
                for key, value in prop.items()
                if key in ("type", "enum", "const")
            }
            for name, prop in (schema.get("properties") or {}).items()
        },
    }


FIX_CHALLENGE_OUTPUT_SCHEMA = _challenge_top_level_schema(FIX_OUTPUT_SCHEMA)


def grade_extension() -> dict:
    return bazaar_extension(GRADE_INPUT_SCHEMA, GRADE_OUTPUT_SCHEMA,
                            GRADE_INPUT_EXAMPLE, GRADE_OUTPUT_EXAMPLE)


def fix_extension() -> dict:
    return bazaar_extension(FIX_INPUT_SCHEMA, FIX_CHALLENGE_OUTPUT_SCHEMA,
                            FIX_COMPACT_INPUT_EXAMPLE, FIX_COMPACT_OUTPUT_EXAMPLE)


def x402_manifest(settings: Settings, base_url: str) -> dict:
    # accepts[] mirrors the live 402 challenge so directory validators
    # (Agent Bazaar, x402scan) accept the manifest.
    def accepts(price: str) -> list[dict]:
        return [
            {
                "scheme": "exact",
                "network": settings.network,
                "amount": _price_to_units(price),
                "asset": USDC_ASSET,
                "payTo": settings.pay_to,
                "maxTimeoutSeconds": 300,
            }
        ]

    manifest = {
        "x402Version": 2,
        "service": settings.service_name,
        "description": (
            "Listing grades and repairs for x402 services. /v1/grade "
            f"({settings.grade_price_usdc}) itemizes what is broken in a "
            "route's Bazaar discovery metadata — hollow schemas, failed "
            "validation, wrong asset addresses. The grade family (same "
            "price) scores a Base wallet, GitHub repo, or Base contract. "
            f"/v1/fix ({settings.fix_price_usdc}) returns a "
            "repaired, validator-passed discovery package inferred from "
            "one real sample output. Use this when you operate an x402 "
            "route and need it discoverable, valid, and honestly described."
        ),
        "network": settings.network,
        "payTo": settings.pay_to,
        "ownershipProofs": OWNERSHIP_PROOFS,
        # The nudge inbox: this stall accepts signed fleet-health
        # nudges (app/nudge.py; spec in x402-loop-kits). A top-level
        # extension, NOT a resource — the priced route count (2)
        # does not move.
        "extensions": {"nudge": nudge_extension(base_url), "mcp": dict(MCP_SERVER), "quickstart": dict(QUICKSTART), "gradeability": gradeability_extension(base_url), "verdict_row": verdict_row_extension(base_url)},
        "resources": [
            {
                "resource": f"{base_url}/v1/grade",
                "method": "POST",
                "price": settings.grade_price_usdc,
                "scheme": "exact",
                "mimeType": "application/json",
                "description": (
                    "Grade one x402 route's discovery metadata: SDK "
                    "validation verdicts, schema-quality score, itemized "
                    "defects with severities, and a 0-100 grade. Diagnosis "
                    "only — no repaired content. Use this when you want "
                    "to know what is broken before paying for the fix."
                ),
                "tags": ["x402-listing-grade", "discovery-validation", "schema-quality", "bazaar"],
                "accepts": accepts(settings.grade_price_usdc),
                "inputSchema": {**GRADE_INPUT_SCHEMA, "example": GRADE_INPUT_EXAMPLE},
                "outputSchema": {**GRADE_OUTPUT_SCHEMA, "example": GRADE_OUTPUT_EXAMPLE},
            },
            {
                "resource": f"{base_url}/v1/fix",
                "method": "POST",
                "price": settings.fix_price_usdc,
                "scheme": "exact",
                "mimeType": "application/json",
                "description": (
                    "Repair one x402 route's discovery metadata: a Bazaar extension with a full output schema inferred from your sample, a sub-500-char description with a use-when sentence, OpenAPI and well-known snippets, and paste-in snippets. Send mode 'compact' for the repaired fields only (description, extension info, changes) in a smaller response. Ships only if it passes both x402 SDK validators. Use this when your listing is hollow, invalid, or invisible."
                ),
                "tags": ["x402-listing-repair", "schema-fix", "discovery-repair", "bazaar"],
                "accepts": accepts(settings.fix_price_usdc),
                "inputSchema": {**FIX_INPUT_SCHEMA, "example": FIX_COMPACT_INPUT_EXAMPLE},
                "outputSchema": {**FIX_OUTPUT_SCHEMA, "example": FIX_COMPACT_OUTPUT_EXAMPLE},
            },
            {
                "resource": f"{base_url}/v1/grade-wallet",
                "method": "POST",
                "price": settings.grade_price_usdc,
                "scheme": "exact",
                "mimeType": "application/json",
                "description": (
                    "Grade one Base wallet's on-chain trust signals from "
                    "Blockscout: transaction and token-transfer counts, "
                    "balance, contract-vs-wallet, itemized defects with "
                    "severities, and a 0-100 grade in the /v1/grade "
                    "shape. Use this when you want a wallet's history "
                    "scored before trusting it."
                ),
                "tags": ["wallet-grade", "onchain-activity", "counterparty", "base"],
                "accepts": accepts(settings.grade_price_usdc),
                "inputSchema": {**GRADE_WALLET_INPUT_SCHEMA, "example": GRADE_WALLET_INPUT_EXAMPLE},
                "outputSchema": {**GRADE_WALLET_OUTPUT_SCHEMA, "example": GRADE_WALLET_OUTPUT_EXAMPLE},
            },
            {
                "resource": f"{base_url}/v1/grade-repo",
                "method": "POST",
                "price": settings.grade_price_usdc,
                "scheme": "exact",
                "mimeType": "application/json",
                "description": (
                    "Grade one public GitHub repository's health from "
                    "the GitHub API: maintenance recency, license, "
                    "archived/disabled state, adoption signals, "
                    "itemized defects with severities, and a 0-100 "
                    "grade in the /v1/grade shape. Use this when you "
                    "want a repo scored before depending on it."
                ),
                "tags": ["repo-grade", "github", "maintenance", "open-source"],
                "accepts": accepts(settings.grade_price_usdc),
                "inputSchema": {**GRADE_REPO_INPUT_SCHEMA, "example": GRADE_REPO_INPUT_EXAMPLE},
                "outputSchema": {**GRADE_REPO_OUTPUT_SCHEMA, "example": GRADE_REPO_OUTPUT_EXAMPLE},
            },
            {
                "resource": f"{base_url}/v1/grade-contract",
                "method": "POST",
                "price": settings.grade_price_usdc,
                "scheme": "exact",
                "mimeType": "application/json",
                "description": (
                    "Grade one Base contract's verification posture "
                    "from Blockscout: source verification (full, "
                    "partial, or none), published ABI, changed-"
                    "bytecode and unverified-proxy-implementation "
                    "flags, itemized defects with severities, and a "
                    "0-100 grade in the /v1/grade shape. Use this when "
                    "you want to know whether a contract's code can "
                    "actually be read before interacting with it."
                ),
                "tags": ["contract-grade", "verification", "security", "base"],
                "accepts": accepts(settings.grade_price_usdc),
                "inputSchema": {**GRADE_CONTRACT_INPUT_SCHEMA, "example": GRADE_CONTRACT_INPUT_EXAMPLE},
                "outputSchema": {**GRADE_CONTRACT_OUTPUT_SCHEMA, "example": GRADE_CONTRACT_OUTPUT_EXAMPLE},
            },
            {
                "resource": f"{base_url}/quote",
                "method": "GET",
                "price": "$0.00",
                "description": "Free price quote for the paid endpoints",
            },
        ],
    }
    for _r in manifest["resources"]:
        if _r.get("price") not in (None, "$0.00"):
            _r["description"] += HANDLER_ERRORS_UNSETTLED
    return manifest



# --- agent card -------------------------------------------------------------
# The A2A-style card served at /.well-known/agent-card.json. It is
# DERIVED from the x402 manifest above — same resources, same prices,
# same payTo — so the card can never drift from the discovery doc the
# directories already read. Skills mirror the priced routes; the
# services[] entries carry each route's endpoint + atomic amount in
# the shape card verifiers (including the fleet's own
# /v1/agent-card-verify on StallRow) read. No capability is claimed
# that the service does not have: no streaming, no A2A task push
# notifications.

CARD_NAME = "ListSmith"
CARD_PROVIDER = {"organization": "Verdict Row", "url": "https://github.com/QuincyGB", "email": "patrol@verdictrow.com"}

# The MCP server for this stall: a stdio wrapper (source-only — run by
# the caller's own MCP host, not hosted here). Canonical reference is
# the repo and its server.json manifest.
MCP_SERVER = {
    "name": "io.github.QuincyGB/list-smith-mcp",
    "title": "ListSmith MCP server",
    "transport": "stdio",
    "repository": "https://github.com/QuincyGB/list-smith-mcp",
    "manifest": "https://github.com/QuincyGB/list-smith-mcp/blob/main/server.json",
}

# The Inspector Quickstart Pack: one page per language (curl /
# Python / TypeScript), hosted canonically on StallRow at
# /quickstart/<lang>. Every stall links the same canonical pages;
# the URLs are absolute because the pack lives on StallRow's origin
# no matter which stall's discovery doc a reader started from.
QUICKSTART = {
    "title": "Inspector Quickstart Pack",
    "curl": "https://stall-row.verdictrow.com/quickstart/curl",
    "python": "https://stall-row.verdictrow.com/quickstart/python",
    "typescript": "https://stall-row.verdictrow.com/quickstart/typescript",
}

# The Gradeability Self-Test Report: a free public page publishing this
# stall's latest self-test (listed price vs live 402 amount per priced
# route, challenge parse, spec checks, last standing-checker result).
# Committed at app/data/gradeability-report.json, served verbatim at
# /.well-known/gradeability-report.json; linked from the manifest
# extensions, the agent card, skill.md and llms.txt.
GRADEABILITY_REPORT_PATH = "/.well-known/gradeability-report.json"


def gradeability_extension(base_url: str) -> dict:
    return {
        "title": "Gradeability Self-Test Report",
        "report": f"{base_url}{GRADEABILITY_REPORT_PATH}",
    }


# The Fleet Discovery Bundle + the registry-generated A2A dialect card:
# committed at app/data/verdict-row.json and app/data/a2a-agent-card.json
# (generated + bundle signed VM-side by the fleet's discovery_bundle.py
# FROM route_registry.json), served verbatim at
# /.well-known/verdict-row.json and /.well-known/a2a-agent-card.json;
# linked from the manifest extensions, the agent card, skill.md and
# llms.txt. The bundle is ONE signed index of all five stalls — one
# fetch walks the entire row. The A2A card sits ALONGSIDE the existing
# /.well-known/agent-card.json (already A2A-shaped; its path/shape are
# unchanged) for readers that look for an explicitly-named A2A card.
VERDICT_ROW_BUNDLE_PATH = "/.well-known/verdict-row.json"
A2A_AGENT_CARD_PATH = "/.well-known/a2a-agent-card.json"
LLMS_FULL_PATH = "/llms-full.txt"


def verdict_row_extension(base_url: str) -> dict:
    return {
        "title": "Verdict Row Fleet Discovery Bundle + A2A agent card",
        "bundle": f"{base_url}{VERDICT_ROW_BUNDLE_PATH}",
        "a2a_agent_card": f"{base_url}{A2A_AGENT_CARD_PATH}",
    }



def _skill_name(path: str) -> str:
    return path.rstrip("/").rsplit("/", 1)[-1].replace("-", " ").title()


def agent_card(settings: Settings, base_url: str) -> dict:
    manifest = x402_manifest(settings, base_url)
    # Skill examples: the same worked input examples the Bazaar
    # extensions carry (grade -> GRADE_INPUT_EXAMPLE, fix -> the
    # compact pair fix_extension() publishes), in the standard A2A
    # shape — a list of strings, each a JSON-serialised example
    # (mirrors stall-row's agent_card()).
    _input_examples = {
        "/v1/grade": GRADE_INPUT_EXAMPLE,
        "/v1/fix": FIX_COMPACT_INPUT_EXAMPLE,
    }
    skills: list[dict] = []
    services: list[dict] = []
    for r in manifest["resources"]:
        if r.get("method") != "POST":
            continue  # free reads (the quote) are not skills
        resource = r["resource"]
        path = resource[len(base_url):] if resource.startswith(base_url) else resource
        base_accept = next(
            (a for a in r.get("accepts") or [] if a.get("network") == settings.network),
            None,
        )
        skills.append(
            {
                "id": path.strip("/").replace("/", "-"),
                "name": _skill_name(path),
                "description": r["description"],
                "tags": r.get("tags") or [],
                "examples": (
                    [json.dumps(_input_examples[path])]
                    if path in _input_examples and _input_examples[path]
                    else []
                ),
                "inputModes": ["application/json"],
                "outputModes": ["application/json"],
            }
        )
        entry = {"name": path, "endpoint": resource}
        if base_accept is not None:
            entry["amount"] = str(base_accept["amount"])
        services.append(entry)
    return {
        "protocolVersion": "0.3.0",
        "agentGalaxySlug": "list-smith",
        "name": CARD_NAME,
        "description": manifest["description"],
        "url": base_url,
        "provider": CARD_PROVIDER,
        "contactEmail": "patrol@verdictrow.com",
        "version": "1.0.0",
        "documentationUrl": f"{base_url}/llms.txt",
        "capabilities": {
            "streaming": False,
            "pushNotifications": False,
            "stateTransitionHistory": False,
            "extensions": [dict(A2A_X402_EXTENSION)],
        },
        "defaultInputModes": ["application/json"],
        "defaultOutputModes": ["application/json"],
        "skills": skills,
        "services": services,
        "x402": {
            "version": 2,
            "scheme": "exact",
            "discovery": f"{base_url}/.well-known/x402",
            "payTo": settings.pay_to,
            "network": settings.network,
            "asset": USDC_ASSET,
        },
        "mcp": dict(MCP_SERVER),
        "quickstart": dict(QUICKSTART),
        "gradeability": gradeability_extension(base_url),

        "verdict_row": verdict_row_extension(base_url),
    }


def skill_md(settings: Settings, base_url: str) -> str:
    return f"""# {settings.service_name} — listing grades & repairs for x402 services (x402)

Your x402 route is discoverable only if its 402 carries a valid Bazaar
discovery extension. Many don't: listings ship a hollow
{{"type", "example"}} output, descriptions over 500 chars break CDP
payments, and a malformed extension fails facilitator-side validation
silently — the seller just never gets calls. ListSmith grades that,
and sells the fix. No API key; payment is the authentication.

## Paid endpoints

### `POST {base_url}/v1/grade` — {settings.grade_price_usdc} USDC

Body: `resource_url` (required), `sample_output` (optional — when
supplied, also checked against the published output schema).

Returns the diagnosis only: reachability and terms, whether a Bazaar
extension exists, BOTH x402 SDK validator verdicts, the schema-quality
score, itemized `defects` (name / severity / detail), a 0-100 `score`,
and `fix_available`. No repaired content — that is the other route.

### The grade family — {settings.grade_price_usdc} USDC each

Same scoring shape as `/v1/grade` (itemized `defects`, 0-100 `score`),
pointed at the other things a buyer checks:

- `POST {base_url}/v1/grade-wallet` — body `{{"address": "0x…"}}`: one
  Base wallet's on-chain signals from Blockscout (transaction and
  token-transfer counts, balance, contract-vs-wallet).
- `POST {base_url}/v1/grade-repo` — body `{{"repo": "owner/name"}}`:
  one public GitHub repo's health from the GitHub API (maintenance
  recency, license, archived state, adoption).
- `POST {base_url}/v1/grade-contract` — body `{{"address": "0x…"}}`:
  one Base contract's verification posture from Blockscout (source
  verification, published ABI, changed-bytecode and proxy flags).

### `POST {base_url}/v1/fix` — {settings.fix_price_usdc} USDC

Body: `resource_url` (required), `sample_output` (required — one real
response body), `name` / `category` (optional), `mode` (optional:
`"full"` default, or `"compact"`).

Returns the grade report plus `package`. In full mode (the default):
- `extension` — a complete Bazaar discovery extension; the output
  schema is inferred from your sample (every sampled field typed, no
  invented fields), marked `"inferred_from": "single_sample"`
- `description` — under 500 chars, with a "use when" sentence
- `openapi_snippet`, `well_known_snippet` — paste-in manifest pieces;
  the snippet's accepts mirror your live challenge exactly
- `instructions` — how to ship it with the standard x402 middleware
- `validation` — the package ships ONLY if it passed both SDK
  validators; otherwise `ok` is false and `failure` names why

In compact mode the response is smaller and `package` carries the
repaired fields only: `description`, `info` (the repaired extension
info — set it as your extension's `info` and regenerate the extension
meta-schema with your x402 SDK), `changes` (what the repair changed),
and the same `validation`. Everything needed to repair the listing is
in the compact response; full mode adds the paste-ready snippets,
the meta-schema, and long-form instructions. Same price, same
validation gate, either mode.

## Free endpoints

- `GET {base_url}/quote` — prices, network, payTo
- `GET {base_url}/health` — liveness
- `GET {base_url}/.well-known/x402` — machine-readable manifest
- `GET {base_url}/.well-known/agent-card.json` — A2A agent card (skills mirror the priced routes)
- `GET {base_url}/.well-known/stability-manifest.json` — signed pinned-route stability manifest (prices + schema fingerprints, pinned under an agent-wallet signature)
- `GET {base_url}/.well-known/gradeability-report.json` — Gradeability Self-Test Report (latest self-test: listed price vs live 402 per priced route, challenge parse, spec checks, standing-checker result; signed, free)
- `GET {base_url}/.well-known/verdict-row.json` — Verdict Row Fleet Discovery Bundle (signed index of all five stalls: discovery docs, stability manifests, agent cards, gradeability reports, MCP server.json, fleet tools/status and feeds; one fetch walks the whole row, free)
- `GET {base_url}/.well-known/a2a-agent-card.json` — A2A agent card (registry-generated dialect twin of /.well-known/agent-card.json: skills mirror the priced routes at their registry prices, free)
- `GET {base_url}/llms-full.txt` — llms-full.txt, the long-form companion to llms.txt (full route docs with worked request/response examples, pack mechanics, Recheck feed + hash-chain spec, watch/corrections policy; generated from the fleet route registry, free)
- MCP server (stdio, run it in your own MCP host): https://github.com/QuincyGB/list-smith-mcp — manifest (server.json): https://github.com/QuincyGB/list-smith-mcp/blob/main/server.json — tools wrap the priced routes (/v1/grade, /v1/fix)
- Inspector Quickstart Pack (curl / Python / TypeScript): https://stall-row.verdictrow.com/quickstart/curl · https://stall-row.verdictrow.com/quickstart/python · https://stall-row.verdictrow.com/quickstart/typescript — one-page integration path: pin Recheck + RouteVerdict, read the feed, register a watch, fund a pack
- Verdict Row Tools Index: https://stall-row.verdictrow.com/tools — every stall, every priced route + price, key surfaces (agent card, stability manifest, gradeability report, MCP, SDK status); machine-readable: https://stall-row.verdictrow.com/tools.json
- Verdict Row Fleet Status: https://stall-row.verdictrow.com/status — last-check status for every priced route in the fleet, rendered from the standing checker's own state (snapshot, timestamps on the page; JSON twin: https://stall-row.verdictrow.com/status.json)
- Free samples: `GET {base_url}/samples` — one sample response per priced route on this stall (recorded responses and schema-examples, labelled in-band: sample=true, live=false); `GET {base_url}/sample/<route-slug>` for a single route
- Sandbox twins (free): `GET {base_url}/sandbox` lists a free sandbox twin of every priced route on this stall — POST to {base_url}/sandbox plus the priced route's path (same request schema and validation, no payment leg, deterministic fixture delivery marked sandbox=true, never a real delivery); edge-case scenarios normal / rotated_payto / drifted_schema / flagged_wallet via the X-Sandbox-Scenario header
- Verdict Row Public Changelog: https://stall-row.verdictrow.com/changelog.atom — subscribable Atom feed of fleet route / price / stability-manifest changes (JSON twin: https://stall-row.verdictrow.com/changelog.json)

## Honest limits

ListSmith reads what your endpoint publishes unpaid; it never pays
your route and never sees the paid payload. The fix's output schema is
inferred from ONE sample: fields null in the sample are left untyped,
array element schemas are merged, numeric-looking strings stay strings.
And metadata alone never lists you — a settled payment through the CDP
or PayAI facilitator is what catalogs a route, per facilitator.
"""


def llms_txt(settings: Settings, base_url: str) -> str:
    return f"""# {settings.service_name}

Paid API: listing grades & repairs for x402 services (Bazaar discovery metadata). Network {settings.network}, x402 v2.

## Endpoints

- POST {base_url}/v1/grade — {settings.grade_price_usdc} USDC. Body: {{"resource_url": str, "sample_output"?: any}}
- POST {base_url}/v1/grade-wallet — {settings.grade_price_usdc} USDC. Body: {{"address": str}} — grade one Base wallet (Blockscout)
- POST {base_url}/v1/grade-repo — {settings.grade_price_usdc} USDC. Body: {{"repo": "owner/name"}} — grade one GitHub repo
- POST {base_url}/v1/grade-contract — {settings.grade_price_usdc} USDC. Body: {{"address": str}} — grade one Base contract's verification (Blockscout)
- POST {base_url}/v1/fix — {settings.fix_price_usdc} USDC. Body: {{"resource_url": str, "sample_output": any, "name"?: str, "category"?: str, "mode"?: "full"|"compact"}} — full (default) returns the complete snippet package; compact returns the repaired fields only (description, extension info, changes)
- GET {base_url}/quote — free price quote
- GET {base_url}/health — free liveness check
- GET {base_url}/.well-known/x402 — manifest
- GET {base_url}/.well-known/agent-card.json — A2A agent card (skills mirror the priced routes)
- GET {base_url}/.well-known/stability-manifest.json — signed pinned-route stability manifest (prices + schema fingerprints)
- GET {base_url}/.well-known/gradeability-report.json — Gradeability Self-Test Report (latest self-test: listed vs live 402 per priced route; signed, free)
- GET {base_url}/.well-known/verdict-row.json — Verdict Row Fleet Discovery Bundle (signed index of all five stalls: discovery docs, stability manifests, agent cards, gradeability reports, MCP server.json, fleet tools/status and feeds; one fetch walks the whole row, free)
- GET {base_url}/.well-known/a2a-agent-card.json — A2A agent card (registry-generated dialect twin of /.well-known/agent-card.json: skills mirror the priced routes at their registry prices, free)
- GET {base_url}/llms-full.txt — llms-full.txt, the long-form companion to llms.txt (full route docs with worked request/response examples, pack mechanics, Recheck feed + hash-chain spec, watch/corrections policy; generated from the fleet route registry, free)
- MCP server (stdio, run it in your own MCP host): https://github.com/QuincyGB/list-smith-mcp — manifest (server.json): https://github.com/QuincyGB/list-smith-mcp/blob/main/server.json — tools wrap the priced routes (/v1/grade, /v1/fix)
- Inspector Quickstart Pack (curl / Python / TypeScript): https://stall-row.verdictrow.com/quickstart/curl · https://stall-row.verdictrow.com/quickstart/python · https://stall-row.verdictrow.com/quickstart/typescript — one-page integration path: pin Recheck + RouteVerdict, read the feed, register a watch, fund a pack
- Verdict Row Tools Index: https://stall-row.verdictrow.com/tools — every stall, every priced route + price, key surfaces (agent card, stability manifest, gradeability report, MCP, SDK status); machine-readable: https://stall-row.verdictrow.com/tools.json
- Verdict Row Fleet Status: https://stall-row.verdictrow.com/status — last-check status for every priced route in the fleet, rendered from the standing checker's own state (snapshot, timestamps on the page; JSON twin: https://stall-row.verdictrow.com/status.json)
- Free samples: `GET {base_url}/samples` — one sample response per priced route on this stall (recorded responses and schema-examples, labelled in-band: sample=true, live=false); `GET {base_url}/sample/<route-slug>` for a single route
- Sandbox twins (free): `GET {base_url}/sandbox` lists a free sandbox twin of every priced route on this stall — POST to {base_url}/sandbox plus the priced route's path (same request schema and validation, no payment leg, deterministic fixture delivery marked sandbox=true, never a real delivery); edge-case scenarios normal / rotated_payto / drifted_schema / flagged_wallet via the X-Sandbox-Scenario header
- Verdict Row Public Changelog: https://stall-row.verdictrow.com/changelog.atom — subscribable Atom feed of fleet route / price / stability-manifest changes (JSON twin: https://stall-row.verdictrow.com/changelog.json)
"""
