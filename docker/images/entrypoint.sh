#!/bin/bash
# Prepares the app, then runs the Celery worker, Celery beat and Gunicorn under
# docker/images/supervise.sh. If any of the three exits, the others are
# stopped and the container exits non-zero, so a `restart:` policy recovers.
set -euo pipefail

cd /app
source /app/docker/images/supervise.sh

# Fix ownership on mounted volumes (may be root-owned from prior runs)
chown -R smplfrm:smplfrm /app/src/smplfrm/db

# Generate version file from git info
gosu smplfrm ./scripts/generate_version.sh

# Collect static files and migrate before any process starts: beat and the
# worker_ready startup tasks read the database. A failure exits here.
# The image has no uv or make: `python` and `gunicorn` come from
# /app/.venv/bin on PATH (set in the Dockerfile).
cd /app/src/smplfrm
gosu smplfrm python manage.py collectstatic --noinput
gosu smplfrm python manage.py migrate

# Start each process directly so `docker stop` reaches it: gosu execs, so
# the supervisor signals the process itself.
supervise_start celery-worker gosu smplfrm python -m celery -A smplfrm worker -E -l info
supervise_start celery-beat gosu smplfrm python -m celery -A smplfrm beat -l info
supervise_start gunicorn gosu smplfrm gunicorn smplfrm.wsgi:application
supervise_wait
