API := apps/api

.PHONY: dev db test lint format seed migrate evals

dev: ## Start everything (db + api) with demo data
	docker compose up --build

db: ## Start only Postgres
	docker compose up -d db

test: ## Run backend tests with coverage (overall and domain >= 90%)
	cd $(API) && uv run pytest && uv run coverage report --include="src/horalista/dominio/*" --fail-under=90

lint: ## Lint, format check and type check
	cd $(API) && uv run ruff check . && uv run ruff format --check . && uv run mypy

format: ## Auto-fix lint and formatting
	cd $(API) && uv run ruff check --fix . && uv run ruff format .

migrate: ## Apply database migrations
	cd $(API) && uv run alembic upgrade head

seed: migrate ## Reset demo businesses
	cd $(API) && uv run python -m horalista.seed.run

evals: ## Run the eval scenarios (FakeProvider by default). Real model: make evals ARGS="--proveedor anthropic"
	cd $(API) && uv run python -m horalista.evals $(ARGS)
