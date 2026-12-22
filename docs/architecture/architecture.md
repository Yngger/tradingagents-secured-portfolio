# Architecture

This document describes the system in this repository. The unchanged upstream
baseline is recorded in [`BASELINE.md`](../../BASELINE.md); decisions are in
[`adr/`](adr/) (001–006).

## 1. System context

```mermaid
flowchart LR
    U[User / CLI] -->|interactive run| G
    C[API client] -->|HTTPS + X-API-Key| API[FastAPI service]
    API -->|background job| G[TradingAgents graph]
    G -->|tool calls| T[Analyst tools]
    T -->|HTTPS| V[External vendors: prices, news, social, filings]
    T -->|SEC-01 sanitize| S[security.sanitize]
    G --> DG[Guardrail Gate<br/>deterministic, no LLM]
    DG -->|tradeable| P[Reports / memory log / API result]
    DG -->|vetoed| RV[REVIEW]
    API -->|hash-chained events| A[(audit.jsonl)]
    API -->|metrics| M[/metrics/]
    E[Evaluation script] -->|bars + ratings| PP[Paper portfolio simulator]
    PP -->|JSON + Markdown| O[Evaluation report]
```

Two entry points share one guarded core: the upstream CLI / Python API, and the
optional HTTP API (`[api]` extra).

## 2. Layers and responsibilities

| Layer | Modules | Responsibility | Security boundary |
|---|---|---|---|
| Presentation | `src/cli/` (upstream), `src/tradingagents/api/` | CLI; HTTP validation, auth, rate limits, jobs, report serving | API is the only network-facing layer |
| Orchestration | `src/tradingagents/graph/` | LangGraph wiring; guardrail gate is the final node | Only path from decision to `END` |
| Agents | `src/tradingagents/agents/` | Analysts, researchers, trader, risk team, portfolio manager | Tool outputs sanitised (SEC-01) |
| Research debate | `src/tradingagents/debate/` | Osborn idea-card parsing, stance signatures, convergence | Deterministic parser; malformed cards dropped (FR-01/02) |
| Guardrails | `src/tradingagents/guardrails/` | GRD-01 rating, GRD-02 sizing, GRD-03 trade date | Stdlib-only, no LLM, fail-closed |
| Telemetry | `src/tradingagents/telemetry/` | Per-call token records, per-agent aggregates, run usage summary | FR-04; callback metadata attribution |
| Security | `src/tradingagents/security/` | Input sanitisation, secret redaction, hash-chained audit | Stdlib-only, deterministic |
| Data | `src/tradingagents/dataflows/` | Vendor routing, date clamping, HTTPS-only opener, XXE-safe XML | Vendors imported only here (`test_layering.py`) |
| Evaluation | `src/tradingagents/evaluation/` | Paper-portfolio simulation and metrics | Offline, deterministic |
| Provenance | `src/tradingagents/memory/` (upstream) | Decision log, reflections, settlement | Point-in-time context |

## 3. Analysis pipeline

```mermaid
flowchart TD
    START([START]) --> MA[Market Analyst]
    START --> NA[News Analyst]
    START --> SA[Social Analyst]
    START --> FA[Fundamentals Analyst]
    MA --> DB[Bull researcher]
    NA --> DB
    SA --> DB
    FA --> DB
    DB -->|narrative + Osborn idea cards| BR[Bear researcher]
    BR -->|close round: cards, signatures, convergence| CL{ConditionalLogic}
    CL -->|not converged, under cap| DB
    CL -->|converged or cap reached| RM[Research Manager]
    RM --> TR[Trader]
    TR --> AGG[Aggressive]
    AGG --> CONS[Conservative]
    CONS --> NEU[Neutral]
    NEU --> PM[Portfolio Manager<br/>proposes final_rating + text]
    PM --> DG[Guardrail Gate<br/>rating · position size · trade date]
    DG --> END([END])
```

My changes at this layer are:

- `default_config.py`: cost levers `max_tool_rounds=8`, `news_article_limit=8`,
  three `global_news_queries`; env overrides for news limits (FR-03).
- `agents/researchers/{bull,bear}_researcher.py` + `debate/cards.py`: Osborn
  idea-card prompt, deterministic card parsing, round closure and structural
  convergence (FR-01/02).
- `agents/managers/research_manager.py`: card digest in the prompt; validates
  and records `termination_reason` / `convergence_rounds` (FR-01/02).
- `graph/conditional_logic.py`, `graph/propagation.py`, `agents/state.py`:
  structured-debate state fields, convergence-first routing, zero-round start,
  `guardrail_result` state field.
