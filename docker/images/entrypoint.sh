#!/bin/bash
# Starts smplFrm. The optional argument picks one role per container:
#
#   web     collect static files, migrate, make the setup code, then run Gunicorn
#   worker  run the Celery worker
#   beat    run Celery beat
#   (none)  all-in-one: prepare the app, then run the worker, beat and
#           Gunicorn under docker/images/supervise.sh. If any of the three
#           exits, the others are stopped and the container exits non-zero,
#           so a `restart:` policy recovers.
#
# A role runs its process with `exec`, so it is the container's main process
# and gets `docker stop` signals directly; Docker's `restart:` then acts on it
# alone. Only web migrates. Worker and beat first wait, up to 300 s, for the
# database and for every migration to be applied (manage.py
# wait_for_migrations), then start Celery. On timeout they exit 1, so the
# restart policy tries again. The wait runs under supervise_run so
# `docker stop` ends it at once.
#
# The setup code is made by the web role and the all-in-one role only, once per
# start, after migrate (it is kept in the database) and before Gunicorn. It is
# printed once to this container's log. Without an administrator who can log in
# the first account cannot be made without it, so a start that cannot make it
# says so and goes on: the app still serves photos, and the next start tries
# again.
#
# The worker always runs with -E (send task events): Celery sends the
# heartbeat_sent signal, which writes the worker heartbeat that GET /ready
# reads, only when worker events are on.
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

make_setup_code() {
    gosu smplfrm python manage.py make_setup_code \
        || echo "entrypoint: could not create the setup code; start again to retry" >&2
}

case "$role" in
    web)
        gosu smplfrm python manage.py collectstatic --noinput
        gosu smplfrm python manage.py migrate
        make_setup_code
        exec gosu smplfrm gunicorn smplfrm.wsgi:application
        ;;
    worker)
        supervise_run gosu smplfrm python manage.py wait_for_migrations
        # -E: see the note at the top; /ready needs it.
        exec gosu smplfrm python -m celery -A smplfrm worker -E -l info
        ;;
    beat)
        supervise_run gosu smplfrm python manage.py wait_for_migrations
        exec gosu smplfrm python -m celery -A smplfrm beat -l info
        ;;
esac

# All-in-one. Collect static files and migrate before any process starts:
# beat and the worker_ready startup tasks read the database. A failure exits
# here.
gosu smplfrm python manage.py collectstatic --noinput
gosu smplfrm python manage.py migrate
make_setup_code

# Start each process directly so `docker stop` reaches it: gosu execs, so
# the supervisor signals the process itself.
# -E: see the note at the top; /ready needs it.
supervise_start celery-worker gosu smplfrm python -m celery -A smplfrm worker -E -l info
supervise_start celery-beat gosu smplfrm python -m celery -A smplfrm beat -l info
supervise_start gunicorn gosu smplfrm gunicorn smplfrm.wsgi:application
supervise_wait
