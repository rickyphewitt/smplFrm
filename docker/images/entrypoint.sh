#!/bin/bash
# Starts smplFrm. The optional argument picks one role per container (#323):
#
#   web     collect static files, migrate, then run Gunicorn
#   worker  run the Celery worker
#   beat    run Celery beat
#   (none)  all-in-one: prepare the app, then run the worker, beat and
#           Gunicorn under docker/images/supervise.sh. If any of the three
#           exits, the others are stopped and the container exits non-zero,
#           so a `restart:` policy recovers.
#
# A role runs its process with `exec`, so it is the container's main process
# and gets `docker stop` signals directly; Docker's `restart:` then acts on it
# alone. Worker and beat do not migrate: the split compose starts them only
# after the web service is healthy, which needs migrations applied.
set -euo pipefail

role=${1:-}
case "$role" in
    "" | web | worker | beat) ;;
    *) echo "entrypoint: unknown role '$role' (use web, worker or beat)" >&2; exit 2 ;;
esac

cd /app
source /app/docker/images/supervise.sh

# Fix ownership on mounted volumes (may be root-owned from prior runs)
chown -R smplfrm:smplfrm /app/src/smplfrm/db

# The image has no uv or make: `python` and `gunicorn` come from
# /app/.venv/bin on PATH (set in the Dockerfile).
cd /app/src/smplfrm

case "$role" in
    web)
        gosu smplfrm python manage.py collectstatic --noinput
        gosu smplfrm python manage.py migrate
        exec gosu smplfrm gunicorn smplfrm.wsgi:application
        ;;
    worker)
        exec gosu smplfrm python -m celery -A smplfrm worker -E -l info
        ;;
    beat)
        exec gosu smplfrm python -m celery -A smplfrm beat -l info
        ;;
esac

# All-in-one. Collect static files and migrate before any process starts:
# beat and the worker_ready startup tasks read the database. A failure exits
# here.
gosu smplfrm python manage.py collectstatic --noinput
gosu smplfrm python manage.py migrate

# Start each process directly so `docker stop` reaches it: gosu execs, so
# the supervisor signals the process itself.
supervise_start celery-worker gosu smplfrm python -m celery -A smplfrm worker -E -l info
supervise_start celery-beat gosu smplfrm python -m celery -A smplfrm beat -l info
supervise_start gunicorn gosu smplfrm gunicorn smplfrm.wsgi:application
supervise_wait
