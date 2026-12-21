# Security Policy

## Reporting a vulnerability

Please do not open a public issue for a security problem. Report it privately
to the repository owner (GitHub: @Yngger) with the affected commit,
reproduction steps, impact and any suggested fix.

## Scope

In scope:

- `src/tradingagents/api/` — authentication, rate limiting, job isolation,
  headers, report serving, error handling;
- `src/tradingagents/security/` — sanitisation, secret redaction, audit log;
- `src/tradingagents/guardrails/` — deterministic guard fail-closed behaviour;
- `src/tradingagents/dataflows/` — vendor URL/XML/network handling;
- `src/tradingagents/evaluation/` — input validation and calculation integrity.

Out of scope: LLM provider platforms, vendor data accuracy, and deployment
infrastructure not represented in this repository.

## Security design and evidence

- Threat model (STRIDE + OWASP API Top 10): `docs/security/threat-model.md`
- Test report and SAST triage: `docs/security/security-test-report.md`
- Invariants: `AGENTS.md`
- CI security gate: `.github/workflows/ci.yml` (`security-gate` job)

## Handling secrets

- Keys live only in `.env` (git-ignored) or the process environment.
- Never paste keys into issues, PRs, prompts, logs or transcripts.
- `scripts/secret_scan.py` scans the tree; redaction runs before audit entries
  and error responses are written.
- API keys must be at least 16 characters; the service refuses to start with no
  configured key and rejects wildcard CORS.
