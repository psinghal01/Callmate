.PHONY: install lint format typecheck test check

install:
	cd backend && uv sync
	cd frontend && npm install
	pre-commit install

lint:
	cd backend && uv run ruff check .
	cd frontend && npm run lint

format:
	cd backend && uv run ruff format . && uv run ruff check --fix .
	cd frontend && npm run format

typecheck:
	cd backend && uv run mypy .
	cd frontend && npm run typecheck

test:
	cd backend && uv run pytest
	cd frontend && npm test

check: lint typecheck test
