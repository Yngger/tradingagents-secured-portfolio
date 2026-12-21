# Threat model — TradingAgents Guarded & Hardened Edition

Method: asset/trust-boundary inventory, STRIDE analysis and OWASP API Security
Top 10 (2023) mapping. Scope: the HTTP API, untrusted external data feeding
analyst tools, secret handling, the audit trail, report rendering and the
deterministic guardrail gate. Out of scope: the LLM provider's internal
security, the user's broker/execution venue (there is no execution path), and
infrastructure controls outside the process.

## 1. Assets

| Asset | Why it matters | Classification |
|---|---|---|
| LLM provider and vendor API keys | Billable credentials; leakage enables abuse and cost | Secret |
| API keys for the service | Gate access to analysis jobs and reports | Secret |
| Decision integrity (`final_rating`, position size, trade date) | A tampered decision is a false financial signal | High integrity |
| Analysis reports and decisions | Model output read by users | Confidential / integrity |
| Audit trail | Needed to investigate abuse; tampering hides actions | High integrity |
| Service availability and LLM budget | Runs consume tokens | Availability |
| Vendor content (news, social, filings) | Adversary-controlled text reaching the model | Untrusted input |

## 2. Actors

- **Anonymous internet caller** — can reach HTTP endpoints, has no valid key.
- **Authenticated API client** — has one valid key; may be curious or malicious.
- **External content author** — publishes news/social/filing text crafted to
  influence the model (prompt injection).
- **Compromised vendor / network attacker** — controls a feed, redirects
  requests, serves malicious XML or oversized bodies.
- **Local attacker** — has filesystem access without code execution or audit
  recomputation.
- **Well-meaning operator** — may misconfigure CORS, keys or logging.

## 3. Trust boundaries and data flows

1. **Internet content → analyst prompt.** Vendor responses enter tool results;
   the boundary is `agents/tools.py` → `security/sanitize.py`.
2. **Vendor HTTP/XML → dataflows.** URLs are built partly from client-influenced
   symbols/query strings; XML arrives from third parties. Boundary:
   `dataflows/net.py` and `vendors/{reddit,stocktwits}.py`.
3. **Client → API.** Requests cross into Pydantic models and dependencies
   (`api/app.py`, `api/schemas.py`).
4. **Model proposal → decision consumers.** The Portfolio Manager emits free
   text; boundary is the deterministic guardrail node (`guardrails/node.py`,
   `graph/setup.py`).
5. **Runtime → logs, errors, audit, reports.** Redaction and CSP sit here.
6. **Report → browser.** Model-authored HTML is served to a viewer.

## 4. STRIDE analysis

| Threat | Scenario | Control | Evidence / residual |
|---|---|---|---|
| **S**poofing | Caller guesses/replays API key or enumerates job ids | ≥16-char keys enforced; SHA-256 digest compared with `hmac.compare_digest` over all keys; UUID4 job ids; owner-scoped 404; no key in logs/audit | `test_api_security.py`; residual: static keys, rotation requires restart |
| **S**poofing | Feed content impersonates system/developer role | Role markers, chat-template tokens, "NEW INSTRUCTIONS:" neutralised; content delimited as untrusted | `test_security_sanitize.py` |
| **T**ampering | Edit/delete/reorder audit entries | SHA-256 hash chain + sequence; `/readyz` → 503 on failure | `test_security_audit.py`, `test_audit_tampering_makes_readiness_fail`; residual: no external anchor |
| **T**ampering | Prompt injection changes rating/size | Sanitiser neutralises instruction-shaped text; deterministic guardrail gate enforces canonical rating, position cap and trade date; `REVIEW` never tradeable | `test_guardrails.py`, `test_security_sanitize.py`; residual: novel injection phrasing, guardrail is primary control |
| **T**ampering | Security headers/CSP lost on error paths | ASGI middleware wraps all responses and catches router exceptions; uniform handlers | `test_unhandled_errors...`, header assertions |
| **R**epudiation | Caller denies submitting a job | Audit entries for auth failures, rate limits, job lifecycle, with key fingerprint + request id | `test_create_poll_report_metrics_and_audit_chain`; residual: local file, no SIEM forwarding |
| **I**nformation disclosure | Secrets in logs, errors, audit or responses | Pattern + sensitive-key redaction before write; generic external error codes; job error never stores raw exception; key fingerprints only | `test_security_redact.py`, `test_failed_job_hides_internal_details_and_secret`, `test_unhandled_errors...` |
| **I**nformation disclosure | Cross-tenant read of job/report | Owner fingerprint on job; lookup filters owner; 404 mismatch | `test_idempotency_replay_conflict_and_tenant_isolation` |
| **I**nformation disclosure | Report executes script in browser | Upstream renderer disables raw HTML/images; report endpoint sets `sandbox` CSP with inline styles only | upstream `test_report_html.py`; API report header test |
| **I**nformation disclosure | Oversized body/feed floods memory | API buffers ≤ `max_body_bytes` for declared and chunked bodies; feed reads capped in `dataflows`; sanitiser caps text length | `test_body_size_limit...`; existing Reddit cap test |
| **D**enial of service | Request flood / token burn | Auth required; per-key sliding-window limit (429 + Retry-After); pending-job cap; bounded store | `test_rate_limit...`, `test_pending_job_limit...`; residual: multiple keys multiply budget |
| **D**enial of service | Malicious XML (billion laughs/XXE) or `file:` URL | `defusedxml` rejects entities/DTD; `require_https_url` enforces HTTPS + host | `test_security_dataflows.py` |
| **E**levation of privilege | Path traversal via ticker into filesystem/results dirs | Pydantic validator calls `safe_ticker_component`; rejects `../`, slashes, dot-only; length capped | `test_validation_errors_are_strict`; upstream `test_safe_ticker_component.py` |
| **E**levation of privilege | Wildcard CORS lets any site call API | Wildcard origins rejected at startup; explicit allowlist only; credentials disabled | `test_settings_reject_weak...`, `test_cors_allows_only_configured_origins` |
| **E**levation of privilege | Production exposes OpenAPI docs | Docs disabled by default in production; HSTS enabled | `test_production_disables_docs_and_sets_hsts` |

