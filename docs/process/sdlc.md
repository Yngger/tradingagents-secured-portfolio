# Software development lifecycle

This repository was built as a solo, requirement-driven engineering project on
top of an unchanged open-source baseline.

## 1. Phases, artifacts and gates

| Phase | Inputs | Artifacts | Gate before next phase |
|---|---|---|---|
| 1. Requirements | Baseline review; risk/gap analysis | `docs/requirements/requirements.yaml` (14 ids: FR-01..04, GRD-01..03, SEC-01..04, QA-01..02, OBS-01) + JSON schema | Registry validates (`scripts/validate_requirements.py`) |
| 2. Architecture | Requirements; upstream code map | `docs/architecture/architecture.md`; ADRs 001–004 | Every requirement has a touchpoint and verification method |
| 3. Implementation | Architecture + tests | Guardrail package and graph wiring; sanitisation, redaction, audit, API, evaluation | Offline suite green; ruff clean |
| 4. Security | Threat model; SAST findings | `docs/security/threat-model.md`; fixed B310/B314/B608 patterns; controls SEC-01..04 | Bandit medium+ = 0; pip-audit clean; secret scan clean; coverage ≥ 85% |
| 5. Verification | All requirements | `test/offline/` (1,643 passed, 1 skipped); 4 CI jobs | Schema + Offline + Static + Security green |
| 6. Release | Evidence; demo; docs | `docs/evaluation/results/`, README, resume/interview material | Commands reproducible from a clean clone; no secrets |

## 2. Requirements engineering

- **Fit criteria are the contract.** Each requirement states a metric, threshold
  and verification method. Examples: FR-02 requires convergence only with
  non-empty stance signatures on both sides in consecutive rounds; GRD-02
  requires a *single* percentage at or below the cap, failing closed on missing,
  ambiguous, leveraged or over-cap sizes. Each clause has a test.
- **Fail-closed by default.** The guardrail gate, API auth, CORS, body limits
  and deprecation floors all reject when configuration or input is missing or
  ambiguous.
- **Honest limitations.** Residual risks (single-process limits, pattern-based
  injection detection, no external audit anchor, synthetic evaluation) are
  recorded rather than hidden.

## 3. Architecture decision records

| ADR | Decision |
|---|---|
| [001](../architecture/adr/001-guardrail-gate.md) | Deterministic, stdlib-only guardrail gate as final graph node |
| [002](../architecture/adr/002-secure-api-boundary.md) | Hardened HTTP API boundary and job model |
| [003](../architecture/adr/003-audit-and-redaction.md) | Tamper-evident audit trail with pre-write redaction |
| [004](../architecture/adr/004-paper-portfolio-evaluation.md) | Paper-portfolio evaluation without lookahead |
| [005](../architecture/adr/005-structured-debate.md) | Structured Osborn-style debate with structural convergence |
| [006](../architecture/adr/006-cost-levers-and-token-metering.md) | Cost levers and per-call token metering |

## 4. Security testing loop

1. **Model threats** — assets, actors, trust boundaries, STRIDE, OWASP API Top 10.
2. **Scan** — Bandit (`-ll`), `pip-audit` via `scripts/dependency_audit.py`,
   repository secret scan.
3. **Triage and fix** — Bandit medium classes addressed: B310 ×2 (HTTPS-only
   opener), B314 (`defusedxml`), B608 (literal SQL; one prompt false positive
   reworded). Dependency findings fixed with explicit floors (soupsieve,
   setuptools) and a CI upgrade step.
4. **Test the fixes** — non-HTTPS rejection, XXE/billion-laughs rejection,
   benign Atom parsing, guardrail negative cases, API negative cases.
5. **Gate** — CI blocks on Bandit medium+, pip-audit findings, secret scan hits
   and branch coverage below 85% on the new modules.
6. **Report** — `docs/security/security-test-report.md` records commands,
   results and residual risks.

## 5. Branching and review conventions

- Branch per change; CI must be green before merge.
- PR body states requirement ids, files touched, commands run and observed
  results.
- Secrets stay in `.env` (git-ignored); tests use synthetic values only.
- Never weaken a test to make CI pass; update fixtures only when the contract
  deliberately changed (for example, the upstream end-to-end fixture now states
  a position size required by GRD-02).

## 6. Release checklist

- [ ] `pytest test/offline -q` green (no network, no keys).
- [ ] `python scripts/validate_requirements.py` passes.
- [ ] `ruff check src/ scripts/` passes.
- [ ] `python -m bandit -r src/tradingagents -ll -q` reports 0 medium+.
- [ ] `python scripts/dependency_audit.py` reports no known vulnerabilities.
- [ ] `python scripts/secret_scan.py` reports no credentials.
- [ ] Guardrail/security/API/evaluation coverage gate ≥ 85%.
- [ ] Demo API and demo evaluation run from documented commands.
