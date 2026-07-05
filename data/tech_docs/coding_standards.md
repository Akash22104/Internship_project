# Coding Standards & SOPs

## Python
- Follow PEP 8; enforced via `ruff` in CI (config in `pyproject.toml`).
- Type hints are required on all public function signatures.
- No bare `except:` — always catch specific exceptions.
- Docstrings only where behavior isn't obvious from the name — avoid restating the signature.

## Git Workflow
- Branch naming: `feature/<ticket-id>-short-desc`, `fix/<ticket-id>-short-desc`.
- All PRs require at least 1 approval and a passing CI run before merge.
- Squash-merge to main; commit messages should explain *why*, not *what*.

## Code Review Checklist
1. Does the change include tests for new behavior?
2. Are there any hardcoded secrets or credentials? (should never be — use the secrets manager)
3. Is error handling scoped to real failure cases, not defensive over-engineering?
4. Does it follow existing patterns in the module rather than introducing a new one?

## Architecture Overview (high level)
The system is a set of microservices behind an API gateway: `auth-service`, `billing-service`,
`notification-service`, and `core-api`. Services communicate via REST for synchronous calls and
Kafka topics for async events. Each service owns its own Postgres schema — no cross-service DB access.
