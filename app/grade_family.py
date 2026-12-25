"""The Grade family — /v1/grade's scoring shape pointed at wallets,
GitHub repos, and contracts (2026-12-25).

/v1/grade ($0.03) is this stall's proven repeat buy; these three
siblings grade the other things a buyer checks before trusting a
counterparty, at the same $0.03 and in the same response shape:
itemized defects (name / severity / detail, the grader's weights)
and a 0-100 score.

Data sources are only ones the fleet already legitimately reads:
  * wallets and contracts — Blockscout's Base v2 API, the explorer
    StallRow's reads are built on (app/blockscout.py there). Every
    fetch degrades the way that client does: non-200, a Cloudflare
    challenge page, or non-JSON yields "unknown", never a guess.
  * repos — the public GitHub REST API, the same source StallRow's
    repo-vitals reads (no key; the fleet's optional token is not
    required at this call rate).

A grade reports only what the source actually returned. A subject
the source cannot find is scored 0 with the not-found defect; a
source outage raises UpstreamError so the paid call fails (502,
unsettled) rather than delivering an invented grade.
"""

from __future__ import annotations

import os
import re
from datetime import datetime, timezone

import httpx

from .grader import _WEIGHTS, _defect

BLOCKSCOUT_BASE_URL = os.environ.get(
    "LISTSMITH_BLOCKSCOUT_BASE_URL", "https://base.blockscout.com"
).rstrip("/")
GITHUB_API_BASE = os.environ.get(
    "LISTSMITH_GITHUB_API_BASE", "https://api.github.com"
).rstrip("/")

_UA = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    ),
    "Accept": "application/json",
}

_ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


class UpstreamError(Exception):
    """A data source could not be read at all — the grade cannot be
    produced honestly, so the handler fails the call (unsettled)."""


def _score(defects: list[dict]) -> int:
    return max(0, 100 - sum(_WEIGHTS[d["severity"]] for d in defects))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


async def _get_json(
    client: httpx.AsyncClient, url: str, timeout: float
) -> tuple[int | None, object]:
    """(status, parsed_json_or_None). status None = transport failure."""
    try:
        resp = await client.get(url, headers=_UA, timeout=timeout)
    except httpx.HTTPError:
        return None, None
    try:
        return resp.status_code, resp.json()
    except ValueError:
        return resp.status_code, None  # challenge page / non-JSON


def _require_address(value: str, field: str) -> str:
    value = value.strip()
    if not _ADDRESS_RE.match(value):
        raise ValueError(f"{field} must be a 0x EVM address (40 hex chars)")
    return value


# --- wallet -----------------------------------------------------------------


