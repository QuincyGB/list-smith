"""Burst-safe per-client rate limit + Retry-After (deploy-all2, item 12).

Adapted from the Probe-40 C8 prototype (probe-40-20261214/technical/
c08-rate-limit), which was parked for missing proxy/threshold proof.
Proof established 2026-12-18 before this integration:

- Proxy: production runs uvicorn with --proxy-headers
  --forwarded-allow-ips="*" (see Dockerfile), so scope["client"] is
  the real client address the edge forwarded, not the proxy's own
  address. The limiter keys on scope["client"] exactly as the
  prototype did.
- Thresholds: capacity 120, refill 2.0/s per client — generous on
  purpose. The fleet's own checker sweep (45 unpaid probes from one
  address) and catalogue inspectors fit far inside the burst capacity,
  while a forged-payment flood gets a clean 429 + Retry-After instead
  of facilitator errors that read as downtime. No SLA is promised
  anywhere from these numbers; they are an abuse brake, not a quota.

Changes from the prototype: the bucket map is swept (idle buckets are
evicted once the map grows past a cap, so a flood of distinct source
addresses cannot grow memory without bound), and the 429 body carries
the fleet's {error, code} shape alongside the prototype's fields.

The 402 challenge is never altered: the PAYMENT-REQUIRED header passes
through untouched; the limiter only ADDS two small ratelimit-* headers
to responses and short-circuits excess requests with 429 before the
payment middleware (and its facilitator calls) ever see them.
"""

import json
import time

_MAX_BUCKETS = 4096
_IDLE_EVICT_S = 600.0


class RateLimit:
    def __init__(self, app, capacity=120, refill_per_s=2.0, clock=time.time):
        self.app = app
        self.cap = capacity
        self.rate = refill_per_s
        self.clock = clock
        self.buckets = {}

    def _sweep(self, now):
        if len(self.buckets) <= _MAX_BUCKETS:
            return
        idle = [ip for ip, (_t, last) in self.buckets.items()
                if now - last > _IDLE_EVICT_S]
        for ip in idle:
            del self.buckets[ip]
        if len(self.buckets) > _MAX_BUCKETS:
            # Still over cap after idle eviction: drop the stalest half.
            by_age = sorted(self.buckets.items(), key=lambda kv: kv[1][1])
            for ip, _ in by_age[: len(self.buckets) // 2]:
                del self.buckets[ip]

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        ip = (scope.get("client") or ("unknown",))[0]
        now = self.clock()
        self._sweep(now)
        tokens, last = self.buckets.get(ip, (self.cap, now))
        tokens = min(self.cap, tokens + (now - last) * self.rate)
        if tokens < 1:
            # refill_per_s=0 is a legal (if draconian) configuration;
            # never divide by it.
            retry = (max(1, int((1 - tokens) / self.rate) + 1)
                     if self.rate > 0 else 60)
            self.buckets[ip] = (tokens, now)
            body = json.dumps({
                "error": "rate_limited",
                "code": "rate_limited",
                "retry_after_s": retry,
                "settled": False,
            }).encode()
            await send({
                "type": "http.response.start",
                "status": 429,
                "headers": [
                    (b"retry-after", str(retry).encode()),
                    (b"ratelimit-limit", str(self.cap).encode()),
                    (b"ratelimit-remaining", b"0"),
                    (b"content-type", b"application/json"),
                ],
            })
            return await send({"type": "http.response.body", "body": body})
        self.buckets[ip] = (tokens - 1, now)

        async def wrapped(m):
            if m["type"] == "http.response.start":
                m = {**m, "headers": list(m.get("headers", [])) + [
                    (b"ratelimit-limit", str(self.cap).encode()),
                    (b"ratelimit-remaining", str(int(tokens - 1)).encode()),
                ]}
            await send(m)

        await self.app(scope, receive, wrapped)
