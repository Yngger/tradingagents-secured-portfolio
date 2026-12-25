# Security test report

Date: 2026-12-21. Scope: repository at this commit (guarded & hardened edition).
Local evidence environment: Linux (WSL2), Python 3.14.4, pytest 9.2.0, Bandit
1.9.4, pip-audit 2.10.1, ruff 0.17.8. CI runs the same gates on Python 3.11.

## 1. Summary

| Gate | Command | Result |
|---|---|---|
| Static application security testing | `python -m bandit -r src/tradingagents -ll -q` | **PASS** — 0 medium, 0 high; 8 low-severity informational; 2 inline `nosec B310` after HTTPS enforcement |
| Dependency audit | `python scripts/dependency_audit.py` (uses `pip-audit --skip-editable -f json`) | **PASS** — no known vulnerabilities |
| Secret scan | `python scripts/secret_scan.py` | **PASS** — 0 possible credentials |
| New-module test suite | `pytest test/offline/test_structured_debate.py test/offline/test_cost_and_usage.py test/offline/test_guardrails.py test/offline/test_security_*.py test/offline/test_api_security.py test/offline/test_evaluation_paper.py test/offline/test_vendors_twelvedata_eastmoney.py` | **PASS** — 241 tests |
| Coverage gate | `--cov=tradingagents.debate --cov=tradingagents.telemetry --cov=tradingagents.guardrails --cov=tradingagents.security --cov=tradingagents.api --cov=tradingagents.evaluation --cov=tradingagents.dataflows.vendors.twelvedata --cov=tradingagents.dataflows.vendors.eastmoney --cov-branch --cov-fail-under=85` | **PASS** — **88.51%** combined branch coverage |
| Offline regression | `pytest test/offline -q` | **PASS** — **1,643 passed, 1 skipped** (optional `langchain_aws`) |
| Lint | `ruff check src/ scripts/` | **PASS** |
| Schema validation | `python scripts/validate_requirements.py` | **PASS** — 14 requirements |
| Live end-to-end (SEC-03/OBS-01) | real DeepSeek + SEC EDGAR via secure API, `docs/evidence/live/run3_api/` | **PASS** — job succeeded (`Overweight`, `guard_passed=true`, 11 calls / 119,636 tokens); no-key `/metrics` 401; report sandbox CSP; audit chain valid (5 entries) |

## 2. SAST findings and triage

Bandit (`-ll`) triage on the codebase identified the following medium classes;
all were fixed or formally justified:

| # | Finding | Location | Triage | Fix | Regression test |
|---|---|---|---|---|---|
| 1 | B310 — `urlopen` permits non-HTTPS schemes | `dataflows/vendors/reddit.py` | True positive class | Added `require_https_url()` before opener; inline `nosec B310` with justification comment | `test_security_dataflows.py::test_non_https_urls_are_rejected` |
| 2 | B310 — same in StockTwits | `dataflows/vendors/stocktwits.py` | True positive class | Same `require_https_url()` guard | Same test set |
| 3 | B314 — `ElementTree.fromstring` on untrusted feed XML | `dataflows/vendors/reddit.py` | True positive (XXE / entity expansion) | Switched to `defusedxml.ElementTree`, catch `DefusedXmlException`; added `defusedxml` dependency | `test_reddit_feed_rejects_xml_entity_expansion`, `test_reddit_feed_still_parses_benign_atom` |
| 4 | B608 — f-string SQL construction | `graph/checkpointer.py` | True positive pattern even though table names were hard-coded | Replaced with fixed tuple of literal `DELETE ... WHERE thread_id = ?` statements | Upstream checkpoint tests |
| 5 | B608 — "select ... from" in a prompt literal | `agents/analysts/market_analyst.py` | False positive (static prompt text, not SQL) | Reworded "select" → "choose" without semantic change | Upstream prompt/analyst tests |

Remaining low-severity Bandit findings (not gated, reviewed): `B105`
hard-coded test strings, `B311` `random` for non-security jitter, `B405` XML
exception import retained, `B101` asserts in tests. No medium or high finding
remains.

## 3. Dependency and secret loop

- `scripts/secret_scan.py` reuses the project's high-confidence token patterns,
  supports `secret-scan: ignore-file` and `secret-scan: ignore-line` for
  synthetic fixtures, and prints only kind + location (never the value).
- `scripts/dependency_audit.py` parses `pip-audit -f json` and emits GitHub
  check-run annotations plus a summary, so findings are visible even when job
  logs require authentication.
- Fixed during development:
  - **soupsieve 2.10** (CVE-2026-126190, CVE-2026-126191, CVE-2026-126193) —
    added security floor `soupsieve>=4.0.0`, resolving to 4.1.6 on Python
    3.11.14.
  - **setuptools 79.0.1** (GHSA-xmj3-9gf7-h52w, PYSEC-2026-3447) in the CI
    runner environment — the security job upgrades `pip`/`setuptools` before
    installing and the dev extra carries `setuptools>=84.1.0` (resolves 84.2.1).

## 4. Security test coverage by requirement