def grade_wallet_report(address: str, addr_doc: object, counters: object) -> dict:
    """Pure scoring of one wallet from its Blockscout reads. Either
    document may be None (that read failed); both None never reaches
    here — the runner raises instead."""
    defects: list[dict] = []
    if not isinstance(addr_doc, dict):
        return {
            "address": address,
            "graded_at": _now(),
            "found": False,
            "signals": {},
            "defects": [
                _defect(
                    "wallet not found on Base",
                    "critical",
                    "Blockscout has no record of this address on Base — "
                    "it has never held a balance or appeared in a "
                    "transaction the explorer indexed.",
                )
            ],
            "score": 0,
        }
    counters = counters if isinstance(counters, dict) else {}

    def _count(name: str) -> int | None:
        raw = counters.get(name)
        try:
            return int(raw) if raw is not None else None
        except (TypeError, ValueError):
            return None

    tx_count = _count("transactions_count")
    token_transfers = _count("token_transfers_count")
    gas_used = _count("gas_usage_count")
    balance_wei = addr_doc.get("coin_balance")
    is_contract = bool(addr_doc.get("is_contract"))

    signals = {
        "is_contract": is_contract,
        "balance_wei": balance_wei,
        "transactions_count": tx_count,
        "token_transfers_count": token_transfers,
        "gas_usage_count": gas_used,
        "has_token_transfers": bool(addr_doc.get("has_token_transfers")),
        "has_tokens": bool(addr_doc.get("has_tokens")),
        "balance_updated_at_block": addr_doc.get("block_number_balance_updated_at"),
    }

    if is_contract:
        defects.append(
            _defect(
                "address is a contract, not a wallet",
                "minor",
                "This address holds contract code on Base. The grade "
                "below scores its activity as an address; for a "
                "contract's own trust signals use /v1/grade-contract.",
            )
        )
    if tx_count is None:
        defects.append(
            _defect(
                "transaction counters unavailable",
                "minor",
                "Blockscout's counter read for this address did not "
                "return, so the activity counts could not be graded.",
            )
        )
    elif tx_count == 0:
        defects.append(
            _defect(
                "no transactions",
                "major",
                "The address has zero transactions on Base — there is "
                "no on-chain history to judge it by.",
            )
        )
    elif tx_count < 10:
        defects.append(
            _defect(
                "very thin transaction history",
                "minor",
                f"Only {tx_count} transaction(s) on Base — a history "
                "this thin says little about the wallet's behaviour.",
            )
        )
    if balance_wei is not None:
        try:
            if int(balance_wei) == 0:
                defects.append(
                    _defect(
                        "zero native balance",
                        "minor",
                        "The wallet currently holds 0 ETH on Base.",
                    )
                )
        except (TypeError, ValueError):
            pass
    if token_transfers == 0 and tx_count:
        defects.append(
            _defect(
                "no token transfers",
                "minor",
                "Transactions exist but no ERC-20 token transfers — "
                "the wallet has never moved tokens on Base.",
            )
        )
    return {
        "address": address,
        "graded_at": _now(),
        "found": True,
        "signals": signals,
        "defects": defects,
        "score": _score(defects),
    }


async def run_grade_wallet(
    address: str,
    client: httpx.AsyncClient | None = None,
    timeout: float = 10.0,
) -> dict:
    address = _require_address(address, "address")
    own = client is None
    client = client or httpx.AsyncClient()
    try:
        status, addr_doc = await _get_json(
            client, f"{BLOCKSCOUT_BASE_URL}/api/v2/addresses/{address}", timeout
        )
        if status is None:
            raise UpstreamError("Blockscout address read failed")
        if status == 404:
            return grade_wallet_report(address, None, None)
        if status != 200:
            raise UpstreamError(f"Blockscout address read returned HTTP {status}")
        _, counters = await _get_json(
            client,
            f"{BLOCKSCOUT_BASE_URL}/api/v2/addresses/{address}/counters",
            timeout,
        )
        return grade_wallet_report(address, addr_doc, counters)
    finally:
        if own:
            await client.aclose()


# --- contract ---------------------------------------------------------------


