# syntax=docker/dockerfile:1.7

FROM python:3.13-slim AS builder

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

RUN pip install --no-cache-dir "uv==0.13.7"

# Keep the same absolute path as in the runtime stage: console scripts in the
# virtualenv contain an absolute shebang and would break after a path change.
WORKDIR /app

COPY pyproject.toml uv.lock README.md ./
COPY src ./src

RUN uv sync --frozen --no-dev --no-editable


FROM python:3.13-slim AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/app/.venv/bin:$PATH"

RUN groupadd --system app \
    && useradd --system --gid app --home-dir /app --shell /usr/sbin/nologin app

WORKDIR /app

COPY --from=builder /app/.venv /app/.venv
COPY alembic.ini ./
COPY migrations ./migrations
COPY docker ./docker

RUN mkdir -p /var/lib/celery/control \
    && chown -R app:app /app /var/lib/celery \
    && chmod +x /app/docker/entrypoint.sh /app/docker/healthcheck.sh

USER app

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=15s --start-period=25s --retries=5 \
    CMD ["/app/docker/healthcheck.sh"]

ENTRYPOINT ["/app/docker/entrypoint.sh"]
