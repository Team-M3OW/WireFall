# WireFall — Agent Context

## Commands
- Install: `pip install -e ".[dev]"` (Python 3.10+, CI uses 3.11)
- Run API: `uvicorn api.main:app --reload`
- Run Logs service: `uvicorn api.logs_service:app --reload --port 8002`
- Lint: `ruff check api/ inference/`
- Format: `ruff format api/ inference/`
- Typecheck: `mypy api/ inference/ --ignore-missing-imports`
- Test: `pytest tests/ -v`
- Docker: `docker compose -f infrastructure/docker-compose.yml up -d`

## Structure
- `api/` — FastAPI application (routes, services, models)
- `inference/` — ML inference pipeline (model, features, ensemble, rule gen)
- `model/` — Training scripts and artifacts
- `dashboard/` — Static HTML + React dashboards
- `infrastructure/` — Docker, k8s, nginx configs
- `lua/` — OpenResty WAF scripts
- `pipelines/` — Airflow drift-detection and retraining DAGs
- `tests/` — pytest suite
- `dashboard/static/index.html` — public landing page served by OpenResty
- `docs/` — Documentation

## Conventions
- Type hints everywhere
- Config via pydantic-settings/.env
- No comments in code unless complex
- Imports: stdlib → third-party → local

## CI (`.github/workflows/ci.yml`)
- Runs ruff check, mypy and pytest on push/PR to `main`. Run all three locally before pushing.
- Lines max 120 chars; wrap long strings with implicit concatenation. Use `X | None` for `None` defaults.

## Deploy (Azure VM)
- Live site is OpenResty in Docker on the owner's Azure VM.
- After `main` is updated, on the VM: `git pull` then `docker compose -f infrastructure/docker-compose.yml up -d openresty`.

## Rules
- Never commit secrets (API keys, tokens, passwords, `.env`). Use env vars / pydantic-settings.
- Never force-push. Small commits, Conventional Commit messages (`fix:`, `feat(scope):`).
- Work on a branch and open a PR; keep CI green.