| Requirement | What was tested | Representative tests |
|---|---|---|
| FR-01 cards | Fenced/bare/embedded JSON; aliases; malformed cards dropped; IDs; node prompts with Osborn rules; manager digest | `test_structured_debate.py` (19) |
| FR-02 convergence | Non-empty identical consecutive signatures; changed stance; empty sets; cap routing; zero rounds; manager termination repair | `test_structured_debate.py`, `test_graph_end_to_end.py` |
| FR-03 cost | Defaults 8/8/3; env overrides; invalid env raises | `test_cost_and_usage.py` (15) |
| FR-04 metering | Per-call records, per-agent attribution, error calls, aggregate==sum, reset, thread safety, graph/API exposure | `test_cost_and_usage.py`, `test_graph_end_to_end.py`, `test_api_security.py` |
| GRD-01 rating | Five canonical ratings pass; whitespace trimmed; exact case; REVIEW in any case vetoed; out-of-enum/empty/non-string fail closed; text fallback; conflicting labels; stdlib-only AST scan | `test_guardrails.py` |
| GRD-02 sizing | Within cap; at cap; custom cap; over cap; missing/unparseable; all-in; leverage; ambiguous; repeated identical values; zero/negative; ranges by upper bound; stop-loss/take-profit exclusion | `test_guardrails.py` |
| GRD-03 wiring/date | Valid/today/future/invalid/missing dates; aggregate conjunction; exception inside check fails closed; non-mapping state; node writes guarded rating and result; graph edge source check; report/rating consumers show REVIEW | `test_guardrails.py`, `test_graph_end_to_end.py` |
| SEC-01 sanitisation | Benign unchanged; 12 injection fixtures; invisible Unicode; NFKC full-width; dangerous HTML; control chars; truncation; idempotency; tool-boundary wiring | `test_security_sanitize.py` (27) |
| SEC-02 redaction | 7 token shapes; Bearer; URL credentials; private key; assignments/env lines; placeholders preserved; nested mapping; depth cap | `test_security_redact.py` (16) |
| SEC-02 audit | Hash chain; reopen continuation; edit/delete/reorder/malformed detection; `0600`; pre-write redaction | `test_security_audit.py` (10) |
| SEC-03 API | 401/404/409/413/422/429; constant-time digest auth; headers everywhere; strict validation including path traversal, future date, analysts, portfolio; chunked 413; pending cap; idempotency replay/conflict; cross-key 404; sandbox CSP; failed-job secret suppression; generic 500; production docs/HSTS; CORS; readiness on tampered audit | `test_api_security.py` (22) |
| SEC-04 hardening | Non-HTTPS schemes rejected; XXE/billion-laughs rejected; benign Atom still parsed | `test_security_dataflows.py` (10) |
| QA-02 evaluation | Next-open execution (no lookahead); REVIEW never traded; Hold/Sell; costs; cap; ignored decisions; hit rate; invalid inputs; deterministic synthetic market; serialisation | `test_evaluation_paper.py` (13) |
| OBS-01 observability | Request id accept/reject; authenticated metrics counters; guard-failure counter; readiness audit verification | `test_api_security.py` |

## 5. OWASP API Security Top 10 (2023)

| Risk | Status | Key controls |
|---|---|---|
| API1 Broken Object Level Authorization | Mitigated | Owner-scoped job/report lookup, 404 to other keys |
| API2 Broken Authentication | Mitigated | Required ≥16-char keys, SHA-256 + constant-time compare, no default key |
| API3 Broken Object Property Level Authorization | Mitigated | Extra fields forbidden; view omits report HTML and internals |
| API4 Unrestricted Resource Consumption | Mitigated (single process) | Rate limit, pending cap, body cap, bounded store |
| API5 Broken Function Level Authorization | Mitigated | `/metrics` authenticated; health endpoints expose no data |
| API6 Unrestricted Access to Sensitive Business Flows | Partially mitigated | Auth + rate + pending cap + idempotency; per-key token budget is future work |
| API7 SSRF | Mitigated | No user-controlled URL; vendor URLs HTTPS-enforced |
| API8 Security Misconfiguration | Mitigated | Wildcard CORS rejected; production docs/HSTS defaults; headers everywhere |
| API9 Improper Inventory Management | Mitigated | Single `/api/v1` surface; OpenAPI disabled in production |
| API10 Unsafe Consumption of Third-Party APIs | Mitigated | HTTPS-only, capped reads, defused XML, sanitiser, vendor error taxonomy |

## 6. Residual risks

See `docs/security/threat-model.md` §6: no external audit anchor, in-process
rate-limit/job state, pattern-based prompt-injection detection, static API keys
without expiry/scopes, no per-key token budget, and synthetic evaluation is not
evidence of alpha.

## 7. Reproduce

```sh
pip install -e ".[dev,api]"
python -m bandit -r src/tradingagents -ll -q
python scripts/dependency_audit.py
python scripts/secret_scan.py
pytest test/offline/test_structured_debate.py \
       test/offline/test_cost_and_usage.py \
       test/offline/test_guardrails.py \
       test/offline/test_security_sanitize.py \
       test/offline/test_security_redact.py \
       test/offline/test_security_audit.py \
       test/offline/test_security_dataflows.py \
       test/offline/test_api_security.py \
       test/offline/test_evaluation_paper.py \
       test/offline/test_vendors_twelvedata_eastmoney.py \
       test/offline/test_snapshot_fallback.py \
       test/offline/test_derived_fundamentals.py \
       --cov=tradingagents.debate --cov=tradingagents.telemetry \
       --cov=tradingagents.guardrails --cov=tradingagents.security \
       --cov=tradingagents.api --cov=tradingagents.evaluation \
       --cov=tradingagents.dataflows.vendors.twelvedata \
       --cov=tradingagents.dataflows.vendors.eastmoney \
       --cov=tradingagents.dataflows.vendors.derived_fundamentals \
       --cov=tradingagents.dataflows.snapshot_fallback \
       --cov-branch --cov-fail-under=85 -q
pytest test/offline -q
```