- `graph/setup.py`: add `Guardrail Gate` node; route `Portfolio Manager` through
  it to `END`.
- `agents/managers/portfolio_manager.py`: prompt requires an explicit position
  size percentage not above 10%.
- `agents/tools.py`: sanitise news, global news and insider transaction text.
- `graph/trading_graph.py` + `telemetry/usage.py`: usage meter attached to the
  graph run callback config; `final_state["usage"]` exposed (FR-04).

## 4. Trust boundaries and controls

| Boundary | Untrusted input | Control | Where |
|---|---|---|---|
| Internet → tools | News/global news/insider text | Unicode normalisation, invisible-char strip, HTML neutralisation, prompt-injection neutralisation, length cap, data delimiters | `security/sanitize.py`, wired in `agents/tools.py` |
| Internet → HTTP opener | Vendor URLs and XML | HTTPS-only URL check; `defusedxml` parser rejecting entities | `dataflows/net.py`, `vendors/reddit.py`, `vendors/stocktwits.py` |
| Client → API | HTTP requests | API key auth (hashed, constant-time), rate limit, pending-job cap, body-size cap, strict validation, tenant-scoped jobs | `api/{config,app,schemas,store}.py` |
| Debate output → state | Free-form or malformed model text | Deterministic card parser drops malformed cards; convergence requires non-empty signatures on both sides | `debate/cards.py`, researchers, manager |
| Model → decision | Free-text rating and sizing | Deterministic guardrail gate; fail closed to `REVIEW` | `guardrails/{gate,node}.py`, `graph/setup.py` |
| Logs/errors → disk | Exception messages, headers, audit data | Pattern + key redaction before write | `security/redact.py` |
| Audit file → verifier | Stored events | SHA-256 hash chain + sequence; `/readyz` surfaces failure | `security/audit.py` |
| Report → browser | Model-authored HTML | Upstream renderer disables raw HTML/images; API serves report under `sandbox` CSP | `api/app.py` |

Full analysis: [`docs/security/threat-model.md`](../security/threat-model.md).

## 5. API job lifecycle

```mermaid
sequenceDiagram
    participant C as Client
    participant API as FastAPI app
    participant S as JobStore (memory)
    participant E as ThreadPool
    participant R as Runner (graph or demo)
    participant A as AuditLog (hash chain)
    C->>API: POST /api/v1/analyses (X-API-Key, Idempotency-Key)
    API->>API: auth (constant-time) + rate limit + validate body
    API->>S: create job (owner = key fingerprint)
    API->>A: job_queued
    API->>E: submit execute_job
    API-->>C: 202 {id, status:queued} + Location
    E->>R: run(request)
    R-->>E: RunnerResult(rating, decision, guard_passed, report_html)
    E->>S: complete or fail
    E->>A: job_completed / job_failed
    C->>API: GET /api/v1/analyses/{id}
    API-->>C: 200 job view (owner-scoped)
    C->>API: GET /api/v1/analyses/{id}/report
    API-->>C: 200 sandboxed HTML
```

`/healthz` and `/readyz` are unauthenticated; `/metrics` requires a key.
Production disables `/docs` and `/openapi.json` and adds HSTS.

The real runner (`api/runner.py::GraphRunner`) calls the upstream graph, then
runs `evaluate_gate(final_state)` and returns `published_rating`/`passed`; the
offline deterministic runner exercises the API without keys or network.

## 6. Deployment view

- Local demo: `tradingagents-api --demo` (deterministic runner, no LLM calls;
  still requires `TRADINGAGENTS_API_KEYS`).
- Production: `TRADINGAGENTS_ENV=production`, keys via environment/secret
  manager, `TRADINGAGENTS_AUDIT_LOG_PATH`, provider keys in `.env`. Run one
  worker per pod; rate limits and jobs are in-process (ADR 002).
- Container: `Dockerfile` installs `.[api]`; `docker-compose.yml` has an
  `api` profile service bound to `127.0.0.1:8000`.

## 7. Verification and evaluation

- `test/conftest.py` blocks sockets/DNS/libcurl for non-integration tests.
- 1,605 offline tests: 1,399 upstream regression + 198 for the new modules
  (structured debate 19, cost/usage 15, guardrails 74, security/API/evaluation 98).
- CI: Schema, Offline Test, Static Analysis, Security Gate (Bandit,
  pip-audit with annotations, secret scan, branch coverage ≥ 85% on new modules;
  measured 90.80%).
- `scripts/run_evaluation.py --demo` produces reproducible synthetic metrics;
  real evaluation accepts exported CSV bars and JSON decisions.
