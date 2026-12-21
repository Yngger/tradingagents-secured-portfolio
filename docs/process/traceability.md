# Traceability matrix

Statements live in [`docs/requirements/requirements.yaml`](../requirements/requirements.yaml).

| Id | Implementation | Verification tests | Report / evidence |
|---|---|---|---|
| GRD-01 | `guardrails/gate.py` (`check_rating`, aggregate gate) | `test_guardrails.py` (rating cases, stdlib-only AST scan) | ADR 001; security report §4 |
| GRD-02 | `guardrails/gate.py` (`check_position_size`), `agents/managers/portfolio_manager.py` prompt | `test_guardrails.py` (sizing cases), `test_graph_end_to_end.py` | ADR 001 |
| GRD-03 | `guardrails/node.py`, `graph/setup.py`, `agents/state.py`, consumer check via `final_rating` | `test_guardrails.py` (node, wiring, report consumer), `test_graph_end_to_end.py` | ADR 001; architecture §3 |
| SEC-01 | `security/sanitize.py`; `_sanitize_external` in `agents/tools.py` | `test_security_sanitize.py` | threat model §4; report §4 |
| SEC-02 | `security/redact.py`, `security/audit.py`, `api/config.py` hashing/compare | `test_security_redact.py`, `test_security_audit.py`, `test_api_security.py` | ADR 003; report §4 |
| SEC-03 | `api/{app,config,schemas,store,metrics,runner}.py` | `test_api_security.py` | ADR 002; OWASP mapping |
| SEC-04 | `dataflows/net.py`, `vendors/reddit.py`, `vendors/stocktwits.py`, `graph/checkpointer.py` | `test_security_dataflows.py`; CI security gate | report §2–3 |
| QA-01 | `test/conftest.py` network block; CI gates | full offline suite; coverage step | test strategy §3 |
| QA-02 | `evaluation/paper.py`, `scripts/run_evaluation.py` | `test_evaluation_paper.py`; demo run | ADR 004; `docs/evaluation/results/` |
| OBS-01 | `api/metrics.py`, request-id and `/readyz` in `api/app.py` | `test_api_security.py` | report §4 |