def grade_contract_report(
    address: str, addr_doc: object, contract_doc: object
) -> dict:
    """Pure scoring of one contract from its Blockscout reads."""
    defects: list[dict] = []
    if not isinstance(addr_doc, dict) or not addr_doc.get("is_contract"):
        return {
            "address": address,
            "graded_at": _now(),
            "found": bool(isinstance(addr_doc, dict)),
            "is_contract": False,
            "signals": {},
            "defects": [
                _defect(
                    "address is not a contract on Base",
                    "critical",
                    "Blockscout shows no contract code at this address "
                    "on Base — there is no contract here to grade.",
                )
            ],
            "score": 10 if isinstance(addr_doc, dict) else 0,
        }
    contract = contract_doc if isinstance(contract_doc, dict) else {}
    is_verified = bool(contract.get("is_verified"))
    is_partial = bool(contract.get("is_partially_verified"))
    signals = {
        "is_verified": is_verified,
        "is_partially_verified": is_partial,
        "compiler_version": contract.get("compiler_version"),
        "optimization_enabled": contract.get("optimization_enabled"),
        "has_source_code": bool(contract.get("source_code")),
        "has_abi": contract.get("abi") is not None,
        "proxy_type": contract.get("proxy_type"),
        "is_changed_bytecode": bool(contract.get("is_changed_bytecode")),
        "verified_at": contract.get("verified_at"),
        "creator_address": addr_doc.get("creator_address_hash"),
        "creation_transaction": addr_doc.get("creation_transaction_hash"),
    }
    if not contract:
        defects.append(
            _defect(
                "contract record unavailable",
                "major",
                "Blockscout's smart-contract record for this address "
                "did not return, so verification state could not be "
                "graded — only the contract's existence is confirmed.",
            )
        )
    else:
        if is_partial and not is_verified:
            defects.append(
                _defect(
                    "source only partially verified",
                    "major",
                    "Blockscout holds a partial verification for this "
                    "contract — the published source does not fully "
                    "prove the deployed bytecode.",
                )
            )
        elif not is_verified:
            defects.append(
                _defect(
                    "source not verified",
                    "critical",
                    "The contract's source code is not verified on "
                    "Blockscout — nobody can read what this contract "
                    "actually does from the explorer.",
                )
            )
        if is_verified and not signals["has_abi"]:
            defects.append(
                _defect(
                    "verified without a published ABI",
                    "major",
                    "The source is verified but no ABI is published, "
                    "so other contracts and tools cannot reliably "
                    "call it.",
                )
            )
        if signals["is_changed_bytecode"]:
            defects.append(
                _defect(
                    "deployed bytecode differs from verified source",
                    "major",
                    "Blockscout flags the deployed bytecode as changed "
                    "relative to the verified source — the verified "
                    "code is not exactly what is running.",
                )
            )
        impls = contract.get("implementations") or []
        if contract.get("proxy_type") and isinstance(impls, list):
            unverified = [
                i
                for i in impls
                if isinstance(i, dict) and not i.get("is_verified")
            ]
            if unverified:
                defects.append(
                    _defect(
                        "proxy implementation not verified",
                        "major",
                        "This is a proxy contract and at least one "
                        "implementation behind it is not verified — "
                        "the logic that actually runs is unreadable.",
                    )
                )
    return {
        "address": address,
        "graded_at": _now(),
        "found": True,
        "is_contract": True,
        "signals": signals,
        "defects": defects,
        "score": _score(defects),
    }


async def run_grade_contract(
    address: str,
    client: httpx.AsyncClient | None = None,
    timeout: float = 10.0,
) -> dict:
    address = _require_address(address, "address")
    own = client is None
    client = client or httpx.AsyncClient()
    try:
        status, addr_doc = await _get_json(
            client, f"{BLOCKSCOUT_BASE_URL}/api/v2/addresses/{address}", timeout
        )
        if status is None:
            raise UpstreamError("Blockscout address read failed")
        if status == 404:
            return grade_contract_report(address, None, None)
        if status != 200:
            raise UpstreamError(f"Blockscout address read returned HTTP {status}")
        if not isinstance(addr_doc, dict) or not addr_doc.get("is_contract"):
            return grade_contract_report(address, addr_doc, None)
        _, contract_doc = await _get_json(
            client,
            f"{BLOCKSCOUT_BASE_URL}/api/v2/smart-contracts/{address}",
            timeout,
        )
        return grade_contract_report(address, addr_doc, contract_doc)
    finally:
        if own:
            await client.aclose()


# --- repo -------------------------------------------------------------------


def _days_since(iso_ts: object, now: datetime) -> int | None:
    if not isinstance(iso_ts, str):
        return None
    try:
        parsed = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    return max(0, (now - parsed).days)


