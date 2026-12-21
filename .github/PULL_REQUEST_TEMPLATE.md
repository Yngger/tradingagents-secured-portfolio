## What changed

<!-- One paragraph: problem, change, files touched. -->

## Requirement ids

<!-- GRD-01..03, SEC-01..04, QA-01..02, OBS-01; update docs/requirements/requirements.yaml when adding one -->

## Verification

- [ ] `pytest test/offline -q`
- [ ] `ruff check src/ scripts/`
- [ ] `python -m bandit -r src/tradingagents -ll -q`
- [ ] `python scripts/dependency_audit.py`
- [ ] `python scripts/secret_scan.py`
- [ ] `python scripts/validate_requirements.py`
- [ ] Negative tests added for new guardrail, security or fail-closed behaviour

## Residual risk / follow-up

<!-- Anything not covered, with a link to the threat model or docs/status.md -->
