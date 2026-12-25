import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Sandbox/CI shells may export a no_proxy list containing bracketed IPv6
# entries ("[::1]"). The x402 SDK's httpx-based facilitator client parses
# that list as URLs and dies with "Invalid port: ':1]'", which makes the
# paywall middleware return 500 instead of 402 in tests. Production
# (Railway) exports no such variable. Drop just the bracketed entries so
# the suite tests the code, not the shell's proxy config.
for _var in ("no_proxy", "NO_PROXY"):
    _val = os.environ.get(_var)
    if _val:
        _kept = [e for e in _val.split(",") if "[" not in e and "]" not in e]
        os.environ[_var] = ",".join(_kept)

# The probe's SSRF guard (app/probe.py, added 2026-10-25) resolves the
# target host before fetching; the suite plays targets over
# MockTransport with fake hostnames that do not resolve. Stub DNS to a
# public address so the suite tests the guard's logic, not the network
# (same pattern as stall-row's SSRF tests).
import socket  # noqa: E402

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _public_dns(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, *a, **k: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))
        ],
    )


@pytest.fixture(autouse=True)
def _fresh_rate_limit_bucket():
    """Reset the app rate limiter's per-client buckets before every
    test. The whole suite drives the app through TestClients that
    share one source address, so the production limiter
    (app/rate_limit.py, capacity 120 / refill 2/s) otherwise trips
    partway through a full run — and trips EARLIER every time a
    priced route is added (the grade family, 2026-12-25, pushed the
    sandbox-twin tests over). The limiter's own behaviour is covered
    by tests/test_rate_limit_problems.py, which builds its own
    RateLimit instances and is unaffected by this reset."""
    try:
        import app.main as _main
        from app.rate_limit import RateLimit

        node = _main.app.middleware_stack
        seen = set()
        while node is not None and id(node) not in seen:
            seen.add(id(node))
            if isinstance(node, RateLimit):
                node.buckets.clear()
                break
            node = getattr(node, "app", None)
    except Exception:
        pass  # stack not built yet (no request made) — nothing to reset
    yield