def grade_repo_report(repo: str, doc: object, now: datetime | None = None) -> dict:
    """Pure scoring of one GitHub repo from its REST API document."""
    now = now or datetime.now(timezone.utc)
    defects: list[dict] = []
    if not isinstance(doc, dict):
        return {
            "repo": repo,
            "graded_at": _now(),
            "found": False,
            "signals": {},
            "defects": [
                _defect(
                    "repository not found on GitHub",
                    "critical",
                    "The GitHub API has no repository at this "
                    "owner/name — it may be private, renamed, or "
                    "deleted; none of those can be graded from public "
                    "data.",
                )
            ],
            "score": 0,
        }
    license_doc = doc.get("license") if isinstance(doc.get("license"), dict) else {}
    pushed_days = _days_since(doc.get("pushed_at"), now)
    created_days = _days_since(doc.get("created_at"), now)
    signals = {
        "full_name": doc.get("full_name"),
        "stars": doc.get("stargazers_count"),
        "forks": doc.get("forks_count"),
        "watchers": doc.get("watchers_count"),
        "open_issues": doc.get("open_issues_count"),
        "created_days_ago": created_days,
        "last_push_days_ago": pushed_days,
        "archived": bool(doc.get("archived")),
        "disabled": bool(doc.get("disabled")),
        "is_fork": bool(doc.get("fork")),
        "license_spdx": license_doc.get("spdx_id"),
        "default_branch": doc.get("default_branch"),
        "size_kb": doc.get("size"),
        "has_description": bool((doc.get("description") or "").strip()),
        "topics_count": len(doc.get("topics") or []),
    }
    if signals["disabled"]:
        defects.append(
            _defect(
                "repository disabled",
                "critical",
                "GitHub has disabled this repository — it is not "
                "usable in its current state.",
            )
        )
    if signals["archived"]:
        defects.append(
            _defect(
                "repository archived",
                "major",
                "The owner archived this repository: it is read-only "
                "and receives no further development.",
            )
        )
    if not signals["license_spdx"] or signals["license_spdx"] == "NOASSERTION":
        defects.append(
            _defect(
                "no detectable license",
                "major",
                "GitHub detects no license for this repository — "
                "without one, reuse rights are unclear by default.",
            )
        )
    if pushed_days is not None:
        if pushed_days > 365:
            defects.append(
                _defect(
                    "no push in over a year",
                    "major",
                    f"Last push was {pushed_days} days ago — the "
                    "project reads as unmaintained.",
                )
            )
        elif pushed_days > 180:
            defects.append(
                _defect(
                    "no push in over six months",
                    "minor",
                    f"Last push was {pushed_days} days ago.",
                )
            )
    if not signals["has_description"]:
        defects.append(
            _defect(
                "no repository description",
                "minor",
                "The repository has no description — a reader cannot "
                "tell what it is from its listing.",
            )
        )
    if signals["is_fork"]:
        defects.append(
            _defect(
                "repository is a fork",
                "minor",
                "This repository is a fork; the grade scores the "
                "fork's own public signals, which mostly mirror the "
                "upstream project.",
            )
        )
    if (signals["stars"] or 0) == 0 and (signals["forks"] or 0) == 0:
        defects.append(
            _defect(
                "no visible adoption",
                "minor",
                "Zero stars and zero forks — no public adoption "
                "signal yet.",
            )
        )
    return {
        "repo": repo,
        "graded_at": _now(),
        "found": True,
        "signals": signals,
        "defects": defects,
        "score": _score(defects),
    }


async def run_grade_repo(
    repo: str,
    client: httpx.AsyncClient | None = None,
    timeout: float = 10.0,
) -> dict:
    repo = repo.strip()
    if not _REPO_RE.match(repo) or ".." in repo:
        raise ValueError("repo must look like 'owner/name'")
    own = client is None
    client = client or httpx.AsyncClient()
    try:
        status, doc = await _get_json(
            client, f"{GITHUB_API_BASE}/repos/{repo}", timeout
        )
        if status is None:
            raise UpstreamError("GitHub repo read failed")
        if status == 404:
            return grade_repo_report(repo, None)
        if status != 200:
            raise UpstreamError(f"GitHub repo read returned HTTP {status}")
        return grade_repo_report(repo, doc)
    finally:
        if own:
            await client.aclose()
