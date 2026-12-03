.PHONY: install run worker beat migrate test lint format compose-up compose-down

install:
	uv sync

run:
	uv run uvicorn app.main:create_app --factory --reload --no-access-log

worker:
	uv run celery -A app.infrastructure.celery:celery_app worker --loglevel=INFO

beat:
	uv run celery -A app.infrastructure.celery:celery_app beat \
		--loglevel=INFO --schedule=.celery/celerybeat-schedule

migrate:
	uv run alembic upgrade head

test:
	uv run pytest -q

lint:
	uv run ruff check .
	uv run ruff format --check .

format:
	uv run ruff format .
	uv run ruff check --fix .

compose-up:
	docker compose up --build

compose-down:
	docker compose down
