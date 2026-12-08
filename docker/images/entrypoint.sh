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
# worker_ready startup tasks read the database (#317). A failure exits here.
gosu smplfrm make staticfiles migrations

# Start each process directly, not through make: make does not pass SIGTERM
# on, so `docker stop` would never reach them. gosu execs, and `uv run`
# forwards signals to its child. --no-sync matches UV_RUN_FLAGS in the image.
cd /app/src/smplfrm
supervise_start celery-worker gosu smplfrm uv run --no-sync python -m celery -A smplfrm worker -E -l info
supervise_start celery-beat gosu smplfrm uv run --no-sync python -m celery -A smplfrm beat -l info
supervise_start gunicorn gosu smplfrm uv run --no-sync gunicorn smplfrm.wsgi:application
supervise_wait
