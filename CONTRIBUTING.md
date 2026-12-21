# Contributing

1. Create a branch from `main` (`feat/...`, `fix/...`, `docs/...`).
2. Read the relevant fit criterion in `docs/requirements/requirements.yaml`
   before writing code.
3. Plan the change: list files, interfaces and tests. Keep the diff focused.
4. Implement with tests; guardrail and security controls require negative tests.
5. Run the checks and read the output before opening a PR:

```sh
pip install -e ".[dev,api]"
pytest test/offline -q
ruff check src/ scripts/
python -m bandit -r src/tradingagents -ll -q
python scripts/dependency_audit.py
python scripts/secret_scan.py
python scripts/validate_requirements.py
```

Conventions:

- Explain *why* where a rule is subtle (especially guardrail and fail-closed logic).
- Do not reformat upstream files as part of an unrelated change.
- Never commit real credentials or `.env`.
- Update docs when behaviour or contracts change.
