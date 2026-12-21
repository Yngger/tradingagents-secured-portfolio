# Traceability matrix

Statements live in [`docs/requirements/requirements.yaml`](../requirements/requirements.yaml).

| Id | Implementation | Verification tests | Report / evidence |
|---|---|---|---|
| FR-01 | `debate/cards.py`; `agents/researchers/{bull,bear}_researcher.py`; `agents/managers/research_manager.py` | `test_structured_debate.py` (cards, parser, prompts, manager digest) | ADR 005; architecture §3 |
| FR-02 | `debate/cards.py` (`is_converged`), bear node round close, `graph/conditional_logic.py`, `graph/propagation.py`, `agents/state.py`, manager validation | `test_structured_debate.py`, `test_graph_end_to_end.py` termination assertions | ADR 005 |
| FR-03 | `default_config.py` (8/8/3 + env overrides) | `test_cost_and_usage.py` (defaults, overrides, invalid env) | ADR 006 |
| FR-04 | `telemetry/usage.py`, `graph/trading_graph.py`, `api/{runner,store,schemas}.py` | `test_cost_and_usage.py`, `test_graph_end_to_end.py`, `test_api_security.py` | ADR 006; security report §4 |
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
