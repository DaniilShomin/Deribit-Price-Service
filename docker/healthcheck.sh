#!/bin/sh
set -eu

# The API must be able to reach PostgreSQL.
python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=12)"

# The API being alive is not enough: both background processes must be running.
supervisorctl -c /app/docker/supervisord.conf status worker | grep -q RUNNING
supervisorctl -c /app/docker/supervisord.conf status beat | grep -q RUNNING