## 5. OWASP API Security Top 10 (2023) mapping

| Risk | Exposure here | Mitigation | Evidence |
|---|---|---|---|
| API1 Broken Object Level Authorization | `/api/v1/analyses/{id}` and `/report` | Jobs scoped to key fingerprint; non-owner gets 404 | `test_idempotency_replay_conflict_and_tenant_isolation` |
| API2 Broken Authentication | Static API key | Length/character validation, hashed storage in memory, constant-time comparison, no default key, fail-start if unset | `test_settings_*`, `test_auth_*` |
| API3 Broken Object Property Level Authorization | Job response could expose hidden fields | Response views omit `report_html` and internal errors; extra request fields forbidden | `test_create_poll_report_metrics_and_audit_chain`, `test_validation_errors_are_strict` |
| API4 Unrestricted Resource Consumption | Job flooding, huge JSON | Rate limit, pending cap, body cap, bounded store, decision length cap | `test_body_size_limit...`, `test_rate_limit...`, `test_pending_job_limit...` |
| API5 Broken Function Level Authorization | Metrics/system endpoints | `/metrics` requires valid key; health endpoints expose no data | `test_auth_is_required...` |
| API6 Unrestricted Access to Sensitive Business Flows | Each job triggers LLM cost | Auth + rate + pending cap; `Idempotency-Key` prevents duplicate spend | Same tests; residual: no per-key token budget |
| API7 Server Side Request Forgery | Vendor openers | Constants + `require_https_url`; no user-supplied URL reaches an opener | `test_security_dataflows.py` |
| API8 Security Misconfiguration | Wildcard CORS, docs in prod, missing headers | Startup validation, production defaults, middleware headers, sandboxed report CSP | `test_production_...`, `test_cors_...`, header tests |
| API9 Improper Inventory Management | One versioned API surface | `/api/v1` prefix; OpenAPI in dev; no shadow endpoints | Route table in `api/app.py` |
| API10 Unsafe Consumption of Third-Party APIs | News, social, XML vendors | HTTPS-only, capped reads, defused XML, sanitiser before model, vendor error taxonomy | `test_security_dataflows.py`; upstream vendor tests |

## 6. Residual risks and future work

1. **No external trust anchor for the audit chain.** Anchor daily hashes to an
   append-only external store for production use.
2. **In-process rate limit/job store.** Horizontal scaling needs Redis or a DB
   with atomic counters; current design is explicitly single-process (ADR 002).
3. **Pattern-based prompt-injection detection.** Novel phrasings will pass the
   sanitiser; the deterministic guardrail gate is the primary integrity control.
4. **Static API keys have no expiry or roles.** Add key expiry/rotation and
   scopes for multi-user deployments.
5. **No per-key token budget.** Rate limits bound request count, not LLM spend;
   a per-key budget is a natural next step.
6. **Paper evaluation is not alpha evidence.** The synthetic demo validates the
   simulator only; see ADR 004 and `docs/evaluation/`.
