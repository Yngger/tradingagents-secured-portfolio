.PHONY: install test lint schema security audit secret-scan coverage evaluate demo-api ci

install:
	pip install -e ".[dev,api]"

test:
	pytest test/offline -q

lint:
	ruff check src/ scripts/

schema:
	python scripts/validate_requirements.py

audit:
	python -m bandit -r src/tradingagents -ll -q
	python scripts/dependency_audit.py

secret-scan:
	python scripts/secret_scan.py

coverage:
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

evaluate:
	python scripts/run_evaluation.py --demo --bars 252 --seed 42

security: audit secret-scan coverage

ci: schema test lint security
