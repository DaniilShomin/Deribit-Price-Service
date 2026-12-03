#!/bin/sh
set -eu

echo "Applying database migrations..."
alembic upgrade head

echo "Starting API, Celery worker and Celery beat..."
exec supervisord -c /app/docker/supervisord.conf
