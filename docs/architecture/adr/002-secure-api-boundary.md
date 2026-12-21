# ADR 002 — A hardened HTTP API boundary for analysis runs

- Status: Accepted
- Date: 2026-12-21
- Requirements: SEC-02, SEC-03, OBS-01

## Context

The upstream project is usable through the CLI and through Python calls to
`TradingAgentsGraph.propagate()`. There is no network surface, so there is no
authentication, rate limiting, request validation or tenant isolation. Running
the analyser as a service requires a boundary that fails closed.

## Decision

Add an optional FastAPI application (`src/tradingagents/api/`) behind the
`[api]` extra, built by a factory so tests inject deterministic runners and
temporary audit paths.

1. **Authentication** — `/api/v1/*` and `/metrics` require `X-API-Key`.
   Configured keys are validated at startup (≥ 16 chars, no whitespace, non-empty
   list, no wildcard CORS). Keys stay in memory as SHA-256 digests; every digest
   is compared with `hmac.compare_digest` without early exit. Only the 16-hex
   fingerprint identifies a key in logs and audit.
2. **Abuse resistance** — per-fingerprint 60-second sliding-window limiter
   (`429` + `Retry-After`), bounded pending jobs per key, bounded store that
   evicts only terminal jobs.
3. **Input bounds** — `max_body_bytes` checked from `Content-Length` and by
   buffering/counting chunked bodies before replaying them to the router;
   malformed `Content-Length` rejected with `400`.
4. **Validation** — Pydantic `extra="forbid"`; ticker validated with
   `safe_ticker_component` (rejects path traversal) then normalised;
   `trade_date` is ISO and not in the future; analysts limited to
   market/social/news/fundamentals; portfolio context pre-validated.
5. **Tenant isolation and idempotency** — jobs carry the creating key's
   fingerprint; another key gets `404` (no existence leak). `Idempotency-Key`
   replays an identical request; same key with a different body returns `409`.
6. **Security headers on every response** — `nosniff`, `X-Frame-Options: DENY`,
   `no-referrer`, permissions policy, `COOP`, `Cache-Control: no-store`,
   restrictive default CSP, HSTS in production. The ASGI middleware also catches
   exceptions that escape the router and emits a generic `500` JSON response so
   headers are still present.
7. **Report serving** — HTML reports are served with
   `default-src 'none'; style-src 'unsafe-inline'; img-src data:; ...; sandbox`.
8. **Uniform errors** — `{error: {code, message, request_id}}`; validation
   details trimmed; internal errors return a constant message and a
   secret-redacted log line. No raw exception text is stored in job records.
9. **Observability** — bounded request IDs (echoed only if
   `[A-Za-z0-9._-]{1,64}`), Prometheus-style counters, `/readyz` verifying the
   audit chain (503 when broken), docs disabled in production.

## Alternatives considered

- **JWT/OAuth2** — more moving parts than needed for a single-service personal
  project; `require_principal` is the seam for swapping authentication.
- **Redis for rate limits and jobs** — would enable multi-replica scaling but
  makes offline security tests depend on infrastructure. In-memory state is
  documented as single-process (see consequences).
- **Synchronous execution** — a job lifecycle (`queued → running →
  succeeded/failed`) keeps requests non-blocking and testable.

## Consequences

- Rate limits and job state are per process and lost on restart. Multi-replica
  deployment needs a shared store and limiter (recorded in threat model).
- The real `GraphRunner` is a thin wrapper around the guarded graph and is not
  exercised offline; tests inject runners to cover API behaviour deterministically.
