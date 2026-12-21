# ADR 003 — Tamper-evident audit trail with pre-write redaction

- Status: Accepted
- Date: 2026-12-21
- Requirements: SEC-02, OBS-01

## Context

Service events (auth failures, rate limits, job lifecycle, guardrail failures)
need an audit trail for investigation. Any log or audit path that might capture
headers, tokens or exception text risks leaking credentials. I want a local,
dependency-light trail whose integrity can be verified and whose writes cannot
silently include secrets.

## Decision

`src/tradingagents/security/audit.py` implements a JSONL append-only log.

- Each entry: `seq`, `timestamp` (UTC), `event`, `actor`, `data`, `prev_hash`,
  `hash`; `hash = SHA-256(canonical_json(entry without hash))`; `prev_hash` of
  entry `n` is entry `n-1`'s hash; sequence starts at 1 with a 64-zero genesis.
- `redact_mapping` runs before hashing/writing: token-shaped strings, sensitive
  keys (`authorization`, `x-api-key`, `api_key`, `password`, …) and
  secret-looking values become `[REDACTED]`.
- File created `0600`; appends use `O_APPEND`, advisory `flock` where available
  and `fsync`.
- `verify()` recomputes the chain and reports the first failure with a stable
  reason (`invalid_json`, `sequence_mismatch`, `previous_hash_mismatch`,
  `hash_mismatch`). `/readyz` calls it and returns `503` when invalid.

`src/tradingagents/security/redact.py` additionally covers OpenAI/Anthropic/
Google/AWS/GitHub/Slack/HuggingFace/Stripe/JWT/Bearer/URL-credential/private-key
shapes, env assignments and placeholders exemption, and recursive mapping
redaction with a depth cap.

## Alternatives considered

- **Plain logs** — no tamper evidence or verification hook.
- **Database/WORM/SIEM** — operationally heavier and not offline-testable.
- **Field encryption** — protects confidentiality at rest, not ordering/history.

## Consequences and limits

- A hash chain detects edits, deletions and reorderings unless an attacker with
  write access recomputes the whole chain. Anchoring the latest hash in an
  external append-only store is noted as future work.
- Advisory locking coordinates cooperating POSIX processes; Windows falls back
  to the process lock.
