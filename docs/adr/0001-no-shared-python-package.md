# 0001. Keep Python Services Isolated Without a Shared Package

Each Python service (`subscriptions`, `digest`, `listener`) keeps its own build context, `requirements.txt` with hashes, and local copies of small cross-service primitives (signed token builders and SQLite access), rather than introducing a shared `common` package or `uv` workspace.

## Considered Options

- **Shared `common` package / `uv` workspace**: Would force moving Docker build contexts to the repo root (exposing `.env`, `.env.prod`, and `./data` unless a strict root `.dockerignore` is maintained) and coupling deployments of independent services.
- **Per-service copies + cross-service contract tests (chosen)**: Keeps `docker build ./<service>` self-contained and enforces identical behavior via golden-vector token tests and JSON schema contract tests in each service.

## Consequences

- Token salts, `SUBSCRIPTIONS_SECRET` handling, and `papers_json` / `ArchiveEdition` schemas are verified by contract tests (`test_token_contract.py`, `test_contracts.py`) in each service.
- `subscriptions/db.py` remains the sole owner of the `subscribers.db` DDL; `digest` never declares tables and `listener` opens `subscribers.db` strictly read-only (`?mode=ro`, `PRAGMA query_only = ON`).
