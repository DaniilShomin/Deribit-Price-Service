#!/bin/sh
set -eu

mkdir -p "${APP_CELERY_DATA_DIR:-/var/lib/celery}/control"

echo "Applying database migrations..."
attempt=0
until timeout 60 alembic upgrade head; do
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 5 ]; then
        echo "Database migration failed after $attempt attempts" >&2
        exit 1
    fi
    echo "Database migration failed; retrying in 5s (attempt $attempt/5)" >&2
    sleep 5
done

echo "Starting API, Celery worker and Celery beat..."
exec supervisord -c /app/docker/supervisord.conf
