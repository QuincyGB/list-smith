"""RFC 9457 problem+json for handler errors (deploy-all2, item 10).

Adapted from the Probe-40 C6 prototype (probe-40-20261214/technical/
c06-rfc9457), parked until integration proof existed across the
backward-compat constraints. The proof shape chosen here (2026-12-18):

- The fleet's existing {error, code} fields are KEPT, byte-identical
  values — existing clients and tests that read them are unaffected.
- The RFC 9457 members (type, title, status, detail, instance) plus
  the prototype's retryable / settled fields are ADDED alongside.
- The response Content-Type becomes application/problem+json (a JSON
  media type; body parsers are unaffected).
- The 402 PAYMENT-REQUIRED challenge is never a problem body: payment
  challenges are produced by the x402 middleware, which short-circuits
  before these handlers, and nothing in this module touches them.
- settled is always False here: these handlers only run for requests
  that did not deliver (validation failures settle nothing; the
  unhandled-error backstop fires only after the middleware's refund
  path), which is the fleet's documented "handler errors unsettled"
  contract.

Scope of this pilot: the two app-wide exception handlers in main.py
(RequestValidationError -> 422, unhandled Exception -> 502). Per-route
error bodies returned inline by individual handlers keep their current
shape; converting them is a separate, wider pass.
"""

PROBLEM_TYPES = {
    # code -> (title, retryable)
    "validation_error": ("Invalid input", False),
    "internal_error": ("Handler error, payment not settled", True),
}


def problem_response_body(code: str, detail: str, instance: str, status: int) -> dict:
    title, retryable = PROBLEM_TYPES[code]
    return {
        # Fleet legacy fields — values unchanged from the pre-RFC9457 shape.
        "error": detail,
        "code": code,
        # RFC 9457 members.
        "type": f"https://verdictrow.com/errors/{code}",
        "title": title,
        "status": status,
        "detail": detail,
        "instance": instance,
        # Prototype extensions: can the caller retry, did money settle.
        "retryable": retryable,
        "settled": False,
    }
