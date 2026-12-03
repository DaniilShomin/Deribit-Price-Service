.PHONY: install run worker beat migrate test test-integration coverage lint format compose-up compose-down

install:
	uv sync

run:
	uv run uvicorn app.main:create_app --factory --reload --no-access-log

worker:
	mkdir -p .celery/control
	uv run celery -A app.infrastructure.celery:celery_app worker \
		--loglevel=INFO --concurrency=1

beat:
	mkdir -p .celery/control
	uv run celery -A app.infrastructure.celery:celery_app beat \
		--loglevel=INFO --schedule=.celery/celerybeat-schedule

migrate:
	uv run alembic upgrade head

test:
	uv run pytest -q

test-integration:
	@test -n "$(TEST_DATABASE_URL)" || \
		(echo "Set TEST_DATABASE_URL to a disposable PostgreSQL database" >&2; exit 1)
	TEST_DATABASE_URL="$(TEST_DATABASE_URL)" uv run pytest -q tests/integration

coverage:
	uv run pytest --cov=app --cov-report=term-missing -q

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
